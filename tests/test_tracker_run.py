"""Tracker wired into run.py, --sync-tracker and missing configuration.
In-memory store only: no network, no Google, no API."""
import json

import pytest

import run
from osivex import tracker as tr
from osivex.retry import FatalAPIError
from osivex.runlog import RunLog
from osivex.tracker_sync import sync

HEADER = "org,url,track,segment,population,employees,contact,video\n"


def targets(tmp_path, body):
    p = tmp_path / "targets.csv"
    p.write_text(HEADER + body)
    return p


def mem(rows=()):
    return tr.Tracker(tr.MemoryStore(rows), log=lambda *_: None)


def fake_process(results):
    """process() stand-in: logs a target line like the real one and returns a summary."""
    def proc(t, max_pages, check_only, runlog):
        status = results[t.org]
        if status == "fatal":
            runlog.step(t.name, t.url, "target", "needs_draft", "401")
            raise FatalAPIError(401, "Claude API error 401")
        rec = runlog.step(t.name, t.url, "target", status, "why")
        return {"org": t.name, "url": t.url or "", "status": status, "reason": "why",
                "pages": "3 checked", "draft": status == "ok", "verdict": "worth contacting",
                "pages_checked": 3, "blocked_pages": 0,
                "draft_path": "out/x/draft.txt" if status == "ok" else "",
                "timestamp": rec["timestamp"]}
    return proc


def by_org(store):
    return {r["org"]: r for r in store.rows}


def test_batch_creates_rows_records_outcomes_and_writes_once(tmp_path):
    p = targets(tmp_path, "A,https://a.gov,Direct,City,,,,\n"
                          "B,https://b.gov,Partner,Web agency,,,,https://v.example/1\n"
                          "C,https://c.gov,Direct,City,,,,\n"
                          "Bad,,Direct,City,,,,\n")
    t = mem()
    run.run_batch(p, 3, False, process_fn=fake_process({"A": "ok", "B": "ok", "C": "skipped"}),
                  runlog=RunLog(tmp_path / "out"), tracker=t)
    rows = by_org(t.store)
    assert (rows["A"]["status"], rows["B"]["status"], rows["C"]["status"]) == \
        ("Needs video", "Drafted", "skipped")
    assert rows["Bad"]["status"] == "failed"
    assert [e["event"] for e in t.store.events] == ["drafted", "drafted", "skipped", "failed"]
    assert t.store.writes == 1


def test_fatal_stop_still_writes_every_row(tmp_path):
    p = targets(tmp_path, "A,https://a.gov,Direct,City,,,,\nB,https://b.gov,Direct,City,,,,\n")
    t = mem()
    run.run_batch(p, 3, False, process_fn=fake_process({"A": "fatal", "B": "ok"}),
                  runlog=RunLog(tmp_path / "out"), tracker=t)
    rows = by_org(t.store)
    assert rows["A"]["status"] == "needs_draft" and rows["B"]["status"] == "To research"


def test_rerun_keeps_what_art_changed(tmp_path):
    p = targets(tmp_path, "A,https://a.gov,Direct,City,,,Maria,\n")
    t = mem([{"org": "A", "url": "https://a.gov/", "status": "Sent", "contact": "Ann",
              "notes": "replied by phone"}])
    run.run_batch(p, 3, False, process_fn=fake_process({"A": "ok"}),
                  runlog=RunLog(tmp_path / "out"), tracker=t)
    r = t.store.rows[0]
    assert (r["status"], r["contact"], r["notes"]) == ("Sent", "Ann", "replied by phone")
    assert r["track"] == "Direct" and len(t.store.rows) == 1


def test_open_tracker_without_sheet_id_skips_with_a_message():
    logs = []
    t = tr.open_tracker(env={}, log=logs.append)
    assert isinstance(t.store, tr.NullStore)
    t.flush()
    assert logs == ["Tracker skipped: OSIVEX_SHEET_ID not set"]


@pytest.mark.parametrize("bad", ["https:1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdef",
                                 "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQ/edit",
                                 '"1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"'])
def test_open_tracker_rejects_a_malformed_sheet_id_without_printing_it(bad):
    logs = []
    t = tr.open_tracker(env={"OSIVEX_SHEET_ID": bad}, log=logs.append)
    t.flush()
    assert "does not look like a spreadsheet id" in t.store.reason
    assert bad not in " ".join(logs)


def test_open_tracker_without_client_file(tmp_path):
    env = {"OSIVEX_SHEET_ID": "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789", "OSIVEX_OAUTH_CLIENT": str(tmp_path / "c.json"),
           "OSIVEX_OAUTH_TOKEN": str(tmp_path / "t.json")}
    t = tr.open_tracker(env=env, log=lambda *_: None)
    assert "c.json not found" in t.store.reason


def test_no_tracker_flag():
    assert tr.open_tracker(env={"OSIVEX_SHEET_ID": "x" * 44}, enabled=False).store.reason == \
        "--no-tracker"


# ---- --sync-tracker -------------------------------------------------------------------

def local_run(root):
    from datetime import datetime, timedelta, timezone
    clock = iter(datetime(2026, 12, 8, 9, tzinfo=timezone.utc) + timedelta(minutes=m)
                 for m in range(100))
    rl = RunLog(root, run_id="r1", now=lambda: next(clock))
    rl.step("City of A", "https://a.gov", "target", "failed", "timeout")
    rl.step("City of A", "https://a.gov", "target", "ok", "draft ready")
    rl.step("Acme 508", "", "target", "ok", "draft ready")
    d = root / "city-of-a"
    d.mkdir()
    (d / "findings.json").write_text(json.dumps({
        "org": "City of A", "url": "https://a.gov", "track": "Direct", "segment": "City",
        "check": {"pages": [{"status": "ok"}, {"status": "blocked"}],
                  "verdict": {"worth_contacting": True}}}))
    (d / "draft.txt").write_text("VERIFY:\n[ ] Record 20-40s VoiceOver video, upload\n")


def test_sync_rebuilds_rows_and_events(tmp_path):
    root = tmp_path / "out"
    root.mkdir()
    local_run(root)
    t = mem()
    assert sync(t, root, log=lambda *_: None) == 2
    rows = by_org(t.store)
    a = rows["City of A"]
    assert (a["status"], a["track"], a["segment"], a["pages_checked"], a["blocked_pages"],
            a["verdict"], a["draft_path"]) == \
        ("Needs video", "Direct", "City", "1", "1", "worth contacting", "out/city-of-a/draft.txt")
    assert rows["Acme 508"]["status"] == "Drafted"
    assert [e["event"] for e in t.store.events] == ["failed", "drafted", "drafted"]


def test_sync_twice_changes_nothing(tmp_path):
    root = tmp_path / "out"
    root.mkdir()
    local_run(root)
    t = mem()
    sync(t, root, log=lambda *_: None)
    before = [dict(r) for r in t.store.rows], len(t.store.events)
    res_logs = []
    t.log = res_logs.append
    sync(t, root, log=lambda *_: None)
    assert ([dict(r) for r in t.store.rows], len(t.store.events)) == before
    assert res_logs == ["Tracker updated: 0 new, 0 changed, 0 events"]


def test_sync_restores_gmail_draft_columns(tmp_path):
    root = tmp_path / "out"
    root.mkdir()
    local_run(root)
    d = root / "acme-508"
    d.mkdir(exist_ok=True)
    (d / "email.json").write_text(json.dumps({"track": "Hire-1099", "subject": "s"}))
    (d / "gmail-draft.json").write_text(json.dumps({"draft_id": "r1", "link": "https://l"}))
    t = mem()
    sync(t, root, log=lambda *_: None)
    acme = by_org(t.store)["Acme 508"]
    assert (acme["gmail_draft_id"], acme["gmail_draft_link"], acme["track"]) == \
        ("r1", "https://l", "Hire-1099")


def test_sync_backfills_subject_thread_and_message_id(tmp_path):
    """Rows drafted on the Mac get what a cloud follow-up needs (Stage 5)."""
    from osivex import output
    root = tmp_path / "out"
    rl = RunLog(root, mode="full")
    rl.step("Acme 508", "", "target", "ok", "draft ready")
    d = output.target_dir("Acme 508", root)
    output.write_json(d, output.EMAIL_FILE, {"track": "Hire-1099", "subject": "1099 tester"})
    output.write_json(d, output.GMAIL_FILE, {"draft_id": "r1", "link": "L",
                                             "thread_id": "t1",
                                             "message_id_header": "<m@osivex.com>"})
    t = mem()
    sync(t, root, log=lambda *_: None)
    r = by_org(t.store)["Acme 508"]
    assert (r["subject"], r["gmail_thread_id"], r["gmail_message_id"]) == \
        ("1099 tester", "t1", "<m@osivex.com>")
