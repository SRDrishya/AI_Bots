"""Gmail API client: OAuth sign-in (PKCE), searching and reading mail, and sending the monthly report."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import logging
import re
import secrets
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlencode

import httpx
import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from app.storage import ACCOUNT, Storage

log = logging.getLogger(__name__)

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
SCOPES = ("openid email https://www.googleapis.com/auth/gmail.readonly "
          "https://www.googleapis.com/auth/gmail.send")
FLOW_TTL_SECONDS = 600
FETCH_CONCURRENCY = 8
KEYRING_USER = "gmail"
# Narrows the mailbox to likely money emails; the parser makes the real decision.
SEARCH_TERMS = ('{debited spent paid payment purchase charged "transaction" upi receipt invoice order '
                'refund refunded bill subscription renewed} -category:promotions -category:social')


class GmailError(ValueError):
    """A safe, user-facing Gmail error."""


class _TextParser(HTMLParser):
    BLOCK_TAGS = {"p", "div", "br", "tr", "li", "table", "h1", "h2", "h3", "h4"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "head"}:
            self._skip += 1
        elif tag in self.BLOCK_TAGS:
            self.parts.append("\n")
        elif tag == "td":
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "head"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def message_text(payload: dict[str, Any]) -> str:
    """Readable text of a Gmail message payload, preferring the HTML part (receipts are HTML tables)."""
    plain: list[str] = []
    markup: list[str] = []

    def walk(part: dict[str, Any]) -> None:
        data = (part.get("body") or {}).get("data", "")
        mime = part.get("mimeType", "")
        if data and mime in {"text/plain", "text/html"}:
            decoded = _b64url_decode(data).decode("utf-8", errors="replace")
            (plain if mime == "text/plain" else markup).append(decoded)
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    if markup:
        parser = _TextParser()
        parser.feed("\n".join(markup))
        text = "".join(parser.parts)
    else:
        text = "\n".join(plain)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    if response.is_error:
        detail = ""
        try:
            body = response.json()
            error = body.get("error")
            detail = str(body.get("error_description") or (error.get("message") if isinstance(error, dict) else error) or "")
        except (ValueError, AttributeError):
            pass
        raise GmailError(detail[:240] or f"Gmail request failed ({response.status_code})")
    try:
        return response.json()
    except ValueError as exc:
        raise GmailError("Gmail returned an unreadable response") from exc


class GmailClient:
    def __init__(self, storage: Storage, client_id: str, client_secret: str, redirect_base: str,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.storage = storage
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = f"{redirect_base}/api/oauth/google/callback"
        self.transport = transport
        self.pending: dict[str, dict[str, Any]] = {}
        # One keyring entry per data folder, so two copies of the app don't share a sign-in.
        self.keyring_service = "spendlens-" + hashlib.sha256(
            str(storage.root.resolve()).encode()).hexdigest()[:24]

    # ------------------------------------------------------------------ sign-in
    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def account(self) -> str:
        return self.storage.load(ACCOUNT, {}).get("email", "")

    def status(self) -> dict[str, Any]:
        email = self.account()
        try:
            token_saved = bool(keyring.get_password(self.keyring_service, KEYRING_USER))
        except KeyringError as exc:
            log.error("OS credential store unavailable: %s", exc)
            token_saved = False
        return {"configured": self.configured, "connected": bool(email and token_saved), "email": email}

    def begin_auth(self) -> str:
        if not self.configured:
            raise GmailError("Google OAuth client ID and secret are not set in backend/.env")
        now = time.monotonic()
        self.pending = {k: v for k, v in self.pending.items() if now - v["created"] < FLOW_TTL_SECONDS}
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        self.pending[state] = {"verifier": verifier, "created": now}
        params = {
            "client_id": self.client_id, "redirect_uri": self.redirect_uri, "response_type": "code",
            "scope": SCOPES, "access_type": "offline", "prompt": "consent", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        }
        return f"{AUTHORIZE_URL}?{urlencode(params)}"

    async def finish_auth(self, code: str, state: str) -> str:
        flow = self.pending.pop(state, None)
        if not flow or time.monotonic() - flow["created"] > FLOW_TTL_SECONDS:
            raise GmailError("Sign-in expired or failed its security check; please try again")
        async with self._http() as client:
            tokens = _safe_json(await client.post(TOKEN_URL, data={
                "client_id": self.client_id, "client_secret": self.client_secret, "code": code,
                "code_verifier": flow["verifier"], "grant_type": "authorization_code",
                "redirect_uri": self.redirect_uri,
            }))
            refresh_token, access_token = tokens.get("refresh_token"), tokens.get("access_token")
            if not refresh_token or not access_token:
                raise GmailError("Google did not return a usable sign-in; disconnect and try again")
            granted = tokens.get("scope", "")
            if "gmail.readonly" not in granted:
                raise GmailError("Read access to Gmail was not granted; tick the Gmail checkbox when signing in")
            profile = _safe_json(await client.get(f"{API}/profile",
                                                  headers={"Authorization": f"Bearer {access_token}"}))
        try:
            keyring.set_password(self.keyring_service, KEYRING_USER, refresh_token)
        except KeyringError as exc:
            raise GmailError("Could not save the sign-in in the operating-system credential store") from exc
        email = profile.get("emailAddress", "")
        self.storage.save(ACCOUNT, {"email": email, "can_send": "gmail.send" in granted})
        return email

    def disconnect(self) -> None:
        try:
            keyring.delete_password(self.keyring_service, KEYRING_USER)
        except PasswordDeleteError:
            pass
        except KeyringError as exc:
            raise GmailError("Could not remove the sign-in from the operating-system credential store") from exc
        self.storage.save(ACCOUNT, {})

    async def _access_token(self, client: httpx.AsyncClient) -> str:
        try:
            refresh_token = keyring.get_password(self.keyring_service, KEYRING_USER)
        except KeyringError as exc:
            raise GmailError("The operating-system credential store is unavailable") from exc
        if not refresh_token or not self.account():
            raise GmailError("Gmail is not connected")
        payload = _safe_json(await client.post(TOKEN_URL, data={
            "client_id": self.client_id, "client_secret": self.client_secret,
            "refresh_token": refresh_token, "grant_type": "refresh_token",
        }))
        token = payload.get("access_token")
        if not token:
            raise GmailError("Could not refresh the Gmail sign-in; reconnect the account")
        return token

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=30, transport=self.transport)

    # ------------------------------------------------------------------ reading
    async def fetch_messages(self, start: datetime, end: datetime, skip_ids: set[str]) -> list[dict[str, Any]]:
        """All likely money emails received in [start, end), minus ones already processed."""
        query = f"after:{int(start.timestamp())} before:{int(end.timestamp())} {SEARCH_TERMS}"
        async with self._http() as client:
            token = await self._access_token(client)
            headers = {"Authorization": f"Bearer {token}"}
            ids: list[str] = []
            page_token = ""
            while True:
                params = {"q": query, "maxResults": "500"}
                if page_token:
                    params["pageToken"] = page_token
                listing = _safe_json(await client.get(f"{API}/messages", headers=headers, params=params))
                ids.extend(m["id"] for m in listing.get("messages", []) if m["id"] not in skip_ids)
                page_token = listing.get("nextPageToken", "")
                if not page_token:
                    break
            gate = asyncio.Semaphore(FETCH_CONCURRENCY)

            async def fetch(message_id: str) -> dict[str, Any]:
                async with gate:
                    return _safe_json(await client.get(f"{API}/messages/{message_id}", headers=headers,
                                                       params={"format": "full"}))

            raw = await asyncio.gather(*(fetch(i) for i in ids), return_exceptions=True)
        messages = []
        for item in raw:
            if isinstance(item, BaseException):
                log.warning("Skipped an unreadable Gmail message: %s", item)
                continue
            messages.append(self._simplify(item))
        return messages

    def _simplify(self, message: dict[str, Any]) -> dict[str, Any]:
        payload = message.get("payload") or {}
        headers = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers", [])}
        received = datetime.fromtimestamp(int(message.get("internalDate", "0")) / 1000, tz=timezone.utc)
        thread_id = message.get("threadId", "")
        account = self.account()
        url = (f"https://mail.google.com/mail/?{urlencode({'authuser': account})}#all/{thread_id}"
               if thread_id else "")
        return {
            "id": message.get("id", ""),
            "sender": headers.get("from", ""),
            "subject": headers.get("subject", "(No subject)"),
            "text": message_text(payload),
            "received_at": received,
            "url": url,
        }

    # ------------------------------------------------------------------ sending
    async def send_to_self(self, subject: str, html_body: str, text_body: str) -> str:
        if not self.storage.load(ACCOUNT, {}).get("can_send"):
            raise GmailError("Send permission was not granted; disconnect and reconnect Gmail to allow it")
        email = EmailMessage()
        email["To"] = email["From"] = self.account()
        email["Subject"] = subject
        email.set_content(text_body)
        email.add_alternative(html_body, subtype="html")
        raw = base64.urlsafe_b64encode(email.as_bytes()).decode()
        async with self._http() as client:
            token = await self._access_token(client)
            _safe_json(await client.post(f"{API}/messages/send", headers={"Authorization": f"Bearer {token}"},
                                         json={"raw": raw}))
        return self.account()
