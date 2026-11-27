from contextlib import nullcontext
import json
from secrets import token_urlsafe
import unittest
from unittest.mock import Mock, patch

from google.auth.exceptions import DefaultCredentialsError, RefreshError
from googleapiclient.errors import HttpError
from httplib2 import Response

from vibe_quiz.app import create_app
from vibe_quiz.quiz import QuizError
from vibe_quiz.sheets import DemoSheets, GoogleSheets, Sheet, Source, guided_plan, guided_questions, header_columns, markers


class MarkerTests(unittest.TestCase):
    def test_templates_share_question_ids_at_different_coordinates(self):
        store = DemoSheets()
        first = markers(store.read(Source("demo-layout-a", 0)))
        second = markers(store.read(Source("demo-layout-b", 47)))
        self.assertEqual(list(first), ["Q01", "Q02", "Q03"])
        self.assertEqual(list(first), list(second))
        self.assertTrue(all(first[question] != second[question] for question in first))

    def test_invalid_markers(self):
        first = {(0, 0): {"note": "{{QUIZ:q01}}"}}
        for sheet, message in [
            (Sheet("講義", {}, []), "找不到題目標記"),
            (Sheet("講義", {**first, (1, 1): {"note": "{{quiz:Q01}}"}}, []), "A1"),
            (Sheet("講義", {(0, 0): {"note": "{{QUIZ:Q01}} {{QUIZ:Q02}}"}}, []), "多個標記"),
            (Sheet("講義", {(0, 0): {"note": "{{QUIZ:含空 白}}"}}, []), "格式錯誤"),
            (Sheet("講義", first, [{"endRowIndex": 1, "endColumnIndex": 2}]), "合併格"),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(QuizError, message):
                markers(sheet)

    def test_guided_header_and_merged_questions_can_move(self):
        sheet = DemoSheets().read(Source("demo-guided", 18))
        cells = {(row + 3, column + 2): cell for (row, column), cell in sheet.cells.items()}
        cells[5, 3]["userEnteredValue"]["stringValue"] = " 編號 "
        cells[5, 7]["userEnteredValue"]["stringValue"] = "答案"
        moved = Sheet(sheet.title, cells, [{
            "startRowIndex": 6, "endRowIndex": 8, "startColumnIndex": 3, "endColumnIndex": 4,
        }])
        questions = guided_questions(moved, header_columns(moved))
        self.assertEqual([item.number for item in questions], ["1", "2"])
        self.assertEqual([blank.position for blank in questions[0].blanks], [(6, 7), (7, 7)])
        self.assertEqual(questions[0].text, "（1）水的固態\n（2）水的氣態")

    def test_split_answer_cell_writes_right_of_label_and_preserves_inline_row(self):
        cells = {
            position: {"userEnteredValue": {"stringValue": value}}
            for position, value in {
                (3, 2): "題號", (3, 4): "題目", (3, 7): "作答",
                (4, 2): "1", (4, 4): "第一小題", (5, 4): "第二小題",
                (4, 7): "（1）", (5, 7): "（2）9",
            }.items()
        }
        sheet = Sheet("混合版型", cells, [
            {"startRowIndex": 3, "endRowIndex": 4, "startColumnIndex": 7, "endColumnIndex": 9},
            {"startRowIndex": 4, "endRowIndex": 6, "startColumnIndex": 2, "endColumnIndex": 3},
            {"startRowIndex": 4, "endRowIndex": 5, "startColumnIndex": 7, "endColumnIndex": 9},
        ])
        questions = guided_questions(sheet, header_columns(sheet))
        self.assertEqual(questions[0].text, "（1）第一小題\n（2）第二小題")
        preview, writes = guided_plan(sheet, questions, [
            {"question": "1", "winner": "A", "answer": ["CPU", "作業系統"]},
        ])
        self.assertEqual([item["cell"] for item in preview["items"]], ["H5", "I6"])
        self.assertEqual(writes, {(4, 7): "（1）CPU", (5, 8): "作業系統"})
        sheet.cells[4, 11] = {"note": "{{QUIZ:1-1}}"}
        with self.assertRaisesRegex(QuizError, "缺少：1-2"):
            guided_questions(sheet, header_columns(sheet))
        sheet.cells[5, 11] = {"note": "{{QUIZ:1-2}}"}
        marked = guided_questions(sheet, header_columns(sheet))
        preview, writes = guided_plan(sheet, marked, [
            {"question": "1", "winner": "A", "answer": ["CPU", "作業系統"]},
        ])
        self.assertEqual([item["cell"] for item in preview["items"]], ["L5", "L6"])
        self.assertEqual(writes, {(4, 11): "CPU", (5, 11): "作業系統"})


class GoogleAdapterTests(unittest.TestCase):
    def setUp(self):
        self.sheets = GoogleSheets()
        self.api = Mock()
        service = Mock()
        service.spreadsheets.return_value = self.api
        self.client = patch.object(self.sheets, "_client", return_value=nullcontext(service)).start()
        self.addCleanup(patch.stopall)

    def test_selects_grid_and_reads_dynamic_positions(self):
        self.api.get.return_value.execute.return_value = {"sheets": [
            {"properties": {"sheetId": 0, "title": "原表", "sheetType": "GRID"}},
            {"properties": {"sheetId": 3, "title": "圖表", "sheetType": "OBJECT"}},
        ]}
        self.assertEqual(self.sheets.catalog(GoogleSheets.book_id(
            "https://docs.google.com/spreadsheets/d/demo-book/edit#gid=0"
        )), [{"id": 0, "title": "原表"}])
        self.api.getByDataFilter.return_value.execute.return_value = {"sheets": [{
            "properties": {"sheetId": 0, "title": "已改名"},
            "data": [{"startRow": 4, "startColumn": 7, "rowData": [
                {"values": [{"note": "{{QUIZ:Q01}}", "userEnteredValue": {"formulaValue": '=""'}}]}
            ]}],
        }]}
        sheet = self.sheets.read(Source("demo-book", 0))
        self.assertEqual(markers(sheet), {"Q01": (4, 7)})
        self.assertEqual(sheet.cells[4, 7]["userEnteredValue"], {"formulaValue": '=""'})
        self.assertEqual(self.api.getByDataFilter.call_args.kwargs["body"], {
            "dataFilters": [{"gridRange": {"sheetId": 0}}],
        })

    def test_one_batch_updates_only_text_values(self):
        source = Source("demo-book", 17)
        self.sheets.write(source, {(4, 7): "=1+1", (11, 3): "自然"})
        call = self.api.batchUpdate.call_args.kwargs
        self.assertEqual(call["spreadsheetId"], source.book)
        requests = call["body"]["requests"]
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0]["updateCells"], {
            "start": {"sheetId": 17, "rowIndex": 4, "columnIndex": 7},
            "fields": "userEnteredValue",
            "rows": [{"values": [{"userEnteredValue": {"stringValue": "=1+1"}}]}],
        })
        self.api.batchUpdate.return_value.execute.assert_called_once_with(num_retries=0)

    def test_guided_backup_and_values_share_atomic_batch(self):
        self.api.get.return_value.execute.return_value = {"sheets": [
            {"properties": {"sheetId": 17, "title": "講義", "sheetType": "GRID"}},
        ]}
        self.sheets.write_guided(Source("demo-book", 17), {(4, 7): "（1）=1+1"})
        requests = self.api.batchUpdate.call_args.kwargs["body"]["requests"]
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0]["duplicateSheet"]["sourceSheetId"], 17)
        self.assertRegex(requests[0]["duplicateSheet"]["newSheetName"], r"^講義-備份-\d{8}-\d{4}$")
        self.assertEqual(requests[1]["updateCells"]["rows"], [
            {"values": [{"userEnteredValue": {"stringValue": "（1）=1+1"}}]},
        ])
        self.api.batchUpdate.return_value.execute.assert_called_once_with(num_retries=0)

    def test_google_failures_are_localized_and_redacted(self):
        fake_detail = token_urlsafe(16)
        app = create_app(fake_detail, mode="google", sheets=self.sheets)
        client = app.test_client()
        client.post("/teacher/login", json={"code": fake_detail})
        for error, message in [
            (DefaultCredentialsError(fake_detail), "未設定或已過期"),
            (RefreshError(fake_detail), "未設定或已過期"),
        ]:
            with self.subTest(message=message):
                self.client.side_effect = error
                with self.assertNoLogs():
                    response = client.post("/teacher/action", json={"action": "catalog", "book": "demo-book"})
                self.assertEqual(response.status_code, 401)
                self.assertIn(message, response.json["error"])
                self.assertNotIn(fake_detail, response.get_data(as_text=True))
        self.client.side_effect = None
        for status, text in [(401, "已失效"), (403, "唯讀"), (503, "未確認")]:
            payload = json.dumps({"error": {"message": fake_detail}}).encode()
            self.api.batchUpdate.return_value.execute.side_effect = HttpError(
                Response({"status": str(status)}), payload
            )
            with self.assertRaisesRegex(QuizError, text) as caught:
                self.sheets.write(Source("demo-book", 0), {(2, 2): "文字"})
            self.assertNotIn(fake_detail, str(caught.exception))
        self.api.batchUpdate.return_value.execute.side_effect = TimeoutError()
        with self.assertRaisesRegex(QuizError, "未確認"):
            self.sheets.write(Source("demo-book", 0), {(2, 2): "文字"})
