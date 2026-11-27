from contextlib import contextmanager
from hmac import compare_digest
from itertools import count
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from flask import Flask, Response, g, jsonify, redirect, request, url_for
from flask_sock import Sock
from werkzeug.exceptions import HTTPException

from .quiz import Quiz, QuizError
from .google_login import GoogleLogin
from .sheets import (
    DemoSheets, GoogleSheets, Source, cell_name, cell_text, guided_plan, guided_questions,
    header_columns, make_plan, markers,
)

ROLES = ("teacher", "student")


def create_app(teacher_code, *, mode="demo", sheets=None):
    app = Flask(__name__)
    app.config.update(
        MAX_CONTENT_LENGTH=64 * 1024,
        TRUSTED_HOSTS=["127.0.0.1", "localhost"],
        SOCK_SERVER_OPTIONS={"max_message_size": 1024, "ping_interval": 20},
    )
    sock = Sock(app)
    oauth = GoogleLogin() if mode == "google" and teacher_code is None else None
    store = sheets if sheets is not None else (
        DemoSheets() if mode == "demo" else GoogleSheets((lambda: g.google_credentials) if oauth else None)
    )
    quiz = Quiz()
    sheet_lock = Lock()
    sessions = {}
    approved_preview = None
    teacher_identity = None
    pending_import = None
    socket_version = count(1)

    @app.before_request
    def same_origin():
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if (origin and origin != request.host_url.rstrip("/")) or not request.is_json:
                raise QuizError("請從本機應用程式送出操作。", 403)

    @app.after_request
    def response_headers(response):
        policy = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        if oauth and request.path == "/teacher/":
            policy += (
                "; script-src 'self' https://apis.google.com https://accounts.google.com"
                "; frame-src https://docs.google.com https://drive.google.com https://accounts.google.com"
                "; connect-src 'self' https://www.googleapis.com https://apis.google.com"
                "; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://*.googleusercontent.com"
            )
        response.headers.update({
            "Cache-Control": "no-store",
            "Content-Security-Policy": policy,
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        })
        return response

    @app.errorhandler(QuizError)
    def quiz_error(error):
        return {"error": str(error), **error.details}, error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        return {"error": "無法處理這個請求，請確認頁面或輸入內容。"}, error.code

    def body():
        content = request.get_json()
        if not isinstance(content, dict):
            raise QuizError("輸入格式錯誤。")
        return content

    def role_cookie(role):
        return f"vibe_{role}"

    def role_path(role):
        return f"/{role}/"

    def authorized(role, value):
        if role == "student":
            return value in quiz.members
        return role in sessions and sessions[role] == value

    def current_token(role):
        value = request.cookies.get(role_cookie(role))
        if role == "student" or (oauth and role == "teacher"):
            value = request.headers.get("Authorization", "").removeprefix("Bearer ")
        with quiz.changed:
            if not authorized(role, value):
                raise QuizError("請先登入或重新加入活動。", 401)
            if oauth and role == "teacher":
                g.google_credentials = teacher_identity[1]
        return value

    def require_teacher(role):
        if role != "teacher":
            raise QuizError("只有老師可以操作。", 403)

    @contextmanager
    def sheet_operation(step):
        if not sheet_lock.acquire(blocking=step != "write"):
            raise QuizError("工作表操作進行中，請稍後再寫回。", 409)
        try:
            yield
        finally:
            sheet_lock.release()

    def book_id(value):
        if not isinstance(value, str) or not value.strip():
            raise QuizError("請選擇範本或輸入 Google 試算表網址。")
        value = value.strip()
        return value if mode == "demo" else GoogleSheets.book_id(value)

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/prototype/")
    def prototype():
        return app.send_static_file("prototype.html")

    @app.get("/<role>/")
    def panel(role):
        if role not in ROLES:
            raise QuizError("找不到這個角色。", 404)
        return app.send_static_file("index.html")

    @app.get("/teacher/login-options")
    def login_options():
        return {"google": bool(oauth)}

    @app.post("/teacher/google/start")
    def google_start():
        if not oauth:
            raise QuizError("目前採用本機示範登入。", 404)
        with quiz.changed:
            return oauth.start(url_for("google_callback", _external=True))

    @app.get("/teacher/google/callback")
    def google_callback():
        nonlocal teacher_identity
        if not oauth:
            raise QuizError("目前採用本機示範登入。", 404)
        state = request.args.get("state")
        with quiz.changed:
            attempt = oauth.attempts.get(state)
            if not attempt or attempt["expires"] <= monotonic() or attempt["processing"]:
                raise QuizError("Google 登入已逾時，請重試。", 400)
            attempt["processing"] = True
        try:
            code = request.args.get("code")
            if not code:
                raise QuizError("已取消登入。", 400)
            identity = oauth.exchange(code, attempt)
            with quiz.changed:
                if attempt["expires"] <= monotonic():
                    raise QuizError("Google 登入已逾時，請重試。", 400)
                teacher_identity = identity
                value = token_urlsafe(32)
                sessions["teacher"] = value
                attempt["result"] = {"token": value}
                quiz.changed.notify_all()
        except QuizError as error:
            with quiz.changed:
                attempt["result"] = {"error": str(error)}
        return redirect(url_for("google_complete"), code=303)

    @app.get("/teacher/google/complete")
    def google_complete():
        return Response("已完成 Google 登入請求，請返回原本的分頁。", mimetype="text/plain")

    @app.post("/teacher/google/claim")
    def google_claim():
        data = body()
        with quiz.changed:
            state = data.get("state")
            attempt = oauth.attempts.get(state) if oauth and isinstance(state, str) else None
            claim = data.get("claim")
            if not attempt or attempt["expires"] <= monotonic() or not isinstance(claim, str) or (
                not compare_digest(attempt["claim"].encode(), claim.encode("utf-8", errors="replace"))
            ):
                raise QuizError("Google 登入已逾時，請重試。", 400)
            if "result" not in attempt:
                return {"pending": True}
            del oauth.attempts[state]
            return attempt["result"]

    @app.post("/teacher/picker-token")
    def picker_token():
        from google.auth.exceptions import GoogleAuthError
        from google_auth_httplib2 import Request as GoogleRequest
        import httplib2

        token = current_token("teacher")
        if not oauth:
            raise QuizError("檔案選擇器需要 Google 登入。", 404)
        with sheet_operation("picker"):
            credentials = g.google_credentials
            try:
                if not credentials.valid:
                    credentials.refresh(GoogleRequest(httplib2.Http(timeout=12)))
            except (GoogleAuthError, OSError):
                raise QuizError("Google 授權已失效，請回首頁重新登入。", 401) from None
            with quiz.changed:
                if not authorized("teacher", token):
                    raise QuizError("老師登入已失效，請回首頁重新登入。", 401)
            return {"accessToken": credentials.token, "apiKey": oauth.settings["API_KEY"], "appId": oauth.settings["APP_ID"]}

    @app.post("/<role>/login")
    def login(role):
        if role != "teacher":
            raise QuizError("找不到這個登入入口。", 404)
        code = body().get("code")
        with quiz.changed:
            expected = teacher_code
            if not expected or not isinstance(code, str) or not compare_digest(
                expected.encode("utf-8"), code.encode("utf-8", errors="replace")
            ):
                raise QuizError("登入資料無效，請確認老師通行碼。", 401)
            value = token_urlsafe(32)
            sessions[role] = value
            quiz.changed.notify_all()
        response = jsonify(ok=True)
        response.set_cookie(role_cookie(role), value, path=role_path(role), httponly=True, samesite="Strict")
        return response

    @app.get("/activity")
    def activity():
        return quiz.public_activity()

    @app.post("/student/join")
    def join_activity():
        with quiz.changed:
            token = request.headers.get("Authorization", "").removeprefix("Bearer ")
            if token not in quiz.members:
                token = token_urlsafe(32)
            group = quiz.join(token, body().get("group"))
            return {"token": token, "group": group}

    @app.get("/<role>/state")
    def state(role):
        with quiz.changed:
            token = current_token(role)
            response = quiz.snapshot(quiz.members[token] if role == "student" else role)
            if role == "teacher":
                response["mode"] = mode
                if oauth:
                    response["account"] = teacher_identity[0]
            return response

    @app.get("/<role>/results/<question>")
    def question_result(role, question):
        with quiz.changed:
            token = current_token(role)
            group = quiz.members[token] if role == "student" else role
            if not quiz.current:
                raise QuizError("目前沒有活動。", 404)
            item = next((item for item in quiz.rounds if item.question == question), None)
            if not item:
                raise QuizError("沒有這一題。", 404)
            if item.phase != "closed":
                raise QuizError("這一題還沒結束，結果尚未公布。", 409)
            return next(result for result in quiz.snapshot(group)["results"] if result["question"] == question)

    @app.get("/<role>/events")
    def events(role):
        if role == "student" or (oauth and role == "teacher"):
            raise QuizError("此活動請透過 WebSocket 同步。", 400)
        value = current_token(role)

        def stream():
            for snapshot in quiz.updates(role, lambda: authorized(role, value)):
                if snapshot is None:
                    yield ": 維持連線\n\n"
                else:
                    yield f"data: {app.json.dumps(snapshot)}\n\n"

        return Response(stream(), mimetype="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @sock.route("/<role>/socket")
    def socket_updates(ws, role):
        if role not in ROLES or request.headers.get("Origin") != request.host_url.rstrip("/"):
            ws.close(reason=1008)
            return
        hello = ws.receive(timeout=5)
        if not isinstance(hello, str):
            ws.close(reason=1008)
            return
        token = hello if role == "student" or (oauth and role == "teacher") else request.cookies.get(role_cookie(role))
        public = role == "student" and not token
        with quiz.changed:
            if not public and not authorized(role, token):
                ws.close(reason=1008)
                return
            group = quiz.members.get(token) if role == "student" else role

        def still_authorized():
            return ws.connected and (public or (authorized(role, token) and (
                role != "student" or quiz.members.get(token) == group
            )))

        for snapshot in quiz.updates(group, still_authorized, public=public):
            if snapshot is not None:
                ws.send(app.json.dumps({**snapshot, "version": next(socket_version)}))
        ws.close(reason=1008)

    @app.post("/<role>/action")
    def action(role):
        nonlocal approved_preview, pending_import
        value = current_token(role)
        data = body()
        step = data.get("action")
        if step == "submit":
            with quiz.changed:
                current_token(role)
                group = quiz.members.get(value) if role == "student" else role
                if role != "student" or data.get("group", group) != group:
                    raise QuizError("只能代表自己的學生組別作答。", 403)
                quiz.submit(group, data.get("round"), data.get("answer"), data.get("submission_id"))
                return {"submitted": True}

        require_teacher(role)
        if step in ("start", "close", "next", "judge", "configure"):
            with quiz.changed:
                current_token(role)
                if step == "judge":
                    quiz.judge(data.get("round"), data.get("group"), data.get("accept"))
                    return {"ok": True}
                if step == "configure":
                    group_count = data.get("groups")
                    if type(group_count) is not int or not 2 <= group_count <= 20:
                        raise QuizError("組數必須是 2 到 20 之間的整數。")
                    if data.get("create") is True:
                        if quiz.group_count:
                            raise QuizError("已有活動，無法再建立。", 409)
                        if not pending_import:
                            raise QuizError("請先匯入學習單。", 409)
                        quiz.load(*pending_import)
                        pending_import = None
                    quiz.configure(group_count)
                    return {"activity": quiz.public_activity()}
                quiz.advance(step, data.get("round"))
                return {"ok": True}

        with sheet_operation(step):
            if step == "catalog":
                book = book_id(data.get("book"))
                available = store.catalog(book)
                response = {"sheets": available}
                if available and data.get("guided") is True:
                    response["defaultSheet"] = next((
                        option["id"] for option in available
                        if header_columns(store.read(Source(book, option["id"])))
                    ), available[0]["id"])
                return response
            if step == "import":
                sheet_id = data.get("sheet")
                if type(sheet_id) is not int or sheet_id < 0:
                    raise QuizError("請選擇工作表。")
                source = Source(book_id(data.get("book")), sheet_id)
                sheet = store.read(source)
                header = header_columns(sheet)
                if not header and oauth:
                    rows = {}
                    for position in sorted(sheet.cells):
                        value = cell_text(sheet, position)
                        if value:
                            rows.setdefault(position[0], []).append(value)
                    found = next((row for row in rows.values() if len(row) >= 2), [])
                    return {
                        "error": f"「{sheet.title}」找不到表頭。請修正欄名後重新讀取。",
                        "code": "NO_HEADER", "foundHeaders": found,
                        "acceptedHeaders": ["題號／編號／題次", "作答／答案／回答", "題目／問題／題幹（可省略）"],
                    }, 400
                details = guided_questions(sheet, header) if header else None
                editable = store.editable(source) if details and hasattr(store, "editable") else None
                questions = [item.number for item in details] if details else list(markers(sheet))
                with quiz.changed:
                    current_token(role)
                    if oauth or data.get("prepare") is True:
                        pending_import = (source, questions, details)
                    else:
                        if quiz.group_count:
                            raise QuizError("已有活動，無法替換學習單。", 409)
                        quiz.load(source, questions, details)
                        approved_preview = None
                response = {"title": sheet.title, "questions": questions}
                if details:
                    response["editable"] = editable
                    response["header"] = {"row": header[0] + 1, "columns": [
                        cell_name(0, column)[:-1] for column in (header[1], header[3], header[2]) if column is not None
                    ]}
                    response["details"] = [
                        {"question": item.number, "text": item.text,
                         "cells": [cell_name(*blank.position) for blank in item.blanks]}
                        for item in details
                    ]
                return response
            if step not in ("preview", "write"):
                raise QuizError("找不到指定操作。")

            with quiz.changed:
                current_token(role)
                source = quiz.source
                snapshot = quiz.snapshot(role)
                guided = bool(quiz.current and quiz.current.details)
                if guided and not snapshot["finished"]:
                    raise QuizError("活動還沒結束，結束最後一題後才能寫回。", 409)
                expected = [item.details if guided else item.question for item in quiz.rounds]
                results = snapshot["results"]
            if not any(item["winner"] for item in results):
                return {"message": "目前沒有可寫回的答案。", "items": []}

            sheet = store.read(source)
            plan = guided_plan if guided else make_plan
            preview, changes = plan(sheet, expected, results)
            if step == "preview":
                identifier = token_urlsafe(18)
                approved_preview = (identifier, value, source, preview)
                return {**preview, "preview": identifier}

            with quiz.changed:
                current_token(role)
                if quiz.snapshot(role)["results"] != results:
                    raise QuizError("課堂結果已變更，請重新預覽。", 409)
            if approved_preview != (data.get("preview"), value, source, preview):
                raise QuizError("寫回清單已變更或尚未預覽，請重新預覽。", 409)
            approved_preview = None
            if changes and guided:
                store.write_guided(source, changes)
            elif changes:
                store.write(source, changes)
            try:
                verified, pending = plan(store.read(source), expected, results)
                if guided:
                    pending = [item for item in verified["items"] if not item["same"]]
            except QuizError:
                raise QuizError("無法核對寫回結果，請檢查原表並重新預覽。", 503) from None
            if pending or [item["cell"] for item in verified["items"]] != [
                item["cell"] for item in preview["items"]
            ]:
                raise QuizError("寫回結果有變動，請檢查原表並重新預覽。", 409)
            return {**verified, "message": f"已寫入 {len(changes)} 格，略過 {len(preview['items']) - len(changes)} 格。"}

    return app
