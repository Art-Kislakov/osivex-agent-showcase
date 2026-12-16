"""Job finder step: selection, dedup, cap, age, Hire-1099 leads, the Jobs tab, --daily.
Fixtures and fakes only: no network, no Google, no API."""
from datetime import date

import pytest

from osivex import job_fit as jf
from osivex import jobs as jb
from osivex import output
from osivex import tracker as tr
from osivex.job_sources import Sources
from tests.test_job_sources import ASHBY_BOARD, GH_BOARD, KEYS, FakeHTTP

TODAY = date(2026, 12, 15)
NOW = "2026-12-15T13:30:00+00:00"
PROFILE = jf.Profile.load()
SOURCES = Sources(usajobs={"queries": [{"Keyword": "Section 508"}]},
                  boards=[GH_BOARD, ASHBY_BOARD],
                  manual=[{"company": "Deque Systems", "url": "https://www.deque.com/careers/"}])


def quiet(*_):
    pass


class NoModel:
    def __init__(self, text=None):
        self.text = text
        self.asked = []

    def reason(self, job, fit):
        self.asked.append(job.title)
        return self.text

    def describe(self):
        return "model off"


@pytest.fixture(autouse=True)
def out_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(output, "OUT", tmp_path / "out")


def step(store, cfg=None, dry_run=False, http=None, reasoner=None, env=KEYS):
    t = tr.Tracker(store, log=quiet)
    return t, jb.JobStep(t, cfg or jb.JobsConfig(), dry_run=dry_run, sources=SOURCES,
                         profile=PROFILE, get_json=http or FakeHTTP(),
                         reasoner=reasoner or NoModel(), env=env, today=TODAY,
                         now=lambda: NOW, log=quiet)


def titles(rows):
    return [r["title"] for r in rows]


# ---- config ------------------------------------------------------------------------

def test_config_defaults_and_env():
    assert (jb.JobsConfig().daily, jb.JobsConfig().max_age_days) == (15, 14)
    c = jb.JobsConfig.from_env({"OSIVEX_JOBS_DAILY": "3", "OSIVEX_JOBS_MAX_AGE_DAYS": "x"},
                               log=quiet)
    assert (c.daily, c.max_age_days) == (3, 14)


# ---- one run -----------------------------------------------------------------------

# Best first; equal scores: newest first.
# The first two both reach the 100 cap; the newer posting goes first.
EXPECTED = ["Accessibility Auditor", "IT Specialist (Section 508 Accessibility)",
            "508 Compliance Specialist", "Accessibility Tester",
            "Senior QA Engineer (Accessibility)", "QA/Test Engineer"]


def test_a_run_appends_the_right_jobs_best_first():
    store = tr.MemoryStore()
    t, s = step(store)
    s.run([])
    # Budget Analyst and Account Executive: not relevant; EX-1003: older than 14 days;
    # the unlisted Ashby job: never read; Top Secret on-site and Denver on-site: below
    # the minimum score.
    assert titles(store.jobs) == EXPECTED
    scores = [int(r["fit_score"]) for r in store.jobs]
    assert scores == sorted(scores, reverse=True)
    first = store.jobs[1]  # the USAJOBS posting
    assert first == {**first, "found_at": NOW, "source": "USAJOBS", "remote": "yes",
                     "type": "W2", "clearance": "Public Trust", "posted": "2026-12-10",
                     "status": "New", "notes": "",
                     "url": "https://www.usajobs.gov:443/job/900000001"}
    by = {r["title"]: r for r in store.jobs}
    assert by["508 Compliance Specialist"]["type"] == "1099"
    assert by["508 Compliance Specialist"]["source"] == "Greenhouse (examplegov)"
    assert by["Accessibility Auditor"]["type"] == "contract"
    assert by["Accessibility Tester"]["type"] == "W2"
    assert "Florida" in by["Accessibility Tester"]["fit_reason"]
    assert (output.OUT / jb.JOBS_CSV).read_text().count("\n") == len(EXPECTED) + 1
    assert "6 new job(s) in Jobs" in s.describe()


def test_dedup_by_url_and_by_company_and_title_and_rows_are_never_changed():
    mine = [
        # Art already applied: the URL comes back with :443 dropped and a utm tag.
        {"found_at": "2026-12-10T13:30:00+00:00", "source": "USAJOBS",
         "company": "Example Agency", "title": "IT Specialist (Section 508 Accessibility)",
         "url": "https://www.usajobs.gov/job/900000001?utm_source=x", "status": "Applied",
         "notes": "applied Dec 11", "fit_score": "100"},
        # Same company and title, other URL (re-posted).
        {"company": "EXAMPLE TEAM", "title": "Accessibility auditor",
         "url": "https://jobs.ashbyhq.com/example-team/old", "status": "Skipped"},
    ]
    store = tr.MemoryStore(jobs=mine)
    before = [dict(r) for r in store.jobs]
    _, s = step(store)
    s.run([])
    assert store.jobs[:2] == before
    new = titles(store.jobs[2:])
    assert "IT Specialist (Section 508 Accessibility)" not in new
    assert "Accessibility Auditor" not in new and len(new) == 4
    assert s.sel.known == 2


def test_the_cap_keeps_the_best_and_zero_turns_the_step_off():
    store = tr.MemoryStore()
    _, s = step(store, jb.JobsConfig(daily=2))
    s.run([])
    assert titles(store.jobs) == EXPECTED[:2] and s.sel.over_cap == 4
    store = tr.MemoryStore()
    _, s = step(store, jb.JobsConfig(daily=0))
    assert s.run([]) == [] and store.jobs == [] and "off" in s.describe()


def test_age_limit():
    store = tr.MemoryStore()
    _, s = step(store, jb.JobsConfig(max_age_days=90))
    s.run([])
    assert "Accessibility Program Specialist" in titles(store.jobs)


def test_the_same_job_from_two_usajobs_queries_is_added_once():
    store = tr.MemoryStore()
    two = Sources(usajobs={"queries": [{"Keyword": "a"}, {"Keyword": "b"}]})
    t = tr.Tracker(store, log=quiet)
    s = jb.JobStep(t, sources=two, profile=PROFILE, get_json=FakeHTTP(), reasoner=NoModel(),
                   env=KEYS, today=TODAY, now=lambda: NOW, log=quiet)
    s.run([])
    assert titles(store.jobs) == ["IT Specialist (Section 508 Accessibility)"]


def test_model_reason_replaces_the_rule_reason_only_when_given():
    store = tr.MemoryStore()
    m = NoModel("Fits: Section 508.")
    _, s = step(store, reasoner=m)
    s.run([])
    assert m.asked == EXPECTED  # the step asks; the Reasoner enforces its own limit
    assert {r["fit_reason"] for r in store.jobs} == {"Fits: Section 508."}
    store = tr.MemoryStore()
    _, s = step(store)
    s.run([])
    assert store.jobs[0]["fit_reason"].startswith("matches: ")


def test_without_a_usajobs_key_the_boards_still_run():
    store = tr.MemoryStore()
    _, s = step(store, env={})
    s.run([])
    assert "IT Specialist (Section 508 Accessibility)" not in titles(store.jobs)
    assert len(store.jobs) == 5 and "skipped: usajobs" in s.describe() and not s.errors


def test_a_refused_key_is_an_error_for_the_summary():
    from osivex.job_sources import SourceError
    store = tr.MemoryStore()
    _, s = step(store, http=FakeHTTP(fail={"usajobs": SourceError("401 refused", fatal=True)}))
    s.run([])
    assert s.errors and len(store.jobs) == 5


def test_no_tracker_means_no_run():
    t = tr.Tracker(tr.NullStore("OSIVEX_SHEET_ID not set"), log=quiet)
    s = jb.JobStep(t, sources=SOURCES, profile=PROFILE, get_json=FakeHTTP(),
                   reasoner=NoModel(), env=KEYS, today=TODAY, log=quiet)
    with pytest.raises(RuntimeError, match="tracker"):
        s.run([])


def test_a_failed_jobs_read_writes_nothing():
    class Broken(tr.MemoryStore):
        def read_jobs(self):
            raise RuntimeError("Sheets API error 503")
    store = Broken()
    _, s = step(store)
    with pytest.raises(RuntimeError):
        s.run([])
    assert store.jobs == [] and store.rows == []


# ---- Hire-1099 leads -----------------------------------------------------------------

def test_subcontractors_with_a_non_w2_job_become_hire_1099_rows():
    store = tr.MemoryStore()
    t, s = step(store)
    added = s.run([])
    t.flush()
    rows = {r["org"]: r for r in store.rows}
    assert set(rows) == {"Example Gov Digital", "Example Team"}
    gov = rows["Example Gov Digital"]
    assert (gov["track"], gov["segment"], gov["status"], gov["url"]) == (
        "Hire-1099", "508 contractor", "To research", "https://examplegov.example")
    assert gov["source"].startswith("Jobs: https://job-boards.greenhouse.io/examplegov/")
    assert "Hire-1099 lead from job posting" in gov["notes"]
    assert {e["event"] for e in store.events} == {"org_added"}
    assert {r["org"] for r in added} == set(rows)  # for --daily's targets step


def test_no_lead_from_a_non_subcontractor_or_a_w2_only_company():
    w2_only = {**ASHBY_BOARD}
    not_sub = {**GH_BOARD, "subcontractor": False}
    store = tr.MemoryStore()
    t = tr.Tracker(store, log=quiet)

    class W2Only(FakeHTTP):
        def __call__(self, url, **kw):
            data = super().__call__(url, **kw)
            if "ashby" in url:
                data = {"jobs": [j for j in data["jobs"] if j["employmentType"] == "FullTime"]}
            return data

    s = jb.JobStep(t, sources=Sources(boards=[not_sub, w2_only]), profile=PROFILE,
                   get_json=W2Only(), reasoner=NoModel(), env={}, today=TODAY,
                   now=lambda: NOW, log=quiet)
    assert s.run([]) == []
    t.flush()
    assert store.rows == [] and store.jobs


@pytest.mark.parametrize("existing", [
    {"org": "Example Team", "url": "", "status": "Closed"},
    {"org": "Someone", "url": "https://www.exampleteam.example/contact", "status": "Do not contact"},
])
def test_a_company_already_in_the_tracker_is_never_added_again(existing):
    store = tr.MemoryStore([existing])
    t, s = step(store)
    s.run(t.all_rows())
    t.flush()
    assert [r["org"] for r in store.rows].count("Example Team") <= 1
    assert "Example Gov Digital" in {r["org"] for r in store.rows}
    assert len(store.rows) == 2


def test_dry_run_writes_nothing_to_the_tracker():
    store = tr.MemoryStore()
    t, s = step(store, dry_run=True)
    assert s.run([]) == []
    t.flush()
    assert store.jobs == [] and store.rows == [] and store.writes == 0
    assert "dry run" in s.describe() and len(s.leads) == 2
    assert (output.OUT / jb.JOBS_CSV).exists()


def test_manual_line_lists_companies_without_a_feed():
    _, s = step(tr.MemoryStore())
    assert "Deque Systems https://www.deque.com/careers/" in s.manual_line()


# ---- --daily --------------------------------------------------------------------------

def test_daily_runs_jobs_before_targets_and_researches_the_leads():
    from tests.test_daily import World
    w = World([])
    t = w.tracker
    js = jb.JobStep(t, sources=SOURCES, profile=PROFILE, get_json=FakeHTTP(), reasoner=NoModel(),
                    env=KEYS, today=TODAY, now=lambda: NOW, log=quiet)
    res = w.run(job_step=js)
    assert res.steps.index("jobs") < res.steps.index("targets")
    assert len(w.store.jobs) == len(EXPECTED)
    assert set(w.processed) == {"Example Gov Digital", "Example Team"}
    assert any(line.startswith("Job finder: 6 new job(s)") for line in res.lines)
    # 2026-12-14 is a Monday: the by-hand list is in the summary.
    assert any("Deque Systems" in line for line in res.lines)


def test_daily_reports_a_job_finder_failure_but_still_runs_targets():
    from tests.test_daily import World, sheet_row

    class Boom(jb.JobStep):
        def run(self, rows):
            raise RuntimeError("Sheets API error 503")

    w = World([sheet_row("New Org", "To research")])
    js = Boom(w.tracker, sources=SOURCES, profile=PROFILE, log=quiet)
    res = w.run(job_step=js)
    assert w.processed == ["New Org"]
    assert any("job finder failed" in e for e in res.errors)


def test_daily_without_a_job_step():
    from tests.test_daily import World
    res = World([]).run()
    assert "Job finder: off" in res.lines


# ---- run.py --find-jobs -----------------------------------------------------------------

def test_cli_find_jobs_needs_the_tracker(monkeypatch):
    import run
    monkeypatch.setattr(run, "open_tracker", lambda **kw: tr.Tracker(tr.NullStore("off"),
                                                                     log=quiet))
    assert run.find_jobs(dry_run=True, limit=None) == 1


def test_cli_find_jobs_dry_run_opens_the_tracker_read_only(monkeypatch):
    import run
    store = tr.MemoryStore()
    seen = {}

    def fake_open(**kw):
        seen.update(kw)
        return tr.Tracker(store, log=quiet)

    class Fixed(jb.JobStep):
        def __init__(self, tracker, cfg, dry_run=False):
            super().__init__(tracker, cfg, dry_run=dry_run, sources=SOURCES, profile=PROFILE,
                             get_json=FakeHTTP(), reasoner=NoModel(), env=KEYS, today=TODAY,
                             now=lambda: NOW, log=quiet)

    monkeypatch.setattr(run, "open_tracker", fake_open)
    monkeypatch.setattr(jb, "JobStep", Fixed)
    assert run.find_jobs(dry_run=True, limit=2) == 0
    assert seen == {"read_only": True} and store.jobs == [] and store.rows == []
    assert run.find_jobs(dry_run=False, limit=2) == 0
    assert titles(store.jobs) == EXPECTED[:2] and len(store.rows) == 2


@pytest.mark.parametrize("argv", [["--find-jobs", "--daily"], ["--find-jobs", "--region",
                                                                "statewide"],
                                  ["--find-jobs", "--limit", "-1"]])
def test_cli_find_jobs_runs_on_its_own(monkeypatch, argv):
    import sys

    import run
    monkeypatch.setattr(sys, "argv", ["run.py", *argv])
    monkeypatch.setattr(run, "load_env", lambda: None)
    with pytest.raises(SystemExit) as e:
        run.main()
    assert e.value.code == 2
