"""Gmail Drafts of info@osivex.com. The only module that talks to the Gmail API.

The agent never sends email (CLAUDE.md rule 1). The scope is `gmail.compose`, which
Google also lets send mail, so the guard is in our code, in three layers:

1. This client knows exactly four requests (ALLOWED): read the mailbox address,
   read one draft (only to learn whether it is still in Drafts: 404 = sent or
   deleted), create a draft, replace a draft. Any other method or path is refused
   before a request is made.
2. tests/test_never_send.py fails if any send call, send endpoint, SMTP library or
   wider Gmail scope appears anywhere in the code.
3. The mailbox is checked first (`mailbox()`): drafts are only made when the signed-in
   account is info@osivex.com.

Requests go through google-auth's AuthorizedSession (no extra dependency) and
osivex/retry.py (GMAIL policy). Errors never contain the token or the message text.
"""
from __future__ import annotations

import base64
import re
from email.message import EmailMessage
from email.policy import SMTP
from typing import Callable

import requests

from osivex.retry import FatalAPIError, RetryPolicy, call_with_retry

API = "https://gmail.googleapis.com/gmail/v1/users/me"
MAILBOX = "info@osivex.com"
SENDER = f"Art Kislakov <{MAILBOX}>"
TIMEOUT = 30  # seconds per request

DRAFT_ID = r"[A-Za-z0-9_-]{1,200}"
ALLOWED: tuple[tuple[str, re.Pattern], ...] = (
    ("GET", re.compile(r"/profile")),
    ("GET", re.compile(rf"/drafts/{DRAFT_ID}")),
    ("POST", re.compile(r"/drafts")),
    ("PUT", re.compile(rf"/drafts/{DRAFT_ID}")),
)

GMAIL_HINTS = {
    400: "the draft was rejected as invalid",
    401: "Google sign-in expired or was revoked (run `python -m osivex.google_auth "
         "sheets gmail`)",
    403: "no permission: the sign-in lacks gmail.compose, or the Gmail API is not "
         "enabled in the Cloud project",
    404: "draft not found: it was sent or deleted in Gmail",
}
RATE_LIMIT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}
# Reasons that need a different fix than the hint for their status code.
REASON_HINTS = {
    "SERVICE_DISABLED": "the Gmail API is not enabled in the Google Cloud project "
                        "(APIs & Services > Gmail API > Enable, then wait a few minutes)",
    "ACCESS_TOKEN_SCOPE_INSUFFICIENT": "the sign-in lacks gmail.compose (run `python -m "
                                       "osivex.google_auth sheets gmail`)",
}


class NotAllowed(RuntimeError):
    """A Gmail request outside ALLOWED. Never retried, never sent."""


class GmailHTTPError(RuntimeError):
    def __init__(self, status: int, reason: str = ""):
        self.status_code = status
        self.reason = reason
        super().__init__(f"Gmail API HTTP {status}{f' ({reason})' if reason else ''}")


def _status(e: BaseException) -> int | None:
    return getattr(e, "status_code", None)


def gmail_retryable(e: BaseException) -> bool:
    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
        return True
    s = _status(e)
    if s == 403 and getattr(e, "reason", "") in RATE_LIMIT_REASONS:
        return True  # Gmail reports some rate limits as 403
    return s is not None and (s == 429 or s >= 500)


GMAIL = RetryPolicy("Gmail API", (GmailHTTPError, requests.ConnectionError, requests.Timeout),
                    _status, gmail_retryable, GMAIL_HINTS)


def allowed(method: str, path: str) -> bool:
    return any(method == m and pat.fullmatch(path) for m, pat in ALLOWED)


def new_message_id() -> str:
    """Our own Message-ID for a first email, stored in the tracker so a follow-up can
    point at it (In-Reply-To / References)."""
    from email.utils import make_msgid
    return make_msgid(domain="osivex.com")


def build_raw(to: str | None, subject: str, text: str, sender: str = SENDER, *,
              message_id: str | None = None, in_reply_to: str | None = None) -> str:
    """A plain-text message as Gmail's base64url `raw`. No To header when `to` is None.
    `in_reply_to` makes it a reply in the recipient's mail client too."""
    msg = EmailMessage(policy=SMTP)
    msg["From"] = sender
    if to:
        msg["To"] = to
    msg["Subject"] = " ".join((subject or "").split())  # no line breaks in a header
    if message_id:
        msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(text)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")


def draft_link(message_id: str, mailbox: str = MAILBOX) -> str:
    """Opens the draft in Gmail, in the right account even when several are signed in."""
    return f"https://mail.google.com/mail/u/{mailbox}/#drafts?compose={message_id}"


class GmailClient:
    """`session` is anything with `.request(method, url, json=..., timeout=...)`
    returning a response with `status_code` and `json()`: an AuthorizedSession in
    real runs, a fake in tests."""

    def __init__(self, session, sleep: Callable[[float], None] | None = None,
                 log: Callable[[str], None] = print):
        self._session = session
        self._sleep = sleep
        self._log = log

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        if not allowed(method, path):
            raise NotAllowed(f"Gmail request {method} {path} is not allowed: the agent "
                             f"only creates and updates drafts")

        last: dict = {}

        def once() -> dict:
            r = self._session.request(method, API + path, json=body, timeout=TIMEOUT)
            if r.status_code >= 400:
                last["reason"] = _error_reason(r)
                raise GmailHTTPError(r.status_code, last["reason"])
            return r.json() if r.content else {}

        kw = {"policy": GMAIL, "log": self._log}
        if self._sleep is not None:
            kw["sleep"] = self._sleep
        try:
            return call_with_retry(once, **kw)
        except FatalAPIError as e:
            hint = REASON_HINTS.get(last.get("reason", ""))
            if hint:
                raise FatalAPIError(e.status, f"Gmail API error {e.status}: {hint}. "
                                              f"Not retried.") from e
            raise

    def mailbox(self) -> str:
        return str(self._request("GET", "/profile").get("emailAddress") or "")

    def create_draft(self, raw: str, thread_id: str | None = None) -> dict:
        """{'id': draft id, 'message': {'id': message id, 'threadId': ...}}.
        With `thread_id` the draft goes into that Gmail thread (a follow-up)."""
        message = {"raw": raw}
        if thread_id:
            message["threadId"] = thread_id
        return self._request("POST", "/drafts", {"message": message})

    def draft_exists(self, draft_id: str) -> bool:
        """True while the draft is still in Drafts. False (404) once Art sent it or
        deleted it: Gmail tells these apart only by reading mail, which we never do."""
        try:
            self._request("GET", f"/drafts/{draft_id}")
        except FatalAPIError as e:
            if e.status == 404:
                return False
            raise
        return True

    def update_draft(self, draft_id: str, raw: str) -> dict:
        """Replaces the draft's message. The message id changes; the draft id stays."""
        return self._request("PUT", f"/drafts/{draft_id}",
                             {"id": draft_id, "message": {"raw": raw}})


def _error_reason(r) -> str:
    """Google's short machine reason ("rateLimitExceeded", "SERVICE_DISABLED"), never
    the response text."""
    try:
        err = r.json().get("error") or {}
        for d in err.get("details") or []:
            if str(d.get("@type", "")).endswith("ErrorInfo") and d.get("reason"):
                return str(d["reason"])[:60]
        errors = err.get("errors") or []
        return str(errors[0].get("reason") or "")[:60] if errors else ""
    except Exception:  # noqa: BLE001 - not JSON
        return ""


def open_client(credentials, log: Callable[[str], None] = print) -> GmailClient:
    from google.auth.transport.requests import AuthorizedSession
    return GmailClient(AuthorizedSession(credentials), log=log)
