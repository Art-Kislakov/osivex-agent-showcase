"""Rule 1: the agent never sends email. These tests fail if any way to send appears
anywhere in the code, including a comment or a string: send calls, send endpoints,
SMTP, or a Gmail scope wider than gmail.compose."""
import re
from pathlib import Path

import pytest

from osivex import gmail, google_auth

ROOT = Path(__file__).resolve().parent.parent
CODE = sorted([*(ROOT / "osivex").rglob("*.py"), *(ROOT / "scripts").rglob("*.py"),
               ROOT / "run.py"])

FORBIDDEN = {
    "a .send( call": r"\.send\s*\(",
    "a send method of the Gmail API": r"\b(?:messages|drafts)\s*\(\s*\)\s*\.\s*send\b"
                                      r"|\b(?:messages|drafts)\.send\b",
    "a send endpoint": r"/send\b|:send\b",
    "SMTP": r"\bsmtplib\b|\bSMTP_SSL\b|\bsendmail\b",
    "the gmail.send scope": r"auth/gmail\.send",
    "a wider Gmail scope": r"auth/gmail\.modify|mail\.google\.com/\s*['\"]",
}


def test_code_list_is_not_empty():
    assert ROOT / "osivex" / "gmail.py" in CODE and len(CODE) > 10


@pytest.mark.parametrize("path", CODE, ids=lambda p: p.name)
def test_no_way_to_send_in(path):
    text = path.read_text(encoding="utf-8")
    found = [what for what, pat in FORBIDDEN.items() if re.search(pat, text)]
    assert not found, f"{path.name} contains {', '.join(found)}"


@pytest.mark.parametrize("snippet", [
    "service.users().messages().send(userId='me', body=b)",
    "service.users().drafts().send(userId='me', body=b)",
    "client._request('POST', '/drafts/send', {})",
    "client._request('POST', '/messages/send', {})",
    "import smtplib",
    "SCOPES = ['https://www.googleapis.com/auth/gmail.send']",
    "SCOPES = ['https://mail.google.com/']",
])
def test_the_guard_catches(snippet):
    assert any(re.search(pat, snippet) for pat in FORBIDDEN.values())


def test_gmail_scope_is_compose_only():
    assert google_auth.SCOPES["gmail"] == ["https://www.googleapis.com/auth/gmail.compose"]


@pytest.mark.parametrize("method,path", [
    ("POST", "/drafts/send"), ("POST", "/messages/send"), ("POST", "/messages"),
    ("POST", "/messages/import"), ("DELETE", "/drafts/r1"), ("GET", "/messages"),
    ("PUT", "/drafts/r1/send"), ("POST", "/drafts/r1"),
])
def test_client_refuses_everything_but_drafts(method, path):
    class NoNetwork:
        def request(self, *a, **kw):
            raise AssertionError("a refused request must never reach the network")
    with pytest.raises(gmail.NotAllowed):
        gmail.GmailClient(NoNetwork(), log=lambda *_: None)._request(method, path)


def test_only_four_requests_are_allowed():
    assert [m for m, _ in gmail.ALLOWED] == ["GET", "GET", "POST", "PUT"]
    assert gmail.allowed("POST", "/drafts") and gmail.allowed("PUT", "/drafts/r-12_a")
    assert gmail.allowed("GET", "/profile") and gmail.allowed("GET", "/drafts/r-12_a")


@pytest.mark.parametrize("method,path", [
    ("GET", "/drafts"), ("GET", "/drafts/r1/x"), ("GET", "/messages/m1"),
    ("GET", "/threads/t1"), ("GET", "/drafts/r1?format=raw"),
])
def test_reading_is_limited_to_one_draft(method, path):
    assert not gmail.allowed(method, path)
