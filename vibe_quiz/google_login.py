import hashlib
import json
import logging
import os
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from google.oauth2.credentials import Credentials

from .quiz import QuizError

TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_FILE = "https://www.googleapis.com/auth/drive.file"
SCOPES = ("openid", "email", DRIVE_FILE)


class GoogleLogin:
    def __init__(self):
        self.settings = {
            key: os.environ.get(f"GOOGLE_{key}", "").strip()
            for key in ("CLIENT_ID", "CLIENT_SECRET", "API_KEY", "APP_ID")
        }
        self.attempts = {}
        missing = [f"GOOGLE_{key}" for key, value in self.settings.items() if not value]
        if missing:
            logging.getLogger(__name__).warning("Google 登入尚未設定：%s", ", ".join(missing))

    def start(self, redirect):
        if not all(self.settings.values()):
            raise QuizError("伺服器尚未設定 Google 登入，請參考 README。", 503)
        now = monotonic()
        self.attempts = {key: value for key, value in self.attempts.items() if value["expires"] > now}
        if len(self.attempts) >= 32:
            raise QuizError("登入要求過多，請稍後再試。", 429)
        state, claim, verifier = token_urlsafe(32), token_urlsafe(32), token_urlsafe(48)
        self.attempts[state] = {
            "claim": claim, "verifier": verifier, "redirect": redirect, "expires": now + 300,
            "processing": False,
        }
        challenge = urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params = urlencode({
            "client_id": self.settings["CLIENT_ID"], "redirect_uri": redirect,
            "response_type": "code", "scope": " ".join(SCOPES),
            "access_type": "offline", "prompt": "select_account consent", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })
        return {"url": f"https://accounts.google.com/o/oauth2/v2/auth?{params}", "state": state, "claim": claim}

    def exchange(self, code, attempt):
        deadline = monotonic() + 15
        token_request = Request(TOKEN_URL, data=urlencode({
            "code": code, "client_id": self.settings["CLIENT_ID"],
            "client_secret": self.settings["CLIENT_SECRET"], "grant_type": "authorization_code",
            "redirect_uri": attempt["redirect"], "code_verifier": attempt["verifier"],
        }).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urlopen(token_request, timeout=15) as response:
                tokens = json.load(response)
            if DRIVE_FILE not in tokens.get("scope", "").split():
                raise QuizError("需要同意存取 Google 試算表才能使用老師功能。", 403)
            identity = Request("https://openidconnect.googleapis.com/v1/userinfo", headers={
                "Authorization": f"Bearer {tokens['access_token']}",
            })
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            with urlopen(identity, timeout=remaining) as response:
                profile = json.load(response)
            email = profile["email"]
            if not profile.get("email_verified") or not isinstance(email, str) or "@" not in email:
                raise ValueError
            expires = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=int(tokens["expires_in"]))
            credentials = Credentials(
                tokens["access_token"], refresh_token=tokens["refresh_token"],
                token_uri=TOKEN_URL, client_id=self.settings["CLIENT_ID"],
                client_secret=self.settings["CLIENT_SECRET"], expiry=expires,
            )
            return {"name": email.split("@", 1)[0], "email": email}, credentials
        except (OSError, KeyError, TypeError, ValueError):
            raise QuizError("Google 登入未完成，請再試一次。", 503) from None
