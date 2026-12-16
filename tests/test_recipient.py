"""Recipient address (rule 5) and the email.json file the Gmail step reads."""
import json

import pytest

from osivex.pipeline import NO_EMAIL_CHECK, Target, check_email, process, target_from_row
from osivex.writer import Draft

SRC = "https://www.example-city.gov/contact"


@pytest.mark.parametrize("email,source,ok", [
    ("clerk@example-city.gov", SRC, True),
    ("first.last+web@sub.example.org", SRC, True),
    ("clerk@example-city.gov", None, False),           # no source: never used
    ("clerk@example-city.gov", "contact page", False),  # source must be a URL
    ("not an email", SRC, False),
    ("a@b.gov\nBcc: x@y.com", SRC, False),               # header injection
    ("Clerk <clerk@example-city.gov>", SRC, False),
])
def test_check_email(email, source, ok):
    assert (check_email(email, source) is None) is ok


def test_target_recipient_needs_address_and_source():
    assert Target(org="A", url="https://a.gov", email=" clerk@a.gov ",
                  email_source=SRC).recipient == "clerk@a.gov"
    t = Target(org="A", url="https://a.gov", email="clerk@a.gov")
    assert t.recipient is None and t.email is None
    assert any("email_source" in w for w in t.warnings)
    assert Target(org="A", url="https://a.gov").recipient is None


def test_target_from_row_reads_email_columns():
    t = target_from_row({"org": "A", "url": "https://a.gov", "track": "Direct",
                         "segment": "City", "email": "clerk@a.gov", "email_source": SRC})
    assert (t.recipient, t.email_source) == ("clerk@a.gov", SRC)


def draft():
    return Draft("Subject", "Hello,\n\nBody.", ["check"], "Sig")


def hire(tmp_path, **kw):
    t = Target(org="Acme 508", track="Hire-1099", segment="508 contractor", **kw)
    s = process(t, out_root=tmp_path, check_fn=None, write_fn=lambda t, r: draft(),
                log=lambda *_: None)
    return s, tmp_path / "acme-508"


def test_email_json_has_the_writer_output_and_the_recipient(tmp_path):
    s, d = hire(tmp_path, email="hr@acme.example", email_source=SRC)
    data = json.loads((d / "email.json").read_text())
    assert (data["subject"], data["body"], data["signature"]) == \
        ("Subject", "Hello,\n\nBody.", "Sig")
    assert (data["email"], data["email_source"], data["track"]) == \
        ("hr@acme.example", SRC, "Hire-1099")
    assert s["email_dir"] == str(d)
    assert NO_EMAIL_CHECK not in (d / "draft.txt").read_text()


def test_no_recipient_adds_a_verify_item(tmp_path):
    s, d = hire(tmp_path)
    assert json.loads((d / "email.json").read_text())["email"] is None
    assert NO_EMAIL_CHECK in (d / "draft.txt").read_text()


def test_hire_w2_gets_no_gmail_verify_item(tmp_path):
    t = Target(org="Fed Co", track="Hire-W2", segment="508 contractor")
    process(t, out_root=tmp_path, check_fn=None, write_fn=lambda t, r: draft(),
            log=lambda *_: None)
    assert NO_EMAIL_CHECK not in (tmp_path / "fed-co" / "draft.txt").read_text()
