from concurrent.futures import ThreadPoolExecutor
import json
import logging
from secrets import token_urlsafe
from threading import Thread
from time import monotonic
import unittest

from simple_websocket import Client
from werkzeug.serving import make_server

from vibe_quiz.app import create_app
from vibe_quiz.sheets import DemoSheets


class LocalSocket(Client):
    def handshake(self):
        # simple-websocket prints only the hostname by default in the Host header.
        self.host = f"{self.host}:{self.port}"
        super().handshake()


class ActivityLoadTests(unittest.TestCase):
    def setUp(self):
        self.code = token_urlsafe(16)
        store = DemoSheets()
        worksheet = store.books["demo-guided"][0]
        for number in (3, 4):
            worksheet["cells"].append({
                "row": number + 5, "column": 1, "data": {"userEnteredValue": {"numberValue": number}},
            })
        self.app = create_app(self.code, sheets=store)
        self.teacher = self.app.test_client()
        self.teacher.post("/teacher/login", json={"code": self.code})
        self.action("import", book="demo-guided", sheet=18, prepare=True)
        self.action("configure", groups=20, create=True)

    def action(self, step, **data):
        result = self.teacher.post("/teacher/action", json={"action": step, **data})
        self.assertEqual(result.status_code, 200, result.json)
        return result.json

    def join_all(self, pool):
        def join(index):
            client = self.app.test_client()
            response = client.post("/student/join", json={"group": index % 20 + 1})
            self.assertEqual(response.status_code, 200)
            return response.json["token"]

        return list(pool.map(join, range(200)))

    def test_1000_submissions_keep_unique_ranks_and_retry_results(self):
        for trial in range(20):
            with self.subTest(trial=trial), ThreadPoolExecutor(max_workers=40) as pool:
                if trial:
                    self.setUp()
                members = self.join_all(pool)
                number = self.teacher.get("/teacher/state").json["round"]
                self.action("start", round=number)
                start = monotonic()

                def submit(index):
                    client = self.app.test_client()
                    token = members[index % len(members)]
                    group = index % 20 + 1
                    response = client.post("/student/action", headers={"Authorization": f"Bearer {token}"}, json={
                        "action": "submit", "round": number, "answer": ["甲", "乙"],
                        "submission_id": f"{group}-{index % len(members)}",
                    })
                    return response.status_code, monotonic() - start

                results = list(pool.map(submit, range(1000)))
                latencies = sorted(latency for _, latency in results)
                self.assertLessEqual(latencies[949], 1)
                self.assertLessEqual(latencies[-1], 2)
                self.assertCountEqual([status for status, _ in results], [200] * 100 + [409] * 900)
                submissions = self.teacher.get("/teacher/state").json["submissions"]
                self.assertEqual([item["rank"] for item in submissions], list(range(1, 21)))
                self.assertEqual(len({item["group"] for item in submissions}), 20)

    def test_200_websockets_receive_ordered_activity_and_reconnect(self):
        logger = logging.getLogger("werkzeug")
        old_level = logger.level
        logger.setLevel(logging.ERROR)
        self.addCleanup(logger.setLevel, old_level)
        server = make_server("127.0.0.1", 0, self.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        address = origin.replace("http:", "ws:")
        sockets = []

        def connect(role, token, extra_headers=()):
            client = LocalSocket.connect(f"{address}/{role}/socket", headers=[("Origin", origin), *extra_headers])
            sockets.append(client)
            client.send(token)
            return client, json.loads(client.receive(timeout=5))

        def receive(client):
            return json.loads(client.receive(timeout=2))

        try:
            with ThreadPoolExecutor(max_workers=64) as pool:
                began = monotonic()
                members = self.join_all(pool)
                self.assertLessEqual(monotonic() - began, 1)
                cookie = self.teacher.get_cookie("vibe_teacher", path="/teacher/")
                teacher = connect("teacher", "", [("Cookie", f"vibe_teacher={cookie.value}")])
                students = list(pool.map(lambda token: connect("student", token), members))
                connections = [teacher, *students]
                versions = [snapshot["version"] for _, snapshot in connections]
                self.assertEqual(teacher[1]["activity"]["groups"], [10] * 20)
                number = teacher[1]["round"]
                steps = [("start", "open"), ("close", "closed")] + [("next", "open"), ("close", "closed")] * 3
                for operation, phase in steps:
                    began = monotonic()
                    self.action(operation, round=number)
                    snapshots = list(pool.map(receive, (client for client, _ in connections)))
                    self.assertLessEqual(monotonic() - began, 1)
                    self.assertTrue(all(snapshot["phase"] == phase for snapshot in snapshots))
                    self.assertTrue(all(snapshot["version"] > old for snapshot, old in zip(snapshots, versions)))
                    versions = [snapshot["version"] for snapshot in snapshots]
                    number = snapshots[0]["round"]
                students[0][0].close()
                _, restored = connect("student", members[0])
                self.assertEqual(restored["round"], number)
                self.assertEqual(restored["phase"], "closed")
                self.assertTrue(restored["finished"])
        finally:
            for client in sockets:
                if client.connected:
                    client.close()
