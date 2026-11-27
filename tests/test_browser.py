from copy import deepcopy
import json
import logging
import os
from secrets import token_urlsafe
from threading import Thread
import unittest

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from vibe_quiz.app import create_app
from vibe_quiz.sheets import DemoSheets, Source, markers


class BrowserTests(unittest.TestCase):
    def start_server(self, code, store):
        server = make_server("127.0.0.1", 0, create_app(code, sheets=store), threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_three_pages_and_both_guided_notes_layouts(self):
        store = DemoSheets()
        initial = deepcopy(store.books)
        code = token_urlsafe(16)
        logger = logging.getLogger("werkzeug")
        old_level = logger.level
        logger.setLevel(logging.ERROR)
        self.addCleanup(logger.setLevel, old_level)
        errors = []
        with sync_playwright() as playwright:
            channel = os.environ.get("VIBE_QUIZ_BROWSER_CHANNEL")
            browser = playwright.chromium.launch(channel=channel)
            try:
                context = browser.new_context()
                context.on("page", lambda page: page.on("pageerror", lambda error: errors.append(str(error))))
                def open_teacher():
                    base = self.start_server(code, store)
                    page = context.new_page()
                    page.goto(base + "/teacher/")
                    page.locator("#code").fill(code)
                    page.get_by_role("button", name="登入").click()
                    expect(page.locator("#connection")).to_have_text("已同步")
                    return base, page

                def join_groups(base, teacher):
                    teacher.get_by_role("button", name="建立活動").click()
                    pages = {}
                    for group in ("1", "2"):
                        page = context.new_page()
                        page.goto(base + "/student/")
                        page.locator("#join-group").select_option(group)
                        page.get_by_role("button", name=f"加入第 {group} 組").click()
                        expect(page.locator("#connection")).to_have_text("已同步")
                        pages[group] = page
                    return pages

                for book, sheet_id, winning_group, label in [
                    ("demo-layout-a", 0, "1", "C3"), ("demo-layout-b", 47, "2", "H5")
                ]:
                    with self.subTest(book=book):
                        base, teacher = open_teacher()
                        teacher.locator("#demo-book").select_option(book)
                        teacher.get_by_role("button", name="讀取工作表").click()
                        teacher.get_by_role("button", name="匯入題目").click()
                        groups = join_groups(base, teacher)
                        expect(teacher.locator("#questions")).to_have_text("共 3 題 · Q01、Q02、Q03")
                        for page in (teacher, *groups.values()):
                            expect(page.locator("#question")).to_have_text("Q01")
                            expect(page.locator("#phase")).to_have_text("等待中")

                        teacher.get_by_role("button", name="開始搶答").click()
                        for page in groups.values():
                            expect(page.locator("#phase")).to_have_text("搶答中")

                        winner = groups[winning_group]
                        other_group = "2" if winning_group == "1" else "1"
                        other = groups[other_group]
                        token = other.evaluate('sessionStorage.getItem("quiz-student-token")')
                        auth = {"Authorization": f"Bearer {token}"}
                        before = other.request.get(f"{base}/student/state", headers=auth).json()
                        answer = f"={winning_group} 組勝出的合成答案"
                        winner.locator("#answer").fill(answer)
                        winner.get_by_role("button", name="送出答案").click()
                        expect(winner.locator("#submitted")).to_be_visible()
                        self.assertEqual(other.request.get(f"{base}/student/state", headers=auth).json(), before)
                        expect(other.locator("#results")).not_to_contain_text(answer)
                        expect(teacher.locator("#results")).not_to_contain_text(answer)
                        other.locator("#answer").fill("另一組答案")
                        other.get_by_role("button", name="送出答案").click()
                        expect(other.locator("#submitted")).to_be_visible()

                        teacher.get_by_role("button", name="結束搶答").click()
                        for page in (teacher, *groups.values()):
                            expect(page.locator("#phase")).to_have_text("已結束")
                            expect(page.locator("#results")).to_contain_text(f"{winning_group} 組得勝 · {answer}")

                        teacher.get_by_role("button", name="預覽寫回").click()
                        expect(teacher.locator("#preview-items")).to_contain_text(f"{label}｜待寫入")
                        teacher.get_by_role("button", name="確認寫回原表").click()
                        expect(teacher.locator("#notice")).to_have_text("已寫入 1 格，略過 0 格。")
                        template = initial[book][0]
                        question_cell = next(
                            row for row in template["cells"] if row["data"].get("note") == "{{QUIZ:Q01}}"
                        )
                        question_cell["data"]["userEnteredValue"] = {"stringValue": answer}
                        self.assertEqual(store.books[book], initial[book])
                        self.assertEqual(len(markers(store.read(Source(book, sheet_id)))), 3)

                        teacher.get_by_role("button", name="下一題").click()
                        for page in groups.values():
                            expect(page.locator("#question")).to_have_text("Q02")
                            expect(page.locator("#phase")).to_have_text("等待中")
                        other.reload()
                        expect(other.locator("#connection")).to_have_text("已同步")
                        expect(other.locator("#question")).to_have_text("Q02")
                        for page in (teacher, *groups.values()):
                            page.close()
                base, teacher = open_teacher()
                teacher.locator("#demo-book").select_option("demo-guided")
                teacher.get_by_role("button", name="讀取工作表").click()
                teacher.get_by_role("button", name="匯入題目").click()
                expect(teacher.locator("#import-details")).to_contain_text("F4、F5")
                groups = join_groups(base, teacher)
                teacher.get_by_role("button", name="開始搶答").click()
                student = groups["1"]
                student.locator("#answer").fill("冰")
                student.locator("#answer-2").fill("水蒸氣")
                student.get_by_role("button", name="整組送出").click()
                expect(student.locator("#submitted")).to_contain_text("等待老師判定")
                expect(groups["2"].locator("#results")).not_to_contain_text("水蒸氣")
                teacher.get_by_role("button", name="接受", exact=True).click()
                expect(groups["2"].locator("#results")).to_contain_text("水蒸氣")
                expect(teacher.locator("#preview")).to_be_disabled()
                teacher.get_by_role("button", name="下一題").click()
                expect(student.locator("#question")).to_have_text("2")
                teacher.once("dialog", lambda dialog: dialog.accept())
                teacher.get_by_role("button", name="結束搶答").click()
                teacher.get_by_role("button", name="預覽寫回").click()
                expect(teacher.locator("#preview-items")).to_contain_text("F5｜待寫入")
                teacher.once("dialog", lambda dialog: dialog.accept())
                teacher.get_by_role("button", name="確認寫回原表").click()
                expect(teacher.locator("#notice")).to_have_text("已寫入 2 格，略過 0 格。")
                self.assertEqual(len(store.books["demo-guided"]), 2)

                prototype = context.new_page()
                prototype.goto(base + "/prototype/")
                prototype.get_by_role("button", name="我是老師").click()
                prototype.get_by_role("button", name="用 Google 登入").click()
                prototype.get_by_role("button", name="取消", exact=True).click()
                expect(prototype.locator("#message")).to_have_text("已取消登入")
                prototype.get_by_role("button", name="用 Google 登入").click()
                prototype.get_by_role("button", name="模擬老師帳號").click()
                prototype.get_by_role("button", name="從 Google 雲端硬碟挑選").click()
                prototype.get_by_role("button", name="表頭錯誤範例").click()
                expect(prototype.get_by_role("heading", name="找不到表頭")).to_be_visible()
                prototype.get_by_role("button", name="重新讀取").click()
                prototype.get_by_role("button", name="確認匯入，下一步").click()
                prototype.get_by_role("button", name="模擬：驗證失敗").click()
                prototype.get_by_role("button", name="建立活動").click()
                expect(prototype.locator(".field-error")).to_have_text("模擬：驗證失敗")
                prototype.get_by_role("button", name="建立活動").click()
                for number in range(1, 5):
                    prototype.get_by_role("button", name=f"開放第 {number} 題").click()
                    if number == 3:
                        prototype.get_by_role("button", name="結束這一題").click()
                        prototype.get_by_role("button", name="結束並公布結果").click()
                    else:
                        prototype.get_by_role("button", name="不接受", exact=True).first.click()
                        prototype.get_by_role("button", name="接受", exact=True).nth(1).click()
                prototype.get_by_role("button", name="寫回 Google Sheets").click()
                prototype.get_by_role("button", name="寫回", exact=True).click()
                expect(prototype.locator("#message")).to_contain_text("寫回成功")
                prototype.get_by_role("link", name="搶答板").click()
                prototype.get_by_role("button", name="我是學生").click()
                advance = prototype.get_by_role("button", name="模擬：推進到下一個階段")
                advance.click()
                prototype.get_by_role("combobox", name="組別").select_option("2")
                prototype.get_by_role("button", name="加入第 2 組").click()
                advance.click()
                prototype.get_by_role("button", name="模擬：同組組員送出").click()
                prototype.get_by_role("button", name="模擬：不接受").click()
                expect(prototype.get_by_role("heading", name="老師沒有接受本組的答案")).to_be_visible()
                for _ in range(7):
                    advance.click()
                expect(prototype.get_by_role("heading", name="全部結果")).to_be_visible()

                base, teacher = open_teacher()
                teacher.locator("#demo-book").select_option("demo-guided")
                teacher.get_by_role("button", name="讀取工作表").click()
                teacher.get_by_role("button", name="匯入題目").click()
                teacher.locator("#group-count").fill("3")
                teacher.get_by_role("button", name="建立活動").click()
                classmates = [context.new_page(), context.new_page()]
                for classmate in classmates:
                    classmate.goto(base + "/student/")
                    classmate.locator("#join-group").select_option("3")
                    classmate.get_by_role("button", name="加入第 3 組").click()
                    expect(classmate.locator("#role-label")).to_have_text("第 3 組")
                expect(teacher.locator("#group-members")).to_contain_text("第 3 組 · 2 人")
                teacher.get_by_role("button", name="開始搶答").click()
                classmates[0].locator("#answer").fill("冰")
                classmates[0].locator("#answer-2").fill("蒸氣")
                classmates[0].get_by_role("button", name="整組送出").click()
                expect(classmates[1].locator("#submitted")).to_contain_text("等待老師判定")
                self.assertFalse(errors, json.dumps(errors, ensure_ascii=False))
            finally:
                browser.close()
