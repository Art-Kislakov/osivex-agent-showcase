"""Gmail step with a fake Gmail client and an in-memory tracker. No network, no Google."""
import base64
import email as email_lib
import json

import pytest

import run
from osivex import gmail_drafts as gd
from osivex import output
from osivex import tracker as tr
from osivex.retry import FatalAPIError
from osivex.runlog import RunLog

ORG, URL = "City of X", "https://x.gov"
SIG_NO_ADDR = "Art Kislakov\nOSIVEX\nBoca Raton, FL"
SIG_ADDR = "Art Kislakov\nOSIVEX\nP.O. Box 12, Boca Raton, FL 33431"
SRC = "https://x.gov/contact"


class FakeGmail:
    """Records drafts; never has a way to send."""

    def __init__(self, box="info@osivex.com", fail=None):
        self.box = box
        self.fail = fail or {}     # {"create": exc, "update": exc, "profile": exc}
        self.drafts = {}
        self.threads = {}
        self.sent = set()  # drafts Art sent (or deleted): gone from Drafts
        self.calls = []

    def mailbox(self):
        self.calls.append("profile")
        if "profile" in self.fail:
            raise self.fail["profile"]
        return self.box

    def create_draft(self, raw, thread_id=None):
        self.calls.append("create")
        if "create" in self.fail:
            raise self.fail["create"]
        i = f"r{len(self.drafts) + 1}"
        self.drafts[i] = raw
        self.threads[i] = thread_id
        return {"id": i, "message": {"id": f"m-{i}", "threadId": thread_id or f"t-{i}"}}

    def draft_exists(self, draft_id):
        self.calls.append(("exists", draft_id))
        if "exists" in self.fail:
            raise self.fail["exists"]
        return draft_id in self.drafts and draft_id not in self.sent

    def update_draft(self, draft_id, raw):
        self.calls.append(("update", draft_id))
        if "update" in self.fail:
            raise self.fail["update"]
        self.drafts[draft_id] = raw
        return {"id": draft_id, "message": {"id": f"m-{draft_id}-2"}}


def parse(raw):
    m = email_lib.message_from_bytes(base64.urlsafe_b64decode(raw))
    return m, m.get_payload(decode=True).decode("utf-8")


def step(fake=None, **kw):
    fake = fake or FakeGmail()
    return gd.GmailDrafts(lambda: fake, log=lambda *_: None, **kw), fake


def mem(rows=()):
    return tr.Tracker(tr.MemoryStore(rows), log=lambda *_: None)


def email_dir(root, org=ORG, track="Direct", signature=SIG_NO_ADDR, to=None, source=None,
              video="https://v/1"):
    d = output.target_dir(org, root)
    output.write_json(d, output.EMAIL_FILE, {
        "org": org, "url": URL, "track": track, "subject": "Quick note about x.gov",
        "body": "Hello,\n\nBody text.", "signature": signature, "email": to,
        "email_source": source, "video": video})
    return d


def summary(d):
    return {"reason": "draft ready for ANDI verification", "email_dir": str(d)}


def flushed(t):
    t.flush()
    return {r["org"]: r for r in t.store.rows}


# ---- decide (pure) -----------------------------------------------------------------

@pytest.mark.parametrize("track,new,sheet,existing,regen,avail,action", [
    ("Direct", "Drafted", None, "", False, True, "create"),
    ("Partner", "Drafted", "Drafted", "", False, True, "create"),
    ("Hire-1099", "Drafted", "To research", "", False, False, "create"),
    ("Hire-W2", "Drafted", None, "", False, True, "skip"),
    ("Hire-C2C", "Drafted", None, "", False, True, "skip"),
    ("Direct", "Needs video", None, "", False, True, "skip"),
    ("Direct", "needs_human", None, "", False, True, "skip"),
    ("Direct", "Drafted", "Sent", "r1", True, True, "skip"),
    ("Direct", "Drafted", "replied", "", False, True, "skip"),
    ("Direct", "Drafted", "Closed", "", False, True, "skip"),
    ("Direct", "Drafted", "Ready to send", "r1", True, True, "skip"),
    ("Direct", "Drafted", "Drafted", "r1", False, True, "keep"),
    ("Direct", "Drafted", "Drafted", "r1", True, True, "update"),
    ("Direct", "Drafted", None, "r1", True, False, "keep"),  # --regen without tracker
])
def test_decide(track, new, sheet, existing, regen, avail, action):
    assert gd.decide(track, new, sheet, existing, regen, avail)[0] == action


# ---- the message -----------------------------------------------------------------

def test_compose_without_postal_address_starts_with_not_ready():
    subject, text, ready = gd.compose({"subject": "S", "body": "Hello,\n\nBody.",
                                       "signature": SIG_NO_ADDR})
    assert not ready and text.startswith(gd.NOT_READY + "\n\nHello,")
    assert text.rstrip().endswith("Boca Raton, FL")


def test_compose_with_postal_address_is_writer_text_exactly():
    _, text, ready = gd.compose({"subject": "S", "body": "Hello,\n\nBody.",
                                 "signature": SIG_ADDR})
    assert ready and text == f"Hello,\n\nBody.\n\n{SIG_ADDR}\n"


def test_recipient_only_published_with_source():
    assert gd.recipient({"email": "a@x.gov", "email_source": SRC}, None) == "a@x.gov"
    assert gd.recipient({"email": "a@x.gov"}, None) is None
    assert gd.recipient({}, {"email": "b@x.gov", "email_source": SRC}) == "b@x.gov"
    assert gd.recipient({}, {"email": "b@x.gov", "email_source": ""}) is None
    assert gd.recipient({}, None) is None


# ---- one target --------------------------------------------------------------------

def test_creates_draft_and_records_it(isolated_out):
    d = email_dir(isolated_out, to="clerk@x.gov", source=SRC, signature=SIG_ADDR)
    g, fake = step()
    t = mem()
    assert g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d)) == "created"
    m, text = parse(fake.drafts["r1"])
    assert (m["From"], m["To"], m["Subject"]) == \
        ("Art Kislakov <info@osivex.com>", "clerk@x.gov", "Quick note about x.gov")
    assert gd.NOT_READY not in text and text.startswith("Hello,")
    row = flushed(t)[ORG]
    assert row["gmail_draft_id"] == "r1" and row["status"] == "Drafted"
    assert row["gmail_draft_link"].endswith("#drafts?compose=m-r1")
    assert row["reason"] == "draft ready for ANDI verification; Gmail draft created"
    assert [e["event"] for e in t.store.events] == ["drafted_gmail"]
    local = json.loads((d / output.GMAIL_FILE).read_text())
    assert local["draft_id"] == "r1" and local["ready_to_send"] is True


def test_missing_postal_address_and_recipient_are_flagged(isolated_out):
    d = email_dir(isolated_out)
    g, fake = step()
    t = mem()
    g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d))
    m, text = parse(fake.drafts["r1"])
    assert m["To"] is None
    assert text.splitlines()[0] == "[NOT READY TO SEND: add postal address]"
    reason = flushed(t)[ORG]["reason"]
    assert "NOT READY TO SEND: add postal address" in reason and "no To" in reason


def test_recipient_from_tracker_row(isolated_out):
    d = email_dir(isolated_out)
    g, fake = step()
    t = mem([{"org": ORG, "url": URL, "status": "Drafted", "email": "art@x.gov",
              "email_source": SRC}])
    g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d))
    assert parse(fake.drafts["r1"])[0]["To"] == "art@x.gov"


def test_existing_draft_is_kept_without_regen(isolated_out):
    d = email_dir(isolated_out)
    g, fake = step()
    t = mem([{"org": ORG, "url": URL, "status": "Drafted", "gmail_draft_id": "r9"}])
    assert g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d)) == "kept"
    assert fake.calls == []  # not even connected


def test_local_draft_id_prevents_a_duplicate_without_tracker(isolated_out):
    d = email_dir(isolated_out)
    output.write_json(d, output.GMAIL_FILE, {"draft_id": "r5"})
    g, fake = step()
    t = tr.Tracker(tr.NullStore("off"), log=lambda *_: None)
    assert g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d)) == "kept"
    assert fake.calls == []


def test_regen_updates_the_same_draft(isolated_out):
    d = email_dir(isolated_out)
    g, fake = step(regen=True)
    t = mem([{"org": ORG, "url": URL, "status": "Drafted", "gmail_draft_id": "r9"}])
    assert g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d)) == "updated"
    assert fake.calls == ["profile", ("update", "r9")]
    row = flushed(t)[ORG]
    assert row["gmail_draft_id"] == "r9" and row["gmail_draft_link"].endswith("m-r9-2")


@pytest.mark.parametrize("status", ["Sent", "Replied", "Closed", "Ready to send", "my own"])
def test_human_status_is_never_touched_even_with_regen(isolated_out, status):
    d = email_dir(isolated_out)
    g, fake = step(regen=True)
    t = mem([{"org": ORG, "url": URL, "status": status, "gmail_draft_id": "r9"}])
    assert g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d)) == "skip"
    assert fake.calls == []
    assert flushed(t)[ORG]["status"] == status


@pytest.mark.parametrize("track,status", [("Hire-W2", "Drafted"), ("Direct", "Needs video"),
                                          ("Partner", "needs_human")])
def test_not_for_gmail(isolated_out, track, status):
    d = email_dir(isolated_out, track=track)
    g, fake = step()
    assert g.after_target(mem(), ORG, URL, track, status, summary(d)) == "skip"
    assert fake.calls == []


def test_regen_of_a_draft_gone_from_gmail_is_not_recreated(isolated_out):
    d = email_dir(isolated_out)
    g, fake = step(FakeGmail(fail={"update": FatalAPIError(404, "gone")}), regen=True)
    t = mem([{"org": ORG, "url": URL, "status": "Drafted", "gmail_draft_id": "r9"}])
    assert g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d)) == "failed"
    assert "create" not in fake.calls
    assert "no longer in Gmail" in flushed(t)[ORG]["reason"]


def test_gmail_failure_keeps_drafted_and_says_why(isolated_out):
    d = email_dir(isolated_out)
    g, _ = step(FakeGmail(fail={"create": RuntimeError("timeout")}))
    t = mem([{"org": ORG, "url": URL, "status": "Drafted"}])
    assert g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d)) == "failed"
    row = flushed(t)[ORG]
    assert row["status"] == "Drafted" and "Gmail draft failed: timeout" in row["reason"]
    assert row["gmail_draft_id"] == "" and t.store.events == []
    assert not (d / output.GMAIL_FILE).exists()


def test_auth_error_switches_gmail_off_for_the_run(isolated_out):
    d1 = email_dir(isolated_out, org="A")
    d2 = email_dir(isolated_out, org="B")
    g, fake = step(FakeGmail(fail={"create": FatalAPIError(401, "Gmail API error 401")}))
    t = mem()
    assert g.after_target(t, "A", URL, "Direct", "Drafted", summary(d1)) == "failed"
    assert g.after_target(t, "B", URL, "Direct", "Drafted", summary(d2)) == "skip"
    assert fake.calls.count("create") == 1 and g.disabled


def test_wrong_mailbox_makes_no_draft(isolated_out):
    d = email_dir(isolated_out)
    lines = []
    fake = FakeGmail(box="someone@gmail.com")
    g = gd.GmailDrafts(lambda: fake, log=lines.append)
    assert g.after_target(mem(), ORG, URL, "Direct", "Drafted", summary(d)) == "skip"
    assert fake.drafts == {} and "another mailbox" in g.disabled
    assert not any("someone@gmail.com" in x for x in lines)


def test_limit_of_new_drafts_per_run(isolated_out):
    g, fake = step(limit=2)
    t = mem()
    got = [g.after_target(t, o, URL, "Direct", "Drafted", summary(email_dir(isolated_out, o)))
           for o in ("A", "B", "C")]
    assert got == ["created", "created", "deferred"] and len(fake.drafts) == 2
    assert "deferred" in flushed(t)["C"]["reason"]
    assert g.describe() == "Gmail drafts: 2 created, 1 deferred"


def test_limit_from_env():
    assert gd.limit_from_env({}) == 5
    assert gd.limit_from_env({"OSIVEX_GMAIL_DAILY_LIMIT": "8"}) == 8
    assert gd.limit_from_env({"OSIVEX_GMAIL_DAILY_LIMIT": "x"}, log=lambda *_: None) == 5


def test_open_gmail_off_or_not_configured(tmp_path):
    lines = []
    g = gd.open_gmail(env={}, log=lines.append, enabled=False)
    assert g.disabled == "--no-gmail" and lines == ["Gmail skipped: --no-gmail"]
    env = {"OSIVEX_OAUTH_CLIENT": str(tmp_path / "no.json"),
           "OSIVEX_OAUTH_TOKEN": str(tmp_path / "no-token.json")}
    lines.clear()
    g = gd.open_gmail(env=env, log=lines.append)
    assert "not configured" in g.disabled and len(lines) == 1
    assert g.after_target(mem(), ORG, URL, "Direct", "Drafted", {}) == "skip"


def test_sign_in_failure_is_one_line_and_no_crash(isolated_out):
    d = email_dir(isolated_out)

    def factory():
        raise RuntimeError("no terminal to open the browser from")
    lines = []
    g = gd.GmailDrafts(factory, log=lines.append)
    assert g.after_target(mem(), ORG, URL, "Direct", "Drafted", summary(d)) == "skip"
    assert lines == ["Gmail skipped: not connected (no terminal to open the browser from)"]


# ---- run.py wiring -------------------------------------------------------------------

HEADER = "org,url,track,segment,population,employees,contact,video\n"


def fake_process(root):
    def proc(t, max_pages, check_only, runlog):
        rec = runlog.step(t.name, t.url, "target", "ok", "draft ready for ANDI verification")
        d = email_dir(root, t.name, t.track, video=t.video)
        return {"org": t.name, "url": t.url or "", "status": "ok",
                "reason": "draft ready for ANDI verification", "pages": "-", "draft": True,
                "timestamp": rec["timestamp"], "email_dir": str(d)}
    return proc


def test_batch_makes_gmail_drafts_for_drafted_rows_only(isolated_out, tmp_path):
    p = tmp_path / "targets.csv"
    p.write_text(HEADER + "A,https://a.gov,Direct,City,,,,https://v/1\n"
                          "B,https://b.gov,Direct,City,,,,\n"
                          "C,,Hire-1099,508 contractor,,,,\n"
                          "D,,Hire-W2,508 contractor,,,,\n")
    g, fake = step()
    t = mem()
    run.run_batch(p, 3, False, process_fn=fake_process(isolated_out),
                  runlog=RunLog(isolated_out), tracker=t, gmail=g)
    rows = {r["org"]: r for r in t.store.rows}
    assert {o: rows[o]["status"] for o in "ABCD"} == \
        {"A": "Drafted", "B": "Needs video", "C": "Drafted", "D": "Drafted"}
    assert {o: rows[o]["gmail_draft_id"] for o in "ABCD"} == \
        {"A": "r1", "B": "", "C": "r2", "D": ""}
    assert [e["org"] for e in t.store.events if e["event"] == "drafted_gmail"] == ["A", "C"]
    assert t.store.writes == 1


def test_pending_creates_owed_drafts_and_keeps_existing(isolated_out):
    rl = RunLog(isolated_out)
    for org in ("A", "B"):
        rl.step(org, URL, "target", "ok", "draft ready for ANDI verification")
        email_dir(isolated_out, org)
    rl.step("C", URL, "target", "skipped", "below threshold")
    t = mem([{"org": "A", "url": URL, "status": "Drafted", "gmail_draft_id": "r7"},
             {"org": "B", "url": URL, "status": "Drafted"}])
    g, fake = step()
    assert gd.pending(t, g, root=isolated_out, log=lambda *_: None) == 2
    assert fake.calls == ["profile", "create"]
    assert {r["org"]: r["gmail_draft_id"] for r in t.store.rows} == {"A": "r7", "B": "r1"}


def test_pending_needs_the_tracker(isolated_out):
    g, fake = step()
    t = tr.Tracker(tr.NullStore("off"), log=lambda *_: None)
    assert gd.pending(t, g, root=isolated_out, log=lambda *_: None) == 0
    assert fake.calls == []


def test_kept_draft_keeps_its_not_ready_and_no_to_notes_in_the_reason(isolated_out):
    d = email_dir(isolated_out)
    g, fake = step()
    t = mem()
    g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d))   # created, not ready
    t.flush()
    t2 = tr.Tracker(t.store, log=lambda *_: None)  # a later run reads the sheet again
    t2.store._snapshot = None
    t2.record_outcome(ORG, URL, {"status": "ok", "reason": "draft ready for ANDI verification"},
                      track="Direct", has_video=True)
    assert step()[0].after_target(t2, ORG, URL, "Direct", "Drafted", summary(d)) == "kept"
    reason = flushed(t2)[ORG]["reason"]
    assert reason.startswith("draft ready for ANDI verification; Gmail draft kept")
    assert "NOT READY TO SEND: add postal address" in reason and "no To" in reason
    assert flushed(t2)[ORG]["gmail_draft_id"] == "r1"


# ---- Stage 5: thread ids, daily limit across runs, Do not contact -------------------

def test_first_draft_stores_thread_message_id_and_subject(isolated_out):
    d = email_dir(isolated_out, to="clerk@x.gov", source=SRC, signature=SIG_ADDR)
    g, fake = step()
    t = mem()
    g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d))
    m, _ = parse(fake.drafts["r1"])
    r = flushed(t)[ORG]
    assert r["gmail_thread_id"] == "t-r1" and r["subject"] == "Quick note about x.gov"
    assert r["gmail_message_id"] == m["Message-ID"] and m["Message-ID"].endswith("@osivex.com>")
    saved = output.read_json(d, output.GMAIL_FILE)
    assert saved["thread_id"] == "t-r1" and saved["message_id_header"] == m["Message-ID"]


def test_do_not_contact_address_is_never_drafted(isolated_out):
    d = email_dir(isolated_out, to="Clerk@x.gov", source=SRC)
    g, fake = step()
    g.blocked = {"clerk@x.gov"}
    t = mem()
    assert g.after_target(t, ORG, URL, "Direct", "Drafted", summary(d)) == "blocked"
    assert fake.drafts == {} and "Do not contact" in flushed(t)[ORG]["reason"]


def test_use_tracker_reads_blocked_addresses_and_todays_count():
    events = [
        {"timestamp": "2026-12-10T15:00:00+00:00", "event": "drafted_gmail",
         "details": "created r1"},
        {"timestamp": "2026-12-10T16:00:00+00:00", "event": "drafted_gmail",
         "details": "replaced r1"},  # --regen: not a new draft
        {"timestamp": "2026-12-10T17:00:00+00:00", "event": "follow_up",
         "details": "follow-up 1 drafted r9"},
        {"timestamp": "2026-12-10T03:00:00+00:00", "event": "drafted_gmail",
         "details": "created r0"},  # 10 pm on Dec 9 in New York
    ]
    rows = [{"org": "B", "url": "https://b.org", "status": "Do not contact",
             "email": "stop@b.org"}]
    t = tr.Tracker(tr.MemoryStore(rows, events), log=lambda *_: None)
    g, _ = step(limit=5)
    from datetime import date
    g.use_tracker(t, today=date(2026, 12, 10))
    assert (g.used_today, g.remaining(), g.blocked) == (2, 3, {"stop@b.org"})


def test_daily_limit_counts_earlier_runs(isolated_out):
    g, fake = step(limit=2)
    g.used_today = 1
    t = mem()
    res = [g.after_target(t, o, f"https://{o}.gov", "Direct", "Drafted",
                          summary(email_dir(isolated_out, org=o))) for o in ("a", "b")]
    assert res == ["created", "deferred"] and len(fake.drafts) == 1
    assert "per day" in flushed(t)["b"]["reason"]


def test_et_date_uses_new_york_time():
    from datetime import date
    assert gd.et_date("2026-12-11T04:59:00+00:00") == date(2026, 12, 10)
    assert gd.et_date("2026-07-11T04:00:00Z") == date(2026, 7, 11)


@pytest.mark.parametrize("row_status,url", [
    ("Test", URL), ("Drafted", "https://www.w3.org/WAI/demos/bad/before/home.html")])
def test_test_and_demo_rows_never_get_a_gmail_draft(isolated_out, row_status, url):
    d = email_dir(isolated_out, to="wai-site-comments@w3.org", source=SRC, signature=SIG_ADDR)
    g, fake = step()
    t = mem([{"org": ORG, "url": url, "status": row_status}])
    assert g.after_target(t, ORG, url, "Direct", "Drafted", summary(d)) == "test"
    assert fake.calls == [] and fake.drafts == {}
    assert flushed(t)[ORG]["status"] == row_status
