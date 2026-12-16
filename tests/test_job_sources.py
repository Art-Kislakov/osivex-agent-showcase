"""Job sources: config, parsers on saved fixtures, fetch_all with a fake HTTP. No network."""
import json
from pathlib import Path

import pytest

from osivex import job_sources as js

FIX = Path(__file__).parent / "fixtures" / "jobs"
GH_BOARD = {"company": "Example Gov Digital", "ats": "greenhouse", "token": "examplegov",
            "website": "https://examplegov.example", "subcontractor": True}
ASHBY_BOARD = {"company": "Example Team", "ats": "ashby", "token": "example-team",
               "website": "https://exampleteam.example", "subcontractor": True}


def fixture(name):
    return json.loads((FIX / name).read_text())


def quiet(*_):
    pass


# ---- config -------------------------------------------------------------------------

def test_the_real_config_loads_with_the_example_boards():
    s = js.Sources.load()
    tokens = {b["token"]: b for b in s.boards}
    assert set(tokens) == {"levelaccess", "ad-hoc"}  # one Greenhouse, one Ashby example
    assert {b["ats"] for b in s.boards} == {"greenhouse", "ashby"}
    # Art, 2026-12-15: accessiBe excluded; "fable" on Ashby is another company.
    assert "accessibe" not in tokens and "fable" not in tokens
    subs = {b["company"] for b in s.boards if b["subcontractor"]}
    assert subs == {"Level Access", "Ad Hoc"}
    assert all(b["website"].startswith("https://") for b in s.boards)
    assert s.usajobs["queries"] and s.manual


def test_config_rejects_a_board_without_website_or_with_unknown_ats():
    with pytest.raises(ValueError, match="website"):
        js.Sources.from_dict({"boards": [{"company": "X", "ats": "greenhouse", "token": "x"}]})
    with pytest.raises(ValueError, match="unknown ats"):
        js.Sources.from_dict({"boards": [{"company": "X", "ats": "lever", "token": "x",
                                          "website": "https://x.example"}]})


# ---- helpers ------------------------------------------------------------------------

def test_plain_strips_escaped_html():
    assert js.plain("&lt;p&gt;Hello&amp;nbsp;&lt;b&gt;world&lt;/b&gt;&lt;/p&gt;") == "Hello world"


def test_day():
    assert js.day("2026-11-20T12:41:03-05:00") == "2026-11-20"
    assert js.day("") == js.day(None) == js.day("soon") == ""


def test_norm_url():
    assert js.norm_url("https://www.usajobs.gov:443/job/1/") == "https://www.usajobs.gov/job/1"
    assert js.norm_url("HTTPS://Jobs.Example.com/a?utm_source=x&gh_jid=5#top") == \
        "https://jobs.example.com/a?gh_jid=5"
    assert js.norm_url("https://x.example/a?gh_jid=5") != js.norm_url("https://x.example/a?gh_jid=6")


# ---- parsers ------------------------------------------------------------------------

def test_parse_usajobs():
    jobs = js.parse_usajobs(fixture("usajobs.json"))
    assert len(jobs) == 4
    j = jobs[0]
    assert (j.source, j.company, j.title, j.posted, j.remote, j.federal) == (
        "usajobs", "Example Agency", "IT Specialist (Section 508 Accessibility)",
        "2026-12-10", True, True)
    assert j.clearance.startswith("Public Trust")
    assert "Trusted Tester" in j.description and "ANDI" in j.description
    assert j.location == "Anywhere in the U.S. (remote job)"


def test_parse_greenhouse():
    jobs = js.parse_greenhouse(fixture("greenhouse.json"), GH_BOARD)
    assert [j.title for j in jobs][:2] == ["508 Compliance Specialist", "QA/Test Engineer"]
    j = jobs[0]
    assert j.source == "greenhouse:examplegov" and j.company == "Example Gov Digital"
    assert j.posted == "2026-12-08" and j.remote is True and j.board is GH_BOARD
    assert "<" not in j.description and "1099 contract role" in j.description
    assert jobs[3].remote is None  # Tampa, FL: the source does not say


def test_parse_ashby_skips_unlisted_jobs():
    jobs = js.parse_ashby(fixture("ashby.json"), ASHBY_BOARD)
    assert [j.title for j in jobs] == ["Senior QA Engineer (Accessibility)",
                                       "Accessibility Auditor", "Accessibility Specialist"]
    assert jobs[1].employment == "Contract" and jobs[2].remote is False
    assert jobs[0].posted == "2026-12-11"


def test_parsers_ignore_junk():
    assert js.parse_usajobs({}) == js.parse_usajobs(None) == []
    assert js.parse_greenhouse({"jobs": [{"title": "No url"}]}, GH_BOARD) == []
    assert js.parse_ashby({"jobs": [{"jobUrl": "https://x"}]}, ASHBY_BOARD) == []


# ---- fetch_all ----------------------------------------------------------------------

class FakeHTTP:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    def __call__(self, url, headers=None, params=None, log=None):
        self.calls.append((url, headers or {}, params or {}))
        for part, err in self.fail.items():
            if part in url:
                raise err
        if "usajobs" in url:
            return fixture("usajobs.json")
        if "greenhouse" in url:
            return fixture("greenhouse.json")
        return fixture("ashby.json")


SOURCES = js.Sources(usajobs={"queries": [{"Keyword": "Section 508"}], "results_per_page": 50},
                     boards=[GH_BOARD, ASHBY_BOARD])
KEYS = {"USAJOBS_API_KEY": "k-123", "USAJOBS_EMAIL": "info@osivex.com"}


def test_usajobs_is_skipped_without_a_key_and_the_boards_still_run():
    http = FakeHTTP()
    r = js.fetch_all(SOURCES, 14, env={}, get_json=http, log=quiet)
    assert "usajobs" in r.skipped and not any("usajobs" in c[0] for c in http.calls)
    assert r.counts == {"greenhouse:examplegov": 4, "ashby:example-team": 3}


def test_usajobs_request_headers_and_params():
    http = FakeHTTP()
    r = js.fetch_all(SOURCES, 14, env=KEYS, get_json=http, log=quiet)
    url, headers, params = http.calls[0]
    assert url == js.USAJOBS_URL
    assert headers == {"Host": "data.usajobs.gov", "User-Agent": "info@osivex.com",
                       "Authorization-Key": "k-123"}
    assert params == {"Keyword": "Section 508", "DatePosted": "14", "ResultsPerPage": "50",
                      "WhoMayApply": "Public"}
    assert r.counts["usajobs"] == 4
    # The boards get the generic User-Agent, never the email.
    assert all(not h for u, h, _ in http.calls[1:])


def test_a_failing_board_does_not_stop_the_others():
    http = FakeHTTP(fail={"greenhouse": js.SourceError("Job source error 404: not found")})
    r = js.fetch_all(SOURCES, 14, env={}, get_json=http, log=quiet)
    assert "greenhouse:examplegov" in r.failed and r.counts == {"ashby:example-team": 3}
    assert not r.fatal


def test_a_refused_usajobs_key_is_fatal():
    http = FakeHTTP(fail={"usajobs": js.SourceError("401", fatal=True)})
    r = js.fetch_all(SOURCES, 14, env=KEYS, get_json=http, log=quiet)
    assert r.fatal and "usajobs" in r.failed and len(r.counts) == 3


def test_http_json_maps_errors(monkeypatch):
    import requests

    class Resp:
        def __init__(self, status):
            self.status_code = status
            self.headers = {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError(response=self)

        def json(self):
            return {"ok": True}

    seq = iter([Resp(503), Resp(200)])
    monkeypatch.setattr(requests, "get", lambda *a, **k: next(seq))
    assert js.http_json("https://x.example", sleep=lambda _: None, log=quiet) == {"ok": True}
    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp(401))
    with pytest.raises(js.SourceError) as e:
        js.http_json("https://x.example", sleep=lambda _: None, log=quiet)
    assert e.value.fatal
    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp(404))
    with pytest.raises(js.SourceError) as e:
        js.http_json("https://x.example", sleep=lambda _: None, log=quiet)
    assert not e.value.fatal
