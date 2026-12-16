"""Gmail client with a fake HTTP session: no network, no Google."""
import base64
import email
import json

import pytest

from osivex import gmail
from osivex.retry import FatalAPIError


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data if data is not None else {}
        self.content = json.dumps(self._data).encode()

    def json(self):
        return self._data


class Session:
    """Answers from a queue; records every request."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def request(self, method, url, json=None, timeout=None):
        self.calls.append((method, url, json))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def client(*answers):
    s = Session(*answers)
    return gmail.GmailClient(s, sleep=lambda _: None, log=lambda *_: None), s


def parse(raw):
    return email.message_from_bytes(base64.urlsafe_b64decode(raw))


def test_build_raw_plain_text_with_from_to_subject():
    m = parse(gmail.build_raw("clerk@a.gov", "Hello\nthere", "Hi,\n\nText — ok"))
    assert m["From"] == "Art Kislakov <info@osivex.com>"
    assert m["To"] == "clerk@a.gov"
    assert m["Subject"] == "Hello there"
    assert m.get_content_type() == "text/plain"
    assert "Text — ok" in m.get_payload(decode=True).decode("utf-8")


def test_build_raw_without_recipient_has_no_to_header():
    assert parse(gmail.build_raw(None, "S", "T"))["To"] is None


def test_create_update_profile_requests():
    c, s = client(Resp(data={"emailAddress": "info@osivex.com"}),
                  Resp(data={"id": "r1", "message": {"id": "m1"}}),
                  Resp(data={"id": "r1", "message": {"id": "m2"}}))
    assert c.mailbox() == "info@osivex.com"
    assert c.create_draft("RAW")["id"] == "r1"
    assert c.update_draft("r1", "RAW2")["message"]["id"] == "m2"
    assert [(m, u.removeprefix(gmail.API)) for m, u, _ in s.calls] == \
        [("GET", "/profile"), ("POST", "/drafts"), ("PUT", "/drafts/r1")]
    assert s.calls[1][2] == {"message": {"raw": "RAW"}}
    assert s.calls[2][2] == {"id": "r1", "message": {"raw": "RAW2"}}


def test_temporary_errors_are_retried():
    import requests
    c, s = client(Resp(503), requests.ConnectionError("down"),
                  Resp(403, {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}),
                  Resp(data={"id": "r1", "message": {"id": "m1"}}))
    assert c.create_draft("RAW")["id"] == "r1" and len(s.calls) == 4


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_permanent_errors_are_not_retried(status):
    c, s = client(Resp(status, {"error": {"message": "secret text"}}))
    with pytest.raises(FatalAPIError) as e:
        c.update_draft("r1", "RAW")
    assert e.value.status == status and len(s.calls) == 1
    assert "secret text" not in str(e.value)


def test_draft_id_with_odd_characters_is_refused():
    c, s = client()
    with pytest.raises(gmail.NotAllowed):
        c.update_draft("r1/send", "RAW")
    assert s.calls == []


def test_draft_link_opens_the_info_mailbox():
    assert gmail.draft_link("m1") == \
        "https://mail.google.com/mail/u/info@osivex.com/#drafts?compose=m1"


def test_disabled_api_gets_a_precise_hint():
    body = {"error": {"status": "PERMISSION_DENIED", "message": "project 123 secret-ish",
                      "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo",
                                   "reason": "SERVICE_DISABLED"}]}}
    c, _ = client(Resp(403, body))
    with pytest.raises(FatalAPIError) as e:
        c.mailbox()
    assert "Gmail API is not enabled" in str(e.value) and "123" not in str(e.value)


# ---- Stage 5: threads and the read-only draft check ---------------------------------

def test_build_raw_reply_headers():
    mid = gmail.new_message_id()
    assert mid.startswith("<") and mid.endswith("@osivex.com>")
    m = parse(gmail.build_raw("a@x.gov", "Re: Hi", "T", message_id="<new@osivex.com>",
                              in_reply_to=mid))
    assert (m["Message-ID"], m["In-Reply-To"], m["References"]) == \
        ("<new@osivex.com>", mid, mid)


def test_create_draft_in_a_thread():
    c, s = client(Resp(data={"id": "r2", "message": {"id": "m2", "threadId": "t1"}}))
    c.create_draft("RAW", thread_id="t1")
    assert s.calls[0][2] == {"message": {"raw": "RAW", "threadId": "t1"}}


def test_draft_exists_reads_one_draft_only():
    c, s = client(Resp(data={"id": "r1"}), Resp(404))
    assert c.draft_exists("r1") is True
    assert c.draft_exists("r1") is False  # sent or deleted
    assert [(m, u.removeprefix(gmail.API)) for m, u, _ in s.calls] == \
        [("GET", "/drafts/r1"), ("GET", "/drafts/r1")]


def test_draft_exists_raises_on_other_errors():
    c, _ = client(Resp(401))
    with pytest.raises(FatalAPIError):
        c.draft_exists("r1")
