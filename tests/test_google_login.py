from copy import deepcopy
from urllib.parse import parse_qs, urlsplit
import unittest
from unittest.mock import Mock, patch

from vibe_quiz.app import create_app
from vibe_quiz.google_login import DRIVE_FILE, GoogleLogin
from vibe_quiz.sheets import DemoSheets


class GoogleLoginTests(unittest.TestCase):
    def setUp(self):
        config = {f"GOOGLE_{key}": f"test-{key}" for key in ("CLIENT_ID", "CLIENT_SECRET", "API_KEY", "APP_ID")}
        self.sheets = DemoSheets()
        with patch.dict("os.environ", config):
            self.app = create_app(None, mode="google", sheets=self.sheets)
        self.client = self.app.test_client()

    def login(self, name):
        attempt = self.client.post("/teacher/google/start", json={}).json
        params = parse_qs(urlsplit(attempt["url"]).query)
        self.assertIn(DRIVE_FILE, params["scope"][0])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertNotIn(attempt["claim"], attempt["url"])
        profile = {"name": name, "email": f"{name}@example.invalid"}
        credentials = Mock(valid=False, token="short-lived")
        with patch.object(GoogleLogin, "exchange", return_value=(profile, credentials)):
            response = self.client.get("/teacher/google/callback", query_string={"state": attempt["state"], "code": "google-code"})
        self.assertEqual(response.status_code, 303)
        self.assertNotIn("google-code", response.location)
        claim = {"state": attempt["state"], "claim": attempt["claim"]}
        self.assertEqual(self.client.post("/teacher/google/claim", json={**claim, "claim": "wrong"}).status_code, 400)
        connection = self.client.post("/teacher/google/claim", json=claim).json
        self.assertEqual(self.client.post("/teacher/google/claim", json=claim).status_code, 400)
        return {"Authorization": f"Bearer {connection['token']}"}, credentials

    def test_tab_token_rotation_and_picker_refresh(self):
        initial, _ = self.login("first")
        headers, credentials = self.login("second")
        self.assertEqual(self.client.get("/teacher/state", headers=initial).status_code, 401)
        self.assertEqual(self.client.get("/teacher/state").status_code, 401)
        self.assertEqual(self.client.get("/teacher/state", headers=headers).json["account"]["name"], "second")
        picker = self.client.post("/teacher/picker-token", json={}, headers=headers).json
        credentials.refresh.assert_called_once()
        self.assertEqual(set(picker), {"accessToken", "apiKey", "appId"})

    def test_picker_import_defaults_to_first_header_and_preserves_preview_on_error(self):
        headers, _ = self.login("teacher")
        book = self.sheets.books["demo-guided"]
        book[0]["readonly"] = True
        book.insert(0, {"id": 19, "title": "說明", "cells": [
            {"row": 0, "column": 0, "data": {"userEnteredValue": {"stringValue": "No."}}},
            {"row": 0, "column": 1, "data": {"userEnteredValue": {"stringValue": "學生填寫"}}},
        ]})

        def act(step, **data):
            return self.client.post("/teacher/action", json={"action": step, **data}, headers=headers)

        catalog = act("catalog", book="demo-guided", guided=True).json
        self.assertEqual(catalog["defaultSheet"], 18)
        preview = act("import", book="demo-guided", sheet=18).json
        self.assertFalse(preview["editable"])
        self.assertEqual(preview["header"], {"row": 3, "columns": ["B", "D", "F"]})
        invalid = act("import", book="demo-guided", sheet=19)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json["code"], "NO_HEADER")
        self.assertEqual(invalid.json["foundHeaders"], ["No.", "學生填寫"])
        duplicate = deepcopy(book[1])
        duplicate["id"] = 20
        duplicate["cells"].append({"row": 8, "column": 1, "data": {"userEnteredValue": {"numberValue": 2}}})
        book.append(duplicate)
        invalid_numbering = act("import", book="demo-guided", sheet=20)
        self.assertEqual(invalid_numbering.json["code"], "INVALID_NUMBERING")
        self.assertEqual(act("configure", create=True, groups=6).status_code, 200)
        self.assertEqual(self.client.get("/teacher/state", headers=headers).json["questions"], ["1", "2"])
