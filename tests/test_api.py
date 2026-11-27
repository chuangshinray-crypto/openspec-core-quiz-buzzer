from secrets import token_urlsafe
from threading import Event, Thread
import unittest
from unittest.mock import patch

from vibe_quiz.app import create_app
from vibe_quiz.quiz import QuizError
from vibe_quiz.sheets import DemoSheets, Source

TEMPLATE = Source("demo-layout-a", 0)


def action(client, role, step, **data):
    return client.post(f"/{role}/action", json={"action": step, **data})


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.store = DemoSheets()
        code = token_urlsafe(16)
        app = create_app(code, sheets=self.store)
        self.teacher, self.a, self.b = (app.test_client() for _ in range(3))
        response = self.teacher.post("/teacher/login", json={"code": code})
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertNotIn(code, response.get_data(as_text=True))
        self.assertEqual(self.teacher_action("import", book=TEMPLATE.book, sheet=TEMPLATE.sheet_id).status_code, 200)

    def teacher_action(self, step, **data):
        return action(self.teacher, "teacher", step, **data)

    def join_students(self):
        self.assertEqual(self.teacher_action("configure", groups=2).status_code, 200)
        self.student_headers = {}
        for group, client in enumerate((self.a, self.b), start=1):
            joined = client.post("/student/join", json={"group": group})
            self.assertEqual(joined.status_code, 200)
            self.student_headers[client] = {"Authorization": f"Bearer {joined.json['token']}"}

    def student_action(self, client, step, **data):
        return client.post("/student/action", json={"action": step, **data},
                           headers=self.student_headers[client])

    def student_get(self, client, path, **options):
        return client.get(f"/student/{path}", headers=self.student_headers[client], **options)

    def win(self, number, answer):
        if not hasattr(self, "student_headers"):
            self.join_students()
        self.assertEqual(self.teacher_action("start", round=number).status_code, 200)
        self.assertEqual(self.student_action(self.a, "submit", round=number, answer=answer).status_code, 200)
        self.assertEqual(self.teacher_action("close", round=number).status_code, 200)

    def test_roles_and_request_boundaries(self):
        self.join_students()
        for step in ("start", "import", "close", "next", "catalog", "preview", "write", "invite"):
            self.assertEqual(self.student_action(self.a, step).status_code, 403)
        self.assertEqual(self.a.get("/teacher/state").status_code, 401)
        self.assertEqual(self.a.get("/teacher/events").status_code, 401)
        self.assertEqual(self.a.get("/B/").status_code, 404)
        self.assertEqual(self.student_action(self.a, "submit", group="2", round=1, answer="冒用").status_code, 403)
        self.assertEqual(self.teacher.post("/teacher/action", json={"action": "start", "round": 1},
                                           headers={"Origin": "https://example.invalid"}).status_code, 403)
        self.assertEqual(self.teacher.get("/teacher/state").json["phase"], "waiting")

    def test_state_only_exposes_own_submission_until_closed(self):
        self.join_students()
        self.teacher_action("start", round=1)
        before = self.student_get(self.b, "state").json
        self.student_action(self.a, "submit", round=1, answer="甲組答案")
        self.assertTrue(self.student_get(self.a, "state").json["submitted"])
        self.assertEqual(self.student_get(self.b, "state").json, before)
        self.teacher_action("close", round=1)
        self.assertEqual(self.student_get(self.b, "state").json["results"][0]["winner"], "1")
        self.assertEqual(self.student_get(self.b, "state").json["results"][0]["answer"], "甲組答案")
        self.teacher_action("next", round=1)
        self.assertEqual(self.student_get(self.b, "state").json["question"], "Q02")

    def test_invalid_import_preserves_activity(self):
        self.store.books["demo-layout-b"][0]["cells"][0]["data"]["note"] = "{{QUIZ:Q01}}"
        response = self.teacher_action("import", book="demo-layout-b", sheet=47)
        self.assertEqual(response.status_code, 400)
        self.assertIn("重複", response.json["error"])
        self.win(1, "原活動答案")
        self.assertEqual(self.teacher_action("preview").json["items"][0]["cell"], "C3")

    def test_guided_group_judgement_and_backup(self):
        imported = self.teacher_action("import", book="demo-guided", sheet=18)
        self.assertEqual(imported.status_code, 200)
        self.assertEqual(imported.json["details"][0]["cells"], ["F4", "F5"])
        self.join_students()
        number = self.teacher.get("/teacher/state").json["round"]
        self.teacher_action("start", round=number)
        self.assertEqual(self.student_action(self.a, "submit", round=number, answer=["冰"]).status_code, 400)
        before = self.student_get(self.b, "state").json
        self.assertEqual(self.student_action(self.a, "submit", round=number, answer=["霜", "雲"]).status_code, 200)
        self.assertEqual(self.student_get(self.b, "state").json, before)
        submitted = {"round": number, "answer": ["冰", "=水蒸氣"], "submission_id": "first"}
        self.assertEqual(self.student_action(self.b, "submit", **submitted).status_code, 200)
        self.assertEqual(self.teacher_action("judge", round=number, group="2", accept=True).status_code, 409)
        self.assertEqual(self.teacher_action("judge", round=number, group="1", accept=False).status_code, 200)
        self.assertEqual(self.teacher_action("judge", round=number, group="2", accept=True).status_code, 200)
        self.assertEqual(self.student_action(self.b, "submit", **submitted).status_code, 200)
        first_result = self.student_get(self.a, "results/1").json
        self.assertEqual(first_result["ownAnswer"], ["霜", "雲"])
        self.assertNotIn("submissions", first_result)
        self.assertEqual(self.student_get(self.a, "results/2").status_code, 409)
        self.assertEqual(self.student_get(self.a, "results/99").status_code, 404)
        self.assertEqual(self.teacher_action("preview").status_code, 409)
        self.teacher_action("next", round=number)
        self.assertEqual(self.teacher_action("close", round=number + 1).status_code, 200)
        results = self.student_get(self.a, "state").json["results"]
        self.assertEqual([item["status"] for item in results[0]["submissions"]], ["rejected", "accepted"])
        self.assertEqual(results[0]["submissions"][0]["behindFirstMs"], 0)
        record = self.store.books["demo-guided"][0]
        answer_header = next(cell for cell in record["cells"] if cell["row"] == 2 and cell["column"] == 5)
        answer_header["column"] = 6
        self.assertEqual(self.teacher_action("preview").status_code, 409)
        self.assertEqual(len(self.store.books["demo-guided"]), 1)
        answer_header["column"] = 5
        preview = self.teacher_action("preview").json
        self.assertEqual(self.teacher_action("write", preview=preview["preview"]).status_code, 200)
        source, backup = self.store.books["demo-guided"]
        self.assertIn("備份", backup["title"])
        self.assertEqual(self.store.read(Source("demo-guided", source["id"])).cells[4, 5]["userEnteredValue"],
                         {"stringValue": "（2）=水蒸氣"})
        self.assertEqual(self.store.read(Source("demo-guided", backup["id"])).cells[4, 5]["userEnteredValue"],
                         {"stringValue": "（2）"})

    def test_multi_group_activity_registration_and_identity(self):
        self.assertEqual(self.teacher_action("import", book="demo-guided", sheet=18, prepare=True).status_code, 200)
        self.assertEqual(self.teacher_action("configure", groups=21, create=True).status_code, 400)
        self.assertEqual(self.teacher_action("configure", groups=20, create=True).status_code, 200)
        self.assertEqual(self.teacher_action("configure", groups=20, create=True).status_code, 409)
        first = self.a.post("/student/join", json={"group": 19}).json["token"]
        second = self.a.post("/student/join", json={"group": 19}).json["token"]
        self.assertNotEqual(first, second)
        headers = {"Authorization": f"Bearer {first}"}
        self.assertEqual(self.a.post("/student/join", json={"group": 20}, headers=headers).json["token"], first)
        self.assertEqual(self.a.get("/activity").json["groups"][-2:], [1, 1])
        self.assertEqual(self.teacher_action("configure", groups=19).status_code, 409)
        number = self.teacher.get("/teacher/state").json["round"]
        self.teacher_action("start", round=number)
        self.assertEqual(self.a.post("/student/join", json={"group": 19}, headers=headers).status_code, 409)
        payload = {"action": "submit", "round": number, "answer": ["冰", "蒸氣"]}
        self.assertEqual(self.a.post("/student/action", json={**payload, "group": "19"}, headers=headers).status_code, 403)
        self.assertEqual(self.a.post("/student/action", json=payload, headers=headers).status_code, 200)
        self.assertTrue(self.a.get("/student/state", headers=headers).json["submitted"])

    def test_second_write_is_rejected_while_first_is_running(self):
        self.win(1, "勝出答案")
        preview = self.teacher_action("preview").json["preview"]
        entered, finish = Event(), Event()
        original = self.store.write
        responses = []

        def write(source, changes):
            entered.set()
            if not finish.wait(5):
                raise AssertionError("測試未釋放寫入")
            original(source, changes)

        with patch.object(self.store, "write", side_effect=write):
            worker = Thread(target=lambda: responses.append(self.teacher_action("write", preview=preview)))
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                response = self.teacher_action("write", preview=preview)
                self.assertEqual(response.status_code, 409)
                self.assertIn("進行中", response.json["error"])
            finally:
                finish.set()
                worker.join(5)
        self.assertEqual(responses[0].status_code, 200)

    def test_move_before_preview_and_change_after_preview(self):
        self.win(1, "=1+1")
        cells = self.store.books[TEMPLATE.book][0]["cells"]
        cells[1]["row"] += 1
        preview = self.teacher_action("preview").json
        self.assertEqual(preview["items"][0]["cell"], "C4")
        cells[1]["column"] += 1
        self.assertEqual(self.teacher_action("write", preview=preview["preview"]).status_code, 409)
        self.assertNotIn("userEnteredValue", cells[1]["data"])
        preview = self.teacher_action("preview").json
        self.assertEqual(self.teacher_action("write", preview=preview["preview"]).status_code, 200)
        self.assertEqual(cells[1]["data"]["userEnteredValue"], {"stringValue": "=1+1"})
        self.assertEqual(cells[1]["data"]["note"], "{{QUIZ:Q01}}")
        self.assertTrue(cells[1]["data"]["userEnteredFormat"]["textFormat"]["bold"])

    def test_conflict_blocks_entire_batch_and_replacement_is_rejected(self):
        self.win(1, "第一題")
        self.teacher_action("next", round=1)
        self.win(2, "第二題")
        record = self.store.books[TEMPLATE.book][0]
        preview = self.teacher_action("preview").json
        record["cells"][2]["data"]["userEnteredValue"] = {"formulaValue": '=""'}
        response = self.teacher_action("write", preview=preview["preview"])
        self.assertEqual(response.status_code, 409)
        self.assertIn("整批未寫入", response.json["error"])
        self.assertNotIn("userEnteredValue", record["cells"][1]["data"])
        del record["cells"][2]["data"]["userEnteredValue"]
        record["cells"][3]["data"]["note"] = "{{QUIZ:NEW}}"
        self.assertEqual(self.teacher_action("preview").status_code, 409)
        record["id"] = 99
        self.assertEqual(self.teacher_action("preview").status_code, 404)

    def test_no_winner_and_read_only(self):
        self.join_students()
        self.teacher_action("start", round=1)
        self.teacher_action("close", round=1)
        self.assertIsNone(self.student_get(self.b, "state").json["results"][0]["winner"])
        self.assertEqual(self.teacher_action("write").json["items"], [])
        record = self.store.books[TEMPLATE.book][0]
        self.assertNotIn("userEnteredValue", record["cells"][1]["data"])
        self.teacher_action("next", round=1)
        self.win(2, "第二題")
        record["readonly"] = True
        preview = self.teacher_action("preview").json
        self.assertEqual(self.teacher_action("write", preview=preview["preview"]).status_code, 403)
        self.assertNotIn("userEnteredValue", record["cells"][2]["data"])

    def test_timeout_after_commit_is_safe_to_retry(self):
        self.win(1, "已寫入內容")
        original = self.store.write

        def uncertain(source, changes):
            original(source, changes)
            raise QuizError("寫回結果未確認。", 503)

        self.store.write = uncertain
        preview = self.teacher_action("preview").json
        self.assertEqual(self.teacher_action("write", preview=preview["preview"]).status_code, 503)
        retry = self.teacher_action("preview").json
        self.assertTrue(retry["items"][0]["same"])
        self.assertEqual(self.teacher_action("write", preview=retry["preview"]).json["message"],
                         "已寫入 0 格，略過 1 格。")
