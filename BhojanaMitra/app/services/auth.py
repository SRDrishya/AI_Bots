"""Sign-in: every API request carries a Firebase ID token (from Google or mobile-OTP sign-in in the
React app). We verify it here with Google's public keys, so the backend needs no Firebase secret,
only the project id (FIREBASE_PROJECT_ID).

Verified tokens are cached until they expire, so Google's keys aren't fetched on every request.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)

UID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}")   # Firebase uids; also used as a folder name


@dataclass(frozen=True)
class User:
    uid: str
    name: str | None = None
    email: str | None = None
    phone: str | None = None


class AuthError(Exception):
    """The request isn't signed in (missing, invalid or expired token)."""


# token -> verified claims. Injectable so tests don't need real Firebase tokens.
Verifier = Callable[[str], dict]


def firebase_verifier(project_id: str) -> Verifier:
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    session = google_requests.Request()

    def verify(token: str) -> dict:
        return id_token.verify_firebase_token(token, session, audience=project_id)

    return verify


class Authenticator:
    def __init__(self, verifier: Verifier | None):
        self.verifier = verifier
        self._cache: dict[str, tuple[float, User]] = {}
        self._lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return self.verifier is not None

    def user_for(self, token: str) -> User:
        if not self.verifier:
            raise AuthError("sign-in is not set up (FIREBASE_PROJECT_ID missing)")
        now = time.time()
        with self._lock:
            cached = self._cache.get(token)
            if cached and cached[0] > now:
                return cached[1]
        try:
            claims = self.verifier(token)
        except Exception as exc:   # google-auth raises several error types for bad tokens
            raise AuthError(f"invalid token: {exc}") from exc
        uid = claims.get("sub") or claims.get("user_id") or ""
        if not UID_PATTERN.fullmatch(uid):
            raise AuthError("token has no usable user id")
        user = User(uid=uid, name=claims.get("name"), email=claims.get("email"), phone=claims.get("phone_number"))
        expires = float(claims.get("exp", now + 300))
        with self._lock:
            if len(self._cache) > 5000:   # drop expired entries now and then
                self._cache = {t: v for t, v in self._cache.items() if v[0] > now}
            self._cache[token] = (expires, user)
        return user
