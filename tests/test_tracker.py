"""Tracker rules with the in-memory store. No network, no Google."""
import pytest

from osivex import tracker as tr
from osivex.pipeline import Target

NOW = "2026-12-08T10:00:00+00:00"


def store(rows=(), events=()):
    return tr.MemoryStore(rows, events, now=lambda: NOW)


def row(**kw):
    base = {"org": "City of X", "url": "https://x.gov"}
    return {**base, **kw}


# ---- merge_org ---------------------------------------------------------------------

def test_new_row_starts_as_to_research_with_all_columns():
    r = tr.merge_org(None, row(track="Direct"), NOW)
    assert list(r) == tr.ORG_COLUMNS
    assert (r["status"], r["track"], r["notes"], r["updated_at"]) == \
        ("To research", "Direct", "", NOW)


def test_no_change_means_no_write():
    existing = tr.merge_org(None, row(track="Direct"), NOW)
    assert tr.merge_org(existing, row(track="Direct", status="To research"), NOW) == {}


def test_notes_and_filled_human_columns_are_never_overwritten():
    existing = {**tr.merge_org(None, row(), NOW), "contact": "Maria", "notes": "call Tue",
                "segment": "County"}
    ch = tr.merge_org(existing, row(contact="Bob", notes="agent text", segment="City",
                                    population="50k+"), NOW)
    assert ch == {"population": "50k+", "updated_at": NOW}


@pytest.mark.parametrize("human", ["Ready to send", "Sent", "Replied", "Follow-up",
                                   "Closed", "Waiting for Bob"])
def test_human_status_is_kept(human):
    existing = {**tr.merge_org(None, row(), NOW), "status": human, "reason": "mine"}
    ch = tr.merge_org(existing, row(status="Drafted", reason="new draft",
                                    last_checked=NOW), NOW)
    assert "status" not in ch and "reason" not in ch
    assert ch["last_checked"] == NOW


def test_status_moves_forward_only():
    existing = {**tr.merge_org(None, row(), NOW), "status": "Drafted",
                "draft_path": "out/x/draft.txt", "reason": "draft ready"}
    worse = tr.merge_org(existing, row(status="failed", reason="homepage failed",
                                       draft_path="", last_checked=NOW), NOW)
    assert worse == {"last_checked": NOW, "updated_at": NOW}
    better = tr.merge_org({**existing, "status": "needs_human"},
                          row(status="Drafted", reason="clean"), NOW)
    assert better["status"] == "Drafted" and better["reason"] == "clean"


@pytest.mark.parametrize("typed", ["sent", "CLOSED", "ready to send", " Replied "])
def test_human_status_in_any_case_is_kept(typed):
    existing = {**tr.merge_org(None, row(), NOW), "status": typed}
    assert "status" not in tr.merge_org(existing, row(status="Drafted"), NOW)


def test_agent_status_in_another_case_still_moves_forward_only():
    existing = {**tr.merge_org(None, row(), NOW), "status": "drafted"}
    assert tr.merge_org(existing, row(status="failed", reason="x"), NOW) == {}
    lower = {**existing, "status": "to research"}
    assert tr.merge_org(lower, row(status="skipped"), NOW)["status"] == "skipped"


def test_same_status_in_other_case_is_not_rewritten():
    existing = {**tr.merge_org(None, row(), NOW), "status": "needs video", "reason": "a"}
    ch = tr.merge_org(existing, row(status="Needs video", reason="b"), NOW)
    assert "status" not in ch and ch["reason"] == "b"


def test_status_rank():
    assert (tr.status_rank(""), tr.status_rank("Sent"), tr.status_rank("DRAFTED")) == \
        (None, -1, tr.RANK["Drafted"])


def test_same_rank_rerun_refreshes_the_outcome():
    existing = {**tr.merge_org(None, row(), NOW), "status": "skipped", "reason": "old"}
    assert tr.merge_org(existing, row(status="skipped", reason="new"), NOW)["reason"] == "new"


def test_hand_made_row_gets_missing_fields_and_a_status():
    existing = {c: "" for c in tr.ORG_COLUMNS} | row(notes="found at conf")
    ch = tr.merge_org(existing, row(track="Direct", segment="City", status="To research"), NOW)
    assert ch == {"track": "Direct", "segment": "City", "status": "To research",
                  "updated_at": NOW}


# ---- status and event mapping ------------------------------------------------------

@pytest.mark.parametrize("pst,mode,track,video,expected", [
    ("ok", "full", "Direct", False, "Needs video"),
    ("ok", "full", "Partner", True, "Drafted"),
    ("ok", "full", "Hire-W2", False, "Drafted"),
    ("ok", "check-only", "Direct", False, "needs_draft"),
    ("skipped", "full", "Direct", False, "skipped"),
    ("needs_manual", "full", "Direct", False, "needs_manual"),
    ("weird", "full", "Direct", False, "failed"),
])
def test_sheet_status(pst, mode, track, video, expected):
    assert tr.sheet_status(pst, mode=mode, track=track, has_video=video) == expected


def test_outcome_builds_row_and_event():
    summary = {"status": "needs_draft", "reason": "writer failed: 529",
               "verdict": "worth contacting", "pages_checked": 3, "blocked_pages": 0}
    r, e = tr.outcome("City of X", "https://x.gov", summary, track="Direct", timestamp=NOW)
    assert r["status"] == "needs_draft" and r["pages_checked"] == 3
    assert e == {"timestamp": NOW, "org": "City of X", "url": "https://x.gov",
                 "event": "failed", "details": "needs_draft (draft still owed): writer failed: 529"}


# ---- stores ------------------------------------------------------------------------

def test_upsert_creates_then_updates_in_one_write():
    s = store()
    t = Target(org="City of X", url="https://x.gov", track="Direct", segment="City")
    s.upsert_org(tr.target_row(t))
    s.upsert_org(row(status="Drafted", draft_path="out/city-of-x/draft.txt"))
    res = s.flush()
    assert (res.created, res.updated, s.writes) == (1, 0, 1)
    assert s.rows[0]["status"] == "Drafted" and s.rows[0]["segment"] == "City"


def test_key_ignores_case_and_trailing_slash():
    s = store([row(status="Sent", url="https://X.gov/")])
    s.upsert_org(row(status="Drafted", track="Direct"))
    res = s.flush()
    assert (res.created, res.updated) == (0, 1)
    assert s.rows[0]["status"] == "Sent" and s.rows[0]["track"] == "Direct"


def test_edits_made_during_the_run_are_respected():
    s = store([row(status="To research")])
    s.load()
    s.upsert_org(row(status="Drafted"))
    s.rows[0]["status"] = "Closed"  # Art closes it in the sheet mid-run
    s.flush()
    assert s.rows[0]["status"] == "Closed"


def test_events_append_and_are_not_duplicated():
    s = store()
    e = {"timestamp": NOW, "org": "City of X", "url": "https://x.gov", "event": "drafted",
         "details": "ok"}
    s.add_event(e)
    s.add_event(dict(e))
    assert s.flush().events == 1
    s.add_event(dict(e))
    s.add_event({**e, "event": "sent"})
    assert s.flush().events == 1 and [x["event"] for x in s.events] == ["drafted", "sent"]


def test_unknown_event_is_rejected():
    with pytest.raises(ValueError):
        store().add_event({"event": "emailed"})


def test_nothing_pending_means_no_write():
    s = store()
    s.flush()
    assert s.writes == 0


def test_null_store_explains_itself():
    res = tr.NullStore("OSIVEX_SHEET_ID not set").flush()
    assert res.describe() == "Tracker skipped: OSIVEX_SHEET_ID not set"


def test_failed_flush_does_not_raise():
    class Broken(tr.MemoryStore):
        def _write(self, *a):
            raise RuntimeError("Sheets API error 503")
    logs = []
    t = tr.Tracker(Broken(), log=logs.append)
    t.record_outcome("City of X", "https://x.gov", {"status": "ok"}, track="Direct")
    res = t.flush()
    assert res.skipped and "503" in logs[-1] and "--sync-tracker" in logs[-1]


# ---- Stage 3: email and Gmail columns, current() --------------------------------

def test_email_columns_fill_only_when_empty():
    existing = {c: "" for c in tr.ORG_COLUMNS} | row(email="art-typed@a.gov",
                                                    email_source="https://a.gov/x")
    ch = tr.merge_org(existing, row(email="other@a.gov", email_source="https://a.gov/y"),
                      NOW)
    assert "email" not in ch and "email_source" not in ch
    empty = {c: "" for c in tr.ORG_COLUMNS} | row()
    ch = tr.merge_org(empty, row(email="clerk@a.gov", email_source="https://a.gov/c"), NOW)
    assert (ch["email"], ch["email_source"]) == ("clerk@a.gov", "https://a.gov/c")


def test_gmail_columns_follow_the_status_rules():
    drafted = {c: "" for c in tr.ORG_COLUMNS} | row(status="Drafted")
    ch = tr.merge_org(drafted, row(status="Drafted", gmail_draft_id="r-1",
                                   gmail_draft_link="https://mail.google.com/x"), NOW)
    assert ch["gmail_draft_id"] == "r-1"
    sent = drafted | {"status": "Sent", "gmail_draft_id": "r-1"}
    assert tr.merge_org(sent, row(status="Drafted", gmail_draft_id="r-2"), NOW) == {}


def test_drafted_gmail_is_a_known_event():
    s = tr.MemoryStore()
    s.add_event({"timestamp": NOW, "org": "A", "url": "", "event": "drafted_gmail"})
    assert s.pending() == 1


def test_current_reads_the_store_once_and_ignores_queued_changes():
    s = tr.MemoryStore([row(org="City A", url="https://a.gov/", status="Sent")])
    t = tr.Tracker(s, log=lambda *_: None)
    assert t.current("city a", "https://A.gov")["status"] == "Sent"
    s.rows[0]["status"] = "Closed"  # cached: the snapshot of the start of the run
    assert t.current("City A", "https://a.gov")["status"] == "Sent"
    assert t.current("Other", "") is None and t.available


def test_null_tracker_is_not_available():
    t = tr.Tracker(tr.NullStore("off"), log=lambda *_: None)
    assert t.current("A", "") is None and not t.available


def test_unreadable_tracker_becomes_unavailable():
    class Broken(tr.MemoryStore):
        def _read(self):
            raise RuntimeError("boom")
    t = tr.Tracker(Broken(), log=lambda *_: None)
    assert t.current("A", "") is None and not t.available


# ---- Stage 5: follow-up writes, Do not contact, whole-sheet reads -------------------

def test_expect_status_writes_only_when_the_status_is_unchanged():
    s = store([row(status="Sent", track="Direct")])
    s.upsert_org(row(_expect_status="Sent", status="Follow-up", follow_up_count="1",
                     reason="follow-up 1 drafted"))
    assert s.flush().updated == 1
    r = s.rows[0]
    assert (r["status"], r["follow_up_count"], r["reason"]) == \
        ("Follow-up", "1", "follow-up 1 drafted")


def test_expect_status_loses_to_arts_edit_during_the_run():
    s = store([row(status="Sent")])
    s.load()
    s.upsert_org(row(_expect_status="Sent", status="Follow-up", follow_up_count="1"))
    s.rows[0]["status"] = "Replied"  # Art marks the reply mid-run
    s.flush()
    assert (s.rows[0]["status"], s.rows[0]["follow_up_count"]) == ("Replied", "")


def test_sent_at_is_stamped_once_and_never_replaced():
    s = store([row(status="Sent")])
    s.upsert_org(row(_expect_status="Sent", sent_at="2026-12-01T14:00:00+00:00"))
    s.flush()
    s.upsert_org(row(_expect_status="Sent", sent_at="2026-12-09T14:00:00+00:00"))
    s.flush()
    assert s.rows[0]["sent_at"] == "2026-12-01T14:00:00+00:00"


def test_expect_status_never_writes_other_columns():
    existing = {c: "" for c in tr.ORG_COLUMNS} | row(status="Sent", email="a@x.gov")
    ch = tr.merge_org(existing, row(_expect_status="Sent", email="b@x.gov", verdict="x",
                                    follow_up_count="1"), NOW)
    assert set(ch) == {"follow_up_count", "updated_at"}


@pytest.mark.parametrize("status", ["Replied", "Closed", "Do not contact"])
def test_normal_writes_never_touch_final_human_statuses(status):
    existing = {c: "" for c in tr.ORG_COLUMNS} | row(status=status)
    assert "status" not in tr.merge_org(existing, row(status="Drafted"), NOW)


def test_do_not_contact_collects_addresses_across_rows():
    rows = [row(status="Do not contact", email="Stop@X.gov"),
            row(org="B", status="Do not contact", email="a@b.org; c@b.org"),
            row(org="C", status="Sent", email="keep@c.org")]
    assert tr.do_not_contact(rows) == {"stop@x.gov", "a@b.org", "c@b.org"}


def test_status_dropdown_has_do_not_contact():
    assert "Do not contact" in tr.ALL_STATUSES and "Do not contact" in tr.HUMAN_STATUSES


def test_all_rows_and_events_are_read_once():
    ev = {"timestamp": NOW, "org": "City of X", "url": "https://x.gov", "event": "drafted",
          "details": "ok"}
    s = store([row(status="Sent")], [ev])
    t = tr.Tracker(s, log=lambda *_: None)
    assert [r["status"] for r in t.all_rows()] == ["Sent"]
    assert [e["event"] for e in t.all_events()] == ["drafted"]
    s.rows[0]["status"] = "Closed"
    assert t.all_rows()[0]["status"] == "Sent"  # snapshot of the start of the run


def test_null_tracker_reads_nothing():
    t = tr.Tracker(tr.NullStore("off"), log=lambda *_: None)
    assert t.all_rows() == [] and t.all_events() == [] and t.do_not_contact() == set()


def test_video_from_targets_is_kept_in_the_sheet():
    t = Target(org="City of X", url="https://x.gov", video="https://drive.example/v")
    assert tr.target_row(t)["video"] == "https://drive.example/v"


# ---- Stage 6: org finder columns ---------------------------------------------------

def test_org_finder_columns_are_at_the_end():
    assert tr.ORG_COLUMNS[-5:] == ["notes", "cms", "overlay", "source", "verified"]


def test_new_row_notes_seed_a_new_row_only():
    new = tr.merge_org(None, row(cms="CivicPlus", _new_row_notes="check mega-menu keyboard"),
                       NOW)
    assert (new["notes"], new["cms"]) == ("check mega-menu keyboard", "CivicPlus")
    existing = {**new, "notes": "Art's note"}
    ch = tr.merge_org(existing, row(_new_row_notes="agent text", cms="Revize"), NOW)
    assert ch == {}  # notes stay Art's, cms is filled only when empty


def test_org_finder_columns_fill_only_when_empty():
    existing = tr.merge_org(None, row(), NOW)
    ch = tr.merge_org(existing, row(cms="CivicPlus", overlay="AudioEye",
                                    source="Census + .gov registry", verified="2026-12-14"),
                      NOW)
    assert ch == {"cms": "CivicPlus", "overlay": "AudioEye",
                  "source": "Census + .gov registry", "verified": "2026-12-14",
                  "updated_at": NOW}
