"""`run.py --daily` with fakes: in-memory tracker, fake Gmail, fake pipeline, fake finder.
No network, no Google, no API."""
from datetime import date

import pytest

import run
from osivex import daily as dl
from osivex import gmail_drafts as gd
from osivex import output
from osivex import tracker as tr
from osivex.contact_step import ContactStep
from osivex.contacts import FOUND, ContactResult
from osivex.followups import Config
from osivex.runlog import RunLog
from tests.test_contact_step import FakeFinder
from tests.test_gmail_drafts import FakeGmail

TODAY = date(2026, 12, 14)  # a Monday
SRC = "https://x.gov/contact"
SIG = "Art Kislakov\nOSIVEX\nP.O. Box 12, Boca Raton, FL 33431"


def sheet_row(org, status, **kw):
    return {"org": org, "url": f"https://{org.lower().replace(' ', '')}.gov",
            "track": "Hire-1099", "segment": "508 contractor", "status": status, **kw}


def due_follow_up(org="Sent Org"):
    return sheet_row(org, "Sent", track="Direct", segment="City", email="a@sent.gov",
                     email_source=SRC, subject="A note", sent_at="2026-12-07T15:00:00+00:00",
                     gmail_thread_id="t0", gmail_message_id="<m0@osivex.com>")


class World:
    """One shared timeline of what happened, in order."""

    def __init__(self, rows, events=(), limit=5, finder=None):
        self.order = []
        self.store = tr.MemoryStore(rows, events)
        self.tracker = tr.Tracker(self.store, log=lambda *_: None)
        world = self

        class Gmail(FakeGmail):
            def create_draft(self, raw, thread_id=None):
                world.order.append(("gmail", "follow-up" if thread_id else "draft"))
                return super().create_draft(raw, thread_id)

        self.fake = Gmail()
        self.gmail = gd.GmailDrafts(lambda: self.fake, limit=limit, log=lambda *_: None)
        self.finder = finder or FakeFinder()
        self.contacts = ContactStep(self.finder, self.tracker, log=lambda *_: None)
        self.processed = []

    def process(self, t, max_pages=3, check_only=False, runlog=None, contacts=None):
        self.order.append(("process", t.org))
        self.processed.append(t.org)
        d = output.target_dir(t.name)
        output.write_json(d, output.EMAIL_FILE, {
            "org": t.org, "url": t.url or "", "track": t.track, "subject": f"Hi {t.org}",
            "body": "Hello,\n\nBody.", "signature": SIG, "email": t.recipient,
            "email_source": t.email_source if t.recipient else None, "video": t.video})
        rec = runlog.step(t.name, t.url, "target", "ok", "draft ready")
        return {"org": t.name, "url": t.url or "", "status": "ok", "reason": "draft ready",
                "email_dir": str(d), "timestamp": rec["timestamp"], "pages": "-"}

    def run(self, cfg=None, **kw):
        return dl.run_daily(self.tracker, self.gmail, contacts=self.contacts,
                            process_fn=self.process, cfg=cfg or dl.DailyConfig(),
                            follow_cfg=Config(5, 2), today=TODAY,
                            runlog=RunLog(mode="full"), log=lambda *_: None, **kw)

    def rows(self):
        return {r["org"]: r for r in self.store.rows}


def test_steps_run_in_order_and_follow_ups_come_first():
    w = World([sheet_row("New Org", "To research"), due_follow_up()])
    res = w.run()
    assert res.steps == list(dl.STEPS)
    assert w.order == [("gmail", "follow-up"), ("process", "New Org"), ("gmail", "draft")]
    assert w.rows()["Sent Org"]["status"] == "Follow-up"
    assert w.rows()["New Org"]["status"] == "Drafted" and res.errors == []


def test_targets_come_from_the_sheet():
    rows = [sheet_row("A", "To research"), sheet_row("B", "Drafted"),
            sheet_row("C", "to research"), sheet_row("D", "Needs video"),
            sheet_row("E", "Needs video", track="Direct", segment="City",
                      video="https://drive.example/v"),
            sheet_row("F", "Sent"), sheet_row("G", "skipped")]
    w = World(rows)
    w.run()
    assert w.processed == ["A", "C", "E"]


def test_max_targets_per_run():
    w = World([sheet_row(c, "To research") for c in "ABC"])
    res = w.run(cfg=dl.DailyConfig(max_targets=2))
    assert w.processed == ["A", "B"] and "1 still waiting" in " ".join(res.lines)


def test_daily_limit_is_shared_and_stops_new_targets():
    w = World([due_follow_up(), sheet_row("A", "To research"), sheet_row("B", "To research")],
              limit=2)
    res = w.run()
    assert [o for o in w.order if o[0] == "gmail"] == [("gmail", "follow-up"), ("gmail", "draft")]
    assert w.processed == ["A"] and "Gmail limit is used up" in " ".join(res.lines)


def test_limit_counts_drafts_made_earlier_today():
    events = [{"timestamp": "2026-12-14T14:00:00+00:00", "org": "X", "url": "",
               "event": "drafted_gmail", "details": "created r1"}]
    w = World([sheet_row("A", "To research")], events=events, limit=1)
    w.run()
    assert w.processed == []


def test_do_not_contact_target_is_skipped_without_work():
    rows = [sheet_row("A", "To research", email="stop@a.gov", email_source=SRC),
            sheet_row("Old", "Do not contact", email="STOP@a.gov")]
    w = World(rows)
    w.run()
    assert w.processed == [] and w.rows()["A"]["status"] == "skipped"
    assert "Do not contact" in w.rows()["A"]["reason"]


def test_contacts_for_drafted_rows_searched_once():
    found = ContactResult(status=FOUND, email="ada@b.gov", email_source="https://b.gov/ada",
                          role="ada_coordinator", reason="ok")
    rows = [sheet_row("B", "Drafted", track="Direct", segment="City", gmail_draft_id="r1",
                      reason="draft ready"),
            sheet_row("C", "Drafted", track="Direct", segment="City")]
    events = [{"timestamp": "2026-12-01T00:00:00+00:00", "org": "C", "url": "https://c.gov",
               "event": "contact_not_found", "details": "none"}]
    w = World(rows, events=events, finder=FakeFinder(found))
    res = w.run()
    assert [c[0] for c in w.finder.calls] == ["B"]
    b = w.rows()["B"]
    assert b["email"] == "ada@b.gov" and "add ada@b.gov as To" in b["reason"]
    assert "1 searched, 1 found" in " ".join(res.lines)


def test_tracker_is_required():
    w = World([])
    w.tracker = tr.Tracker(tr.NullStore("OSIVEX_SHEET_ID not set"), log=lambda *_: None)
    with pytest.raises(dl.DailyError, match="tracker is required"):
        w.run()


def test_gmail_is_required():
    w = World([sheet_row("A", "To research")])
    w.gmail = gd.GmailDrafts(lambda: FakeGmail(box="someone@else.com"), log=lambda *_: None)
    with pytest.raises(dl.DailyError, match="Gmail is required"):
        w.run()
    assert w.processed == []


def test_daily_config_from_env():
    c = dl.DailyConfig.from_env({"OSIVEX_DAILY_MAX_TARGETS": "4",
                                 "OSIVEX_DAILY_MAX_PAGES": "0"}, log=lambda *_: None)
    assert (c.max_targets, c.max_contacts, c.max_pages) == (4, 5, 3)


# ---- run.py --daily -------------------------------------------------------------------

def test_failed_daily_exits_1_with_a_github_error(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(run, "open_tracker", lambda **kw: tr.Tracker(
        tr.NullStore("unavailable (Google sign-in expired)"), log=lambda *_: None))
    monkeypatch.setattr(run, "open_gmail", lambda **kw: gd.GmailDrafts(None))
    assert run.daily(no_contacts=True) == 1
    out = capsys.readouterr().out
    assert "\n::error::Daily run failed: the tracker is required" in out
    assert "sign-in expired" in out


def test_failed_daily_outside_ci_prints_a_plain_error(monkeypatch, capsys):
    monkeypatch.setattr(run, "open_tracker", lambda **kw: tr.Tracker(
        tr.NullStore("OSIVEX_SHEET_ID not set"), log=lambda *_: None))
    monkeypatch.setattr(run, "open_gmail", lambda **kw: gd.GmailDrafts(None))
    assert run.daily(no_contacts=True) == 1
    out = capsys.readouterr().out
    assert "\nERROR: Daily run failed" in out and "::error::" not in out


def test_daily_flags_run_alone(monkeypatch):
    monkeypatch.setattr("sys.argv", ["run.py", "--daily", "--targets", "t.csv"])
    with pytest.raises(SystemExit) as e:
        run.main()
    assert e.value.code == 2


# ---- secrets never reach out/ or the log ----------------------------------------------

SECRETS = {"ANTHROPIC_API_KEY": "sk-ant-SENTINEL-KEY-123",
           "OSIVEX_SHEET_ID": "SENTINELSHEETID0123456789abcdef",
           "OSIVEX_OAUTH_TOKEN_JSON": '{"refresh_token": "SENTINEL-REFRESH"}',
           "OSIVEX_OAUTH_CLIENT_JSON": '{"client_secret": "SENTINEL-CLIENT"}'}


def test_no_secrets_in_out_or_log(monkeypatch, isolated_out):
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    logged = []
    w = World([due_follow_up(), sheet_row("A", "To research")])
    dl.run_daily(w.tracker, w.gmail, contacts=w.contacts, process_fn=w.process,
                 follow_cfg=Config(5, 2), today=TODAY, runlog=RunLog(mode="full"),
                 log=logged.append)
    text = "\n".join(logged) + "".join(
        p.read_text(errors="ignore") for p in isolated_out.rglob("*") if p.is_file())
    assert isolated_out.exists() and text
    for marker in ("SENTINEL", *SECRETS.values()):
        assert marker not in text


# ---- test / demo rows (status Test, W3C BAD demo URL) --------------------------------

DEMO = "https://www.w3.org/WAI/demos/bad/before/home.html"


def test_test_and_demo_rows_are_left_alone():
    rows = [sheet_row("Real", "To research"),
            sheet_row("Marked", "Test"),
            {**sheet_row("Demo", "To research", track="Direct", segment="City"), "url": DEMO},
            {**sheet_row("Demo drafted", "Drafted", track="Direct", segment="City"),
             "url": DEMO.replace("home", "news")},
            {**due_follow_up("Demo sent"), "url": DEMO.replace("home", "survey")}]
    w = World(rows, finder=FakeFinder(ContactResult(status=FOUND, email="x@w3.org",
                                                    email_source=DEMO, role="general_info")))
    res = w.run()
    assert w.processed == ["Real"]
    assert w.finder.calls == []                        # no contact search on the demo
    assert [o for o in w.order if o[0] == "gmail"] == [("gmail", "draft")]  # Real only
    assert w.rows()["Marked"]["status"] == "Test"
    assert w.rows()["Demo"]["status"] == "To research"
    sent = w.rows()["Demo sent"]
    assert (sent["status"], sent.get("follow_up_count") or "") == ("Sent", "")
    assert "4 test / demo row(s) left alone" in res.lines[0]


def test_off_limits():
    assert tr.off_limits({"status": "test"}) == "status Test"
    assert tr.off_limits({"status": "To research", "url": DEMO}).startswith("demo site")
    assert tr.off_limits({"status": "To research", "url": "https://w3.org/WAI/demos/bad/"})
    assert tr.off_limits({"status": "To research", "url": "https://www.w3.org/WAI/"}) is None
    assert tr.off_limits({"status": "Drafted", "url": "https://city.gov/"}) is None
    assert tr.off_limits({}, DEMO)
    assert "Test" in tr.ALL_STATUSES and "Test" in tr.HUMAN_STATUSES


# ---- Stage 6: the org finder step ------------------------------------------------------

class FakeFetcher:
    def __init__(self, title="City of Jupiter FL"):
        self.title, self.closed, self.urls = title, False, []

    def fetch(self, url):
        from osivex.contacts import FetchedPage
        self.urls.append(url)
        return FetchedPage(url, title=self.title, status=200,
                           html=f"<title>{self.title}</title>")

    def close(self):
        self.closed = True


def jupiter():
    from osivex.org_sources import Candidate
    return Candidate("City of Jupiter", "City", "099", "Palm Beach County", 62000,
                     urls=[("https://jupiter.fl.us", "Wikidata P856")],
                     data_source="Census V2025", match=["jupiter"],
                     kind_words=("city", "fl"))


def org_step(w, fetcher, cands=None, **cfg):
    from osivex import org_finder as of
    return of.OrgStep(w.tracker, of.OrgFinderConfig(**cfg), candidates=lambda: cands or [jupiter()],
                      fetcher=lambda: fetcher, today="2026-12-14", log=lambda *_: None)


def test_new_org_is_added_then_researched_in_the_same_run():
    w = World([sheet_row("Old Org", "To research")])
    f = FakeFetcher()
    res = w.run(org_step=org_step(w, f))
    assert res.steps == list(dl.STEPS) and dl.STEPS.index("orgs") < dl.STEPS.index("targets")
    assert w.processed == ["Old Org", "City of Jupiter"]  # sheet rows first, then new ones
    row = w.rows()["City of Jupiter"]
    assert (row["segment"], row["population"], row["verified"]) == ("City", "50k+", "2026-12-14")
    assert f.closed  # the finder's browser is closed before the checker starts
    assert any(l.startswith("Org finder: 1 added") for l in res.lines)
    assert not res.errors


def test_org_finder_failure_is_reported_but_targets_still_run():
    w = World([sheet_row("Old Org", "To research")])

    def broken():
        raise FileNotFoundError("data/fl/cities.csv is missing")

    from osivex import org_finder as of
    step = of.OrgStep(w.tracker, of.OrgFinderConfig(), candidates=broken,
                      fetcher=FakeFetcher, log=lambda *_: None)
    res = w.run(org_step=step)
    assert w.processed == ["Old Org"]
    assert res.errors == ["org finder failed: data/fl/cities.csv is missing"]


def test_org_finder_off_and_zero_limit():
    w = World([])
    assert "Org finder: off" in w.run().lines
    w = World([])
    f = FakeFetcher()
    res = w.run(org_step=org_step(w, f, daily=0))
    assert "Org finder: off (OSIVEX_ORG_FINDER_DAILY=0)" in res.lines and f.urls == []


def test_org_already_in_the_sheet_is_not_added_by_the_daily_run():
    w = World([sheet_row("City of Jupiter", tr.DO_NOT_CONTACT, url="https://jupiter.fl.us")])
    f = FakeFetcher()
    w.run(org_step=org_step(w, f))
    assert len(w.store.rows) == 1 and f.urls == [] and w.processed == []


def test_needs_manual_org_is_not_researched():
    w = World([])
    w.run(org_step=org_step(w, FakeFetcher(title="Parked domain")))
    row = w.rows()["City of Jupiter"]
    assert row["status"] == "needs_manual" and "name_not_on_page" in row["reason"]
    assert w.processed == []


def test_org_finder_writes_its_csv(isolated_out):
    w = World([])
    w.run(org_step=org_step(w, FakeFetcher()))
    assert "City of Jupiter" in (isolated_out / "org-finder.csv").read_text()


def _patch_org_cli(monkeypatch, rows):
    from osivex import org_finder as of
    store = tr.MemoryStore(rows)
    calls = {}

    def fake_open(**kw):
        calls.update(kw)
        return tr.Tracker(store, log=lambda *_: None)

    monkeypatch.setattr(run, "open_tracker", fake_open)
    monkeypatch.setattr(of, "load_candidates", lambda **kw: [jupiter()])
    monkeypatch.setattr(of, "page_fetcher", FakeFetcher)
    return store, calls


def test_find_orgs_dry_run_reads_the_tracker_and_writes_nothing(monkeypatch, isolated_out,
                                                               capsys):
    store, calls = _patch_org_cli(monkeypatch, [sheet_row("Old Org", "Sent")])
    assert run.find_orgs(dry_run=True, limit=None, region=None) == 0
    assert calls == {"read_only": True}
    assert len(store.rows) == 1 and store.writes == 0
    out = capsys.readouterr().out
    assert "City of Jupiter" in out and "Dry run (nothing written)" in out
    assert "City of Jupiter" in (isolated_out / "org-finder.csv").read_text()


def test_find_orgs_writes_rows_and_events(monkeypatch, isolated_out):
    store, calls = _patch_org_cli(monkeypatch, [])
    assert run.find_orgs(dry_run=False, limit=5, region="statewide") == 0
    assert calls == {"read_only": False}
    assert store.rows[0]["org"] == "City of Jupiter" and store.rows[0]["status"] == "To research"
    assert store.events[0]["event"] == "org_added"


def test_find_orgs_needs_the_tracker(monkeypatch):
    monkeypatch.setattr(run, "open_tracker",
                        lambda **kw: tr.Tracker(tr.NullStore("OSIVEX_SHEET_ID not set")))
    assert run.find_orgs(dry_run=True, limit=None, region=None) == 1


@pytest.mark.parametrize("argv", [["--dry-run"], ["--limit", "3"], ["--find-orgs", "--daily"],
                                  ["--refresh-sources", "--dry-run"],
                                  ["--find-orgs", "https://x.gov"]])
def test_org_flags_run_on_their_own(monkeypatch, argv):
    monkeypatch.setattr("sys.argv", ["run.py", *argv])
    monkeypatch.setattr(run, "load_env", lambda: None)
    with pytest.raises(SystemExit) as e:
        run.main()
    assert e.value.code == 2
