"""Follow-ups with a fake Gmail client and an in-memory tracker. No network, no Google."""
from datetime import date

import pytest

from osivex import followups as fu
from osivex import gmail_drafts as gd
from osivex import tracker as tr
from tests.test_gmail_drafts import FakeGmail, parse

SRC = "https://x.gov/contact"
MON, TUE = date(2026, 12, 7), date(2026, 12, 8)
CFG = fu.Config(days=5, max=2)
NOW = "2026-12-14T15:00:00+00:00"


def row(org="City of X", **kw):
    base = {"org": org, "url": f"https://{org.split()[-1].lower()}.gov", "track": "Direct",
            "email": "clerk@x.gov", "email_source": SRC, "subject": "A note on the City of X homepage",
            "gmail_thread_id": "t1", "gmail_message_id": "<first@osivex.com>"}
    return {**base, **kw}


def run(rows, today=date(2026, 12, 14), fake=None, limit=5, events=(), cfg=CFG, used=0):
    fake = fake or FakeGmail()
    g = gd.GmailDrafts(lambda: fake, limit=limit, log=lambda *_: None)
    g.used_today = used
    t = tr.Tracker(tr.MemoryStore(rows, events), log=lambda *_: None)
    g.blocked = t.do_not_contact()
    step = fu.FollowUpStep(t, g, cfg, today, log=lambda *_: None, now=lambda: NOW)
    step.run()
    t.flush()
    return step, t, fake, g


def rows_of(t):
    return {r["org"]: r for r in t.store.rows}


# ---- business days ----------------------------------------------------------------

@pytest.mark.parametrize("start,end,n", [
    (MON, date(2026, 12, 14), 5),     # Monday -> next Monday
    (date(2026, 12, 11), date(2026, 12, 14), 1),  # Friday -> Monday
    (date(2026, 12, 12), date(2026, 12, 14), 1),  # Saturday -> Monday
    (MON, MON, 0), (TUE, MON, 0),
    (MON, date(2026, 12, 11), 4),
])
def test_business_days_after(start, end, n):
    assert fu.business_days_after(start, end) == n


# ---- decide (pure) -------------------------------------------------------------------

def d(r, today=date(2026, 12, 14), blocked=frozenset()):
    return fu.decide(r, today, CFG, blocked)


def test_rows_that_are_not_sent_or_follow_up_are_ignored():
    for st in ("Drafted", "Replied", "Closed", "Do not contact", "Ready to send", ""):
        assert d(row(status=st)) is None


def test_first_sight_of_sent_stamps_sent_at_for_every_track():
    for track in ("Direct", "Hire-W2", "Hire-C2C"):
        assert d(row(status="Sent", track=track)).action == fu.STAMP


def test_sent_waits_five_business_days():
    r = row(status="Sent", sent_at="2026-12-07T15:00:00+00:00")  # Monday
    assert d(r, date(2026, 12, 11)).action == fu.WAIT
    got = d(r, date(2026, 12, 14))
    assert (got.action, got.number, got.expect) == (fu.FOLLOW, 1, "Sent")


def test_sent_at_uses_the_new_york_date():
    # 03:00 UTC on Tuesday is still Monday evening in New York.
    r = row(status="Sent", sent_at="2026-12-08T03:00:00+00:00")
    assert d(r, date(2026, 12, 14)).action == fu.FOLLOW


@pytest.mark.parametrize("track", ["Hire-W2", "Hire-C2C"])
def test_w2_and_c2c_get_no_follow_ups(track):
    r = row(status="Sent", track=track, sent_at="2026-11-01T15:00:00+00:00")
    assert d(r).action == fu.SKIP


def test_follow_up_checks_its_draft_before_anything_else():
    r = row(status="Follow-up", follow_up_count="1", follow_up_draft_id="r5",
            last_follow_up_at="2026-11-01T15:00:00+00:00")
    got = d(r)
    assert (got.action, got.draft_id) == (fu.CHECK, "r5")


def test_second_follow_up_after_the_first_was_seen_sent():
    r = row(status="Follow-up", follow_up_count="1", follow_up_draft_id="r5",
            follow_up_sent_at="2026-12-07T15:00:00+00:00")
    assert d(r, date(2026, 12, 11)).action == fu.WAIT
    got = d(r, date(2026, 12, 14))
    assert (got.action, got.number, got.expect) == (fu.FOLLOW, 2, "Follow-up")


def test_after_max_follow_ups_the_row_is_closed():
    r = row(status="Follow-up", follow_up_count="2", follow_up_draft_id="r6",
            follow_up_sent_at="2026-12-07T15:00:00+00:00")
    assert d(r).action == fu.CLOSE


def test_follow_up_typed_by_hand_is_left_alone():
    assert d(row(status="Follow-up")).action == fu.SKIP


def test_do_not_contact_address_gets_no_follow_up():
    r = row(status="Sent", sent_at="2026-11-01T15:00:00+00:00", email="Clerk@x.gov")
    assert d(r, blocked={"clerk@x.gov"}).action == fu.SKIP


def test_sent_again_by_hand_after_a_follow_up_times_from_the_follow_up():
    r = row(status="Sent", sent_at="2026-11-01T15:00:00+00:00", follow_up_count="1",
            follow_up_sent_at="2026-12-10T15:00:00+00:00")
    assert d(r).action == fu.WAIT


def test_config_from_env():
    c = fu.Config.from_env({"OSIVEX_FOLLOWUP_DAYS": "3", "OSIVEX_FOLLOWUP_MAX": "x"},
                           log=lambda *_: None)
    assert (c.days, c.max) == (3, 2)


# ---- the text ------------------------------------------------------------------------

@pytest.mark.parametrize("track", sorted(fu.FOLLOW_UP_TRACKS))
@pytest.mark.parametrize("kind", ["NEXT", "LAST"])
@pytest.mark.parametrize("contact", [None, "Dr. Maria-Elena Rodriguez"])
def test_every_template_passes_the_first_email_rules(track, kind, contact):
    options = getattr(fu, kind)[track]
    assert 2 <= len(options) <= 3
    for i in range(len(options)):
        number = 1 if kind == "NEXT" else 2
        body = fu.body_for(track, number, 2, i, contact)
        assert fu.review_follow_up(body, track) == [], body


def test_review_catches_rule_breaks():
    bad = "Hello,\n\nThis is a violation. It costs $500. See https://osivex.com and WCAG."
    problems = " ".join(fu.review_follow_up(bad, "Direct"))
    for what in ("Banned", "price", "WCAG", "Links", "offer", "words"):
        assert what in problems


def test_subject_is_re_once():
    assert fu.subject_for("Hi there") == "Re: Hi there"
    assert fu.subject_for("RE: Hi there") == "RE: Hi there"


# ---- the step ------------------------------------------------------------------------

DUE = dict(status="Sent", sent_at="2026-12-07T15:00:00+00:00")


def test_stamps_sent_at_once():
    _, t, fake, _ = run([row(status="Sent")])
    r = rows_of(t)["City of X"]
    assert r["sent_at"] == NOW and r["status"] == "Sent" and fake.drafts == {}
    assert [e["event"] for e in t.store.events] == ["sent"]


def test_drafts_follow_up_in_the_same_thread(monkeypatch):
    monkeypatch.delenv("OSIVEX_POSTAL_ADDRESS", raising=False)
    step, t, fake, g = run([row(**DUE, contact="Jane Doe")])
    m, text = parse(fake.drafts["r1"])
    assert fake.threads["r1"] == "t1"
    assert m["Subject"] == "Re: A note on the City of X homepage" and m["To"] == "clerk@x.gov"
    assert m["In-Reply-To"] == "<first@osivex.com>" and text.startswith(gd.NOT_READY)
    assert "Hi Jane," in text
    r = rows_of(t)["City of X"]
    assert (r["status"], r["follow_up_count"], r["follow_up_draft_id"]) == \
        ("Follow-up", "1", "r1")
    assert "same thread" in r["reason"] and "NOT READY" in r["reason"]
    assert g.created == 1 and step.counts == {"drafted": 1}
    ev = t.store.events[-1]
    assert ev["event"] == "follow_up" and gd.counts_toward_limit(ev)


def test_without_a_thread_id_a_new_draft_and_a_verify_note(isolated_out):
    _, t, fake, _ = run([row(**DUE, gmail_thread_id="", gmail_message_id="")])
    m, _ = parse(fake.drafts["r1"])
    assert fake.threads["r1"] is None and m["In-Reply-To"] is None
    assert "NOT in the thread" in rows_of(t)["City of X"]["reason"]
    saved = (isolated_out / "city-of-x" / "follow-up-1.txt").read_text()
    assert "NOT in the Gmail thread" in saved and "Check the inbox first" in saved


def test_a_deleted_thread_falls_back_to_a_new_draft():
    from osivex.retry import FatalAPIError

    class GoneThread(FakeGmail):
        def create_draft(self, raw, thread_id=None):
            if thread_id:
                raise FatalAPIError(404, "Gmail API error 404")
            return super().create_draft(raw)

    _, t, fake, _ = run([row(**DUE)], fake=GoneThread())
    assert len(fake.drafts) == 1 and "NOT in the thread" in rows_of(t)["City of X"]["reason"]


def test_still_in_drafts_means_wait():
    fake = FakeGmail()
    fake.drafts["r5"] = "raw"
    _, t, _, g = run([row(status="Follow-up", follow_up_count="1", follow_up_draft_id="r5")],
                     fake=fake)
    r = rows_of(t)["City of X"]
    assert r["status"] == "Follow-up" and "still in Gmail Drafts" in r["reason"]
    assert not r["follow_up_sent_at"] and g.created == 0


def test_gone_from_drafts_is_stamped_then_timed():
    _, t, fake, _ = run([row(status="Follow-up", follow_up_count="1",
                             follow_up_draft_id="r5")])
    assert ("exists", "r5") in fake.calls
    assert rows_of(t)["City of X"]["follow_up_sent_at"] == NOW


def test_second_follow_up_uses_a_last_note_template():
    _, t, fake, _ = run([row(status="Follow-up", follow_up_count="1", follow_up_draft_id="r9",
                             follow_up_sent_at="2026-12-07T15:00:00+00:00")])
    _, text = parse(fake.drafts["r1"])
    assert any(line in text for line in ("my last note", "Closing the loop"))
    r = rows_of(t)["City of X"]
    assert (r["follow_up_count"], r["follow_up_draft_id"], r["follow_up_sent_at"]) == \
        ("2", "r1", "")


def test_max_follow_ups_then_closed_with_reason():
    _, t, fake, _ = run([row(status="Follow-up", follow_up_count="2", follow_up_draft_id="r9",
                             follow_up_sent_at="2026-12-07T15:00:00+00:00")])
    r = rows_of(t)["City of X"]
    assert (r["status"], r["reason"]) == ("Closed", "no reply after 2 follow-up(s)")
    assert fake.drafts == {} and t.store.events[-1]["event"] == "closed"


def test_replied_and_closed_rows_are_never_touched():
    rows = [row(org="City of A", status="Replied", sent_at="2026-11-01T15:00:00+00:00"),
            row(org="City of B", status="Closed", sent_at="2026-11-01T15:00:00+00:00")]
    _, t, fake, _ = run(rows)
    assert t.store.writes == 0 and fake.calls == []


def test_arts_reply_mark_during_the_run_wins():
    fake = FakeGmail()
    g = gd.GmailDrafts(lambda: fake, log=lambda *_: None)
    store = tr.MemoryStore([row(**DUE)])
    t = tr.Tracker(store, log=lambda *_: None)
    fu.FollowUpStep(t, g, CFG, date(2026, 12, 14), log=lambda *_: None, now=lambda: NOW).run()
    store.rows[0]["status"] = "Replied"  # Art marks the reply before the flush
    t.flush()
    assert store.rows[0]["status"] == "Replied" and store.rows[0]["follow_up_count"] == ""


def test_do_not_contact_on_another_row_blocks_the_follow_up():
    rows = [row(**DUE), row(org="Other Org", status="Do not contact", email="CLERK@x.gov")]
    _, t, fake, _ = run(rows)
    assert fake.drafts == {} and rows_of(t)["City of X"]["status"] == "Sent"


@pytest.mark.parametrize("track", ["Hire-W2", "Hire-C2C"])
def test_w2_and_c2c_never_get_a_draft(track):
    _, _, fake, _ = run([row(**DUE, track=track)])
    assert fake.drafts == {}


def test_shared_daily_limit():
    rows = [row(org=f"City of {c}", **DUE) for c in "ABC"]
    step, t, fake, g = run(rows, limit=3, used=1)
    assert len(fake.drafts) == 2 and step.counts["deferred (limit)"] == 1
    assert g.remaining() == 0


def test_templates_are_used_in_turn():
    events = [{"timestamp": "2026-12-01T15:00:00+00:00", "org": "Old", "url": "",
               "event": "follow_up", "details": "follow-up 1 drafted r0; next variant 1"}]
    rows = [row(org=f"City of {c}", **DUE) for c in "AB"]
    _, t, fake, _ = run(rows, events=events)
    texts = [parse(fake.drafts[i])[1] for i in ("r1", "r2")]
    assert "Just bringing my earlier email" in texts[0]       # variant 2
    assert "A quick follow-up on my message" in texts[1]       # variant 3
    assert "next variant 2" in t.store.events[-2]["details"]


def test_missing_subject_or_address_means_no_draft():
    rows = [row(org="City of A", **DUE, subject=""),
            row(org="City of B", **DUE, email_source="")]
    step, _, fake, _ = run(rows)
    assert fake.drafts == {} and step.counts == {"skipped": 2}


def test_demo_row_gets_no_follow_up_and_no_stamp():
    demo = "https://www.w3.org/WAI/demos/bad/before/home.html"
    assert fu.decide(row(status="Sent", url=demo), MON, CFG).action == fu.SKIP
    d = fu.decide(row(status="Sent", url=demo, sent_at="2026-11-02T15:00:00+00:00"),
                  date(2026, 12, 14), CFG)
    assert d.action == fu.SKIP and "demo" in d.why
    assert fu.decide(row(status="Test"), MON, CFG) is None


def test_follow_ups_never_name_nvda_or_call_osivex_small():
    from osivex import followups as fu
    for table in (fu.NEXT, fu.LAST):
        for track, texts in table.items():
            for t in texts:
                assert "NVDA" not in t and "small" not in t.lower(), track
    body = fu.body_for("Hire-1099", 1, 3, 0).replace("JAWS, VoiceOver", "JAWS, NVDA, VoiceOver")
    assert any("NVDA" in p for p in fu.review_follow_up(body, "Hire-1099"))
