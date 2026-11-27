from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import json
import logging
from pathlib import Path
import re

from .quiz import QuizError

MARKER = re.compile(r"\{\{QUIZ:([A-Z0-9][A-Z0-9_-]*)\}\}", re.IGNORECASE | re.ASCII)
SUBQUESTION_MARKER = re.compile(r"^[（(]\d+[）)]")
HEADER_LABELS = (
    {"題號", "編號", "題次"},
    {"作答", "答案", "回答"},
    {"題目", "問題", "題幹"},
)
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
GRID_FIELDS = (
    "sheets(properties(sheetId,title),merges,"
    "data(startRow,startColumn,rowData(values(note,userEnteredValue))))"
)


@dataclass(frozen=True)
class Source:
    book: str
    sheet_id: int


@dataclass
class Sheet:
    title: str
    cells: dict
    merges: list


@dataclass(frozen=True)
class Blank:
    position: tuple[int, int]
    prefix: str


@dataclass(frozen=True)
class Question:
    number: str
    text: str
    blanks: tuple[Blank, ...]


def backup_name(title, sheets):
    names = {sheet["title"] for sheet in sheets}
    suffix = datetime.now().strftime("-備份-%Y%m%d-%H%M")
    name = title[:100 - len(suffix)] + suffix
    index = 2
    while name in names:
        numbered_suffix = f"{suffix}-{index}"
        name = title[:100 - len(numbered_suffix)] + numbered_suffix
        index += 1
    return name


def cell_name(row, column):
    letters = ""
    column += 1
    while column:
        column, remainder = divmod(column - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return f"{letters}{row + 1}"


def cell_text(sheet, position, *, merged=False):
    if merged:
        area = containing_merge(sheet, *position)
        if area:
            position = (area.get("startRowIndex", 0), area.get("startColumnIndex", 0))
    value = sheet.cells.get(position, {}).get("userEnteredValue", {})
    return str(value.get("stringValue", value.get("numberValue", ""))).strip()


def containing_merge(sheet, row, column):
    return next((
        area for area in sheet.merges
        if area.get("startRowIndex", 0) <= row < area["endRowIndex"]
        and area.get("startColumnIndex", 0) <= column < area["endColumnIndex"]
    ), None)


def header_columns(sheet):
    rows = {}
    for row, column in sorted(sheet.cells):
        label = cell_text(sheet, (row, column))
        for index, labels in enumerate(HEADER_LABELS):
            if label in labels:
                area = containing_merge(sheet, row, column)
                if area:
                    column = area.get("startColumnIndex", 0)
                rows.setdefault(row, {}).setdefault(index, column)
    for row, columns in rows.items():
        if 0 in columns and 1 in columns:
            return row, columns[0], columns[1], columns.get(2)
    return None


def guided_questions(sheet, header):
    header_row, number_column, answer_column, text_column = header
    answer_header = containing_merge(sheet, header_row, answer_column)
    questions = []
    previous = 0
    for row, column in sorted(sheet.cells):
        if row <= header_row or column != number_column:
            continue
        value = cell_text(sheet, (row, column))
        if not re.fullmatch(r"\d+(?:\.0+)?", value):
            continue
        number = int(value.split(".")[0])
        if number <= 0:
            continue
        if number <= previous:
            raise QuizError(f"第 {row + 1} 列題號 {number} 重複或未按順序排列。",
                            code="INVALID_NUMBERING", fixSteps="請將題號改為由上而下遞增的正整數。")
        previous = number
        area = containing_merge(sheet, row, column)
        end_row = area["endRowIndex"] if area else row + 1
        blanks = []
        descriptions = []
        for subrow in range(row, end_row):
            blank_area = containing_merge(sheet, subrow, answer_column)
            if blank_area and blank_area.get("startRowIndex", 0) != subrow:
                continue
            position = (subrow, blank_area.get("startColumnIndex", 0) if blank_area else answer_column)
            prefix = SUBQUESTION_MARKER.match(cell_text(sheet, position))
            label = prefix[0] if prefix else ""
            write_prefix = label
            if prefix and answer_header:
                next_column = blank_area["endColumnIndex"] if blank_area else answer_column + 1
                if next_column < answer_header["endColumnIndex"]:
                    target = containing_merge(sheet, subrow, next_column)
                    if target and (
                        target.get("startRowIndex", 0) != subrow
                        or target.get("startColumnIndex", 0) != next_column
                        or target["endColumnIndex"] > answer_header["endColumnIndex"]
                    ):
                        raise QuizError(f"第 {subrow + 1} 列的作答格跨出小題或作答欄。")
                    position = (subrow, next_column)
                    write_prefix = ""
            blanks.append(Blank(position, write_prefix))
            if text_column is not None:
                text = cell_text(sheet, (subrow, text_column), merged=True)
                if text and end_row > row + 1:
                    text = f"{label or f'（{len(blanks)}）'}{text}"
                descriptions.append(text)
        if not blanks:
            raise QuizError(f"第 {row + 1} 列題號 {number} 沒有獨立的填空格。",
                            code="NO_BLANK", fixSteps="請分開跨題合併的作答格，為這一題保留獨立的填空格。")
        questions.append(Question(str(number), "\n".join(descriptions).strip(), tuple(blanks)))
        if len(questions) > 200:
            raise QuizError("每份學習單最多匯入 200 題。",
                            code="TOO_MANY_QUESTIONS", fixSteps="請將學習單拆成題數不超過 200 的工作表。")
    if not questions:
        raise QuizError("找不到題目，請確認表頭下方有正整數題號。",
                        code="NO_QUESTIONS", fixSteps="請在題號欄加入至少一個正整數題號。")
    if not any("{{QUIZ" in cell.get("note", "").upper() for cell in sheet.cells.values()):
        return questions
    positions = markers(sheet)
    expected = {
        f"{question.number}-{index}"
        for question in questions
        for index in range(1, len(question.blanks) + 1)
    }
    missing = sorted(expected - positions.keys())
    unknown = sorted(positions.keys() - expected)
    if missing or unknown:
        details = []
        if missing:
            details.append("缺少：" + "、".join(missing))
        if unknown:
            details.append("無對應小題：" + "、".join(unknown))
        raise QuizError("作答佔位符不完整或不符題號。" + "；".join(details))
    return [
        Question(question.number, question.text, tuple(
            Blank(positions[f"{question.number}-{index}"], "")
            for index in range(1, len(question.blanks) + 1)
        ))
        for question in questions
    ]


def markers(sheet):
    positions = {}
    errors = []
    for (row, column), cell in sorted(sheet.cells.items()):
        note = cell.get("note", "").strip()
        if "{{QUIZ" not in note.upper():
            continue
        label = cell_name(row, column)
        match = MARKER.fullmatch(note)
        if not match:
            errors.append(f"{label} 的佔位符格式錯誤或含多個標記")
            continue
        question = match[1].upper()
        if question in positions:
            other = cell_name(*positions[question])
            errors.append(f"{label} 與 {other} 的題號 {question} 重複")
        if any(
            area.get("startRowIndex", 0) <= row < area["endRowIndex"]
            and area.get("startColumnIndex", 0) <= column < area["endColumnIndex"]
            for area in sheet.merges
        ):
            errors.append(f"{label} 是合併格")
        positions[question] = (row, column)
    if errors:
        raise QuizError(f"工作表「{sheet.title}」：" + "、".join(errors))
    if not positions:
        raise QuizError(f"工作表「{sheet.title}」找不到題目標記。")
    return positions


def make_plan(sheet, expected, results):
    positions = markers(sheet)
    if positions.keys() != set(expected):
        raise QuizError("原工作表的題目標記集合已變更。", 409)
    preview = []
    writes = {}
    conflicts = []
    for result in results:
        if result["winner"] is None:
            continue
        question, answer = result["question"], result["answer"]
        position = positions[question]
        value = sheet.cells[position].get("userEnteredValue")
        same = value == {"stringValue": answer}
        label = cell_name(*position)
        if value is None:
            writes[position] = answer
        elif not same:
            conflicts.append(f"{question}（{label}）")
        preview.append({"question": question, "cell": label, "answer": answer, "same": same})
    if conflicts:
        raise QuizError("以下填空已有其他內容，整批未寫入：" + "、".join(conflicts), 409)
    return {"title": sheet.title, "items": preview}, writes


def guided_plan(sheet, expected, results):
    header = header_columns(sheet)
    if not header:
        raise QuizError("原工作表找不到題號與作答表頭。", 409)
    current = guided_questions(sheet, header)
    old_layout = {item.number: tuple(blank.position for blank in item.blanks) for item in expected}
    new_layout = {item.number: tuple(blank.position for blank in item.blanks) for item in current}
    for number in dict.fromkeys((*old_layout, *new_layout)):
        if old_layout.get(number) != new_layout.get(number):
            raise QuizError(f"第 {number} 題的填空格位置已變更，沒有寫入任何格子。", 409)
    winners = {item["question"]: item["answer"] for item in results if item["winner"]}
    items, writes = [], {}
    for question in expected:
        if question.number not in winners:
            continue
        for blank, answer in zip(question.blanks, winners[question.number], strict=True):
            value = blank.prefix + answer
            same = sheet.cells.get(blank.position, {}).get("userEnteredValue") == {"stringValue": value}
            items.append({"question": question.number, "cell": cell_name(*blank.position),
                          "answer": answer, "same": same})
            writes[blank.position] = value
    return {"title": sheet.title, "items": items}, writes


class DemoSheets:
    def __init__(self, path=None):
        path = path or Path(__file__).with_name("demo_sheets.json")
        self.books = json.loads(path.read_text(encoding="utf-8"))

    def catalog(self, book):
        if book not in self.books:
            raise QuizError("找不到合成範本。", 404)
        return [
            {"id": item["id"], "title": item["title"]}
            for item in self.books[book]
        ]

    def _record(self, source):
        for record in self.books.get(source.book, []):
            if record["id"] == source.sheet_id:
                return record
        raise QuizError("找不到原工作表，可能已遭移除或替換。", 404)

    def read(self, source):
        record = self._record(source)
        cells = {
            (item["row"], item["column"]): deepcopy(item["data"])
            for item in record["cells"]
        }
        return Sheet(record["title"], cells, deepcopy(record.get("merges", [])))

    def editable(self, source):
        return not self._record(source).get("readonly")

    def write(self, source, writes):
        record = self._record(source)
        if record.get("readonly"):
            raise QuizError("工作表為唯讀，請確認編輯權限。", 403)
        indexed = {(item["row"], item["column"]): item for item in record["cells"]}
        for position in writes:
            if position not in indexed:
                raise QuizError("目標填空不存在。", 409)
        for position, answer in writes.items():
            indexed[position]["data"]["userEnteredValue"] = {"stringValue": answer}

    def write_guided(self, source, writes):
        record = self._record(source)
        if record.get("readonly"):
            raise QuizError("工作表為唯讀，請確認編輯權限。", 403)
        backup = deepcopy(record)
        backup["id"] = max(item["id"] for item in self.books[source.book]) + 1
        backup["title"] = backup_name(record["title"], self.books[source.book])
        indexed = {(item["row"], item["column"]): item for item in record["cells"]}
        for (row, column), answer in writes.items():
            position = (row, column)
            if position not in indexed:
                indexed[position] = {"row": row, "column": column, "data": {}}
                record["cells"].append(indexed[position])
            indexed[position]["data"]["userEnteredValue"] = {"stringValue": answer}
        self.books[source.book].append(backup)


class GoogleSheets:
    def __init__(self, credential_provider=None):
        self.credential_provider = credential_provider

    @staticmethod
    def book_id(value):
        match = re.fullmatch(
            r"https://docs\.google\.com/spreadsheets/d/([\w-]+)(?:[/?#][^\s]*)?",
            value,
            re.ASCII,
        )
        book = match[1] if match else value
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", book):
            raise QuizError("請輸入 Google 試算表網址或 ID。")
        return book

    def _client(self, api="sheets", version="v4"):
        import google.auth
        from google_auth_httplib2 import AuthorizedHttp
        from googleapiclient.discovery import build
        import httplib2

        if self.credential_provider:
            credentials = self.credential_provider()
        else:
            credentials, _ = google.auth.default(scopes=SCOPES)
        transport = AuthorizedHttp(credentials, http=httplib2.Http(timeout=12))
        return build(api, version, http=transport, cache_discovery=False)

    def _call(self, operation, *, writing=False, drive=False):
        from google.auth.exceptions import GoogleAuthError, TransportError
        from googleapiclient.errors import HttpError
        from httplib2 import HttpLib2Error

        # 第三方用戶端的錯誤可能含請求細節，統一由此轉譯。
        for name in ("google", "google.auth", "googleapiclient", "google_auth_httplib2", "httplib2"):
            logging.getLogger(name).setLevel(logging.CRITICAL + 1)

        unavailable = "無法讀取 Google 試算表，請檢查網路後重試。"
        uncertain = "寫回結果未確認，請重新預覽原表後再重試。"
        try:
            with (self._client("drive", "v3") if drive else self._client()) as service:
                resource = service.files() if drive else service.spreadsheets()
                return operation(resource).execute(num_retries=0)
        except HttpError as error:
            status = error.resp.status
            if status == 401:
                raise QuizError("Google 授權已失效，請恢復授權後重試。", 401) from None
            if status == 403:
                message = "工作表為唯讀或缺少編輯權限。" if writing else "無權讀取此試算表，請確認 Google 取用權限。"
                raise QuizError(message, 403) from None
            if status == 404:
                raise QuizError("找不到試算表或原工作表。", 404) from None
            if writing and status < 500 and status not in (408, 429):
                raise QuizError("Google Sheets 拒絕這批寫入，請確認原工作表與編輯權限。", 409) from None
            raise QuizError(uncertain if writing else unavailable, 503) from None
        except (OSError, HttpLib2Error, TransportError):
            raise QuizError(uncertain if writing else unavailable, 503) from None
        except GoogleAuthError:
            raise QuizError("Google 授權未設定或已過期，請恢復授權後重試。", 401) from None

    def catalog(self, book):
        response = self._call(lambda api: api.get(
            spreadsheetId=book, fields="sheets(properties(sheetId,title,sheetType))"
        ))
        return [
            {"id": props["sheetId"], "title": props["title"]}
            for item in response.get("sheets", [])
            if (props := item["properties"]).get("sheetType") == "GRID"
        ]

    def editable(self, source):
        response = self._call(lambda api: api.get(
            fileId=source.book, fields="capabilities(canEdit)", supportsAllDrives=True,
        ), drive=True)
        return bool(response.get("capabilities", {}).get("canEdit"))

    def read(self, source):
        response = self._call(lambda api: api.getByDataFilter(
            spreadsheetId=source.book,
            body={"dataFilters": [{"gridRange": {"sheetId": source.sheet_id}}]},
            fields=GRID_FIELDS,
        ))
        for sheet in response.get("sheets", []):
            if sheet["properties"]["sheetId"] != source.sheet_id:
                continue
            cells = {}
            for grid in sheet.get("data", []):
                for row, row_data in enumerate(grid.get("rowData", []), grid.get("startRow", 0)):
                    for col, cell in enumerate(row_data.get("values", []), grid.get("startColumn", 0)):
                        if cell:
                            cells[row, col] = cell
            return Sheet(sheet["properties"]["title"], cells, sheet.get("merges", []))
        raise QuizError("找不到原工作表，可能已遭移除或替換。", 404)

    def write(self, source, writes, *, backup=None):
        requests = [{"duplicateSheet": {
            "sourceSheetId": source.sheet_id, "newSheetName": backup,
        }}] if backup else []
        requests.extend(
            {"updateCells": {
                "start": {"sheetId": source.sheet_id, "rowIndex": row, "columnIndex": col},
                "rows": [{"values": [{"userEnteredValue": {"stringValue": answer}}]}],
                "fields": "userEnteredValue",
            }}
            for (row, col), answer in writes.items()
        )
        self._call(lambda api: api.batchUpdate(
            spreadsheetId=source.book, body={"requests": requests}
        ), writing=True)

    def write_guided(self, source, writes):
        sheets = self.catalog(source.book)
        title = next((item["title"] for item in sheets if item["id"] == source.sheet_id), None)
        if title is None:
            raise QuizError("找不到原工作表。", 404)
        self.write(source, writes, backup=backup_name(title, sheets))
