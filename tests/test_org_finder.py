"""Org finder: dedup, priority, cap, tracker rows. Fake pages and the in-memory tracker."""
import pytest

from osivex import org_finder as of
from osivex import tracker as tr
from osivex.contacts import FetchedPage
from osivex.org_sources import Candidate

NOW = "2026-12-14T12:00:00+00:00"
TODAY = "2026-12-14"


def cand(org, segment="City", county="099", pop=10000, url=None, **kw):
    core = org.lower().replace("city of ", "").replace("town of ", "")
    host = f"https://{core.replace(' ', '')}.example/" if url is None else url
    return Candidate(org, segment, county, {"099": "Palm Beach County", "011": "Broward County",
                                            "086": "Miami-Dade County"}.get(county, "Other County"),
                     pop, urls=[(host, "Wikidata P856")] if host else [],
                     data_source="Census V2025", match=[core],
                     kind_words=("city", "town", "fl") if segment == "City" else (), **kw)


def good_pages(url):
    """Every page names a city by its host (fake)."""
    name = url.split("//")[1].split(".")[0]
    return FetchedPage(url, title=f"City of {name} FL", status=200,
                       html=f"<title>City of {name} FL</title>")


def named(org_core_by_host):
    def fetch(url):
        host = url.split("//")[1].split("/")[0]
        title = org_core_by_host.get(host, "Unrelated Site")
        return FetchedPage(url, title=title, status=200, html=f"<title>{title}</title>")
    return fetch


def quiet(*_):
    pass


# ---- dedup ---------------------------------------------------------------------------

def test_dedup_key_forms():
    assert of.dedup_key("City of Harbor Point") == of.dedup_key("Harbor Point") == \
        of.dedup_key("HARBOR POINT, FL") == "harborpoint"
    assert of.dedup_key("Town of Palm Beach") != of.dedup_key("Palm Beach County")
    assert of.dedup_key("Port St. Lucie") == of.dedup_key("City of Port Saint Lucie")
    assert of.dedup_key("FoundCare, Inc.") == of.dedup_key("Foundcare")


TRACKED_CITIES = [  # already in the tracker, in the forms a person types (synthetic)
    {"org": "City of Harbor Point", "url": "https://www.harbor-point.example", "status": "Drafted"},
    {"org": "Coral Shores", "url": "https://www.coralshoresfl.example/", "status": "Sent"},
    {"org": "City of Mangrove Park", "url": "https://mangroveparkfl.example", "status": "Ready to send"},
    {"org": "Pelican Bay", "url": "", "status": "To research"},
    {"org": "Town of Sandpiper", "url": "https://www.sandpiper.example", "status": "needs_manual"},
]


def test_five_tracked_cities_are_never_added_again():
    cands = [cand("City of Harbor Point", pop=82000, url="https://harbor-point.example/"),
             cand("City of Coral Shores", pop=68000, url="https://www.coralshoresfl.example/"),
             cand("City of Mangrove Park", pop=45000, url="https://mangroveparkfl.example"),
             cand("City of Pelican Bay", pop=43000, url="https://pelicanbayfl.example"),
             cand("Town of Sandpiper", pop=12000, url="https://sandpiper.example"),
             cand("City of Jupiter", pop=62000, url="https://jupiter.fl.us")]
    res = of.find_orgs(TRACKED_CITIES, cands, good_pages, log=quiet)
    assert [f.candidate.org for f in res.found] == ["City of Jupiter"]
    assert res.known == 5


@pytest.mark.parametrize("status", [tr.CLOSED, tr.DO_NOT_CONTACT, tr.TEST, "needs_manual",
                                    "skipped", tr.SENT])
def test_any_status_blocks_re_adding(status):
    rows = [{"org": "City of Jupiter", "url": "https://jupiter.fl.us", "status": status}]
    res = of.find_orgs(rows, [cand("City of Jupiter", url="https://jupiter.fl.us")],
                       good_pages, log=quiet)
    assert res.found == [] and res.known == 1


def test_known_by_domain_with_another_name():
    rows = [{"org": "Jupiter (town hall)", "url": "https://www.jupiter.fl.us/", "status": tr.CLOSED}]
    res = of.find_orgs(rows, [cand("City of Jupiter", url="https://jupiter.fl.us")],
                       good_pages, log=quiet)
    assert res.found == [] and res.known == 1


def test_redirect_onto_a_tracked_site_is_skipped():
    rows = [{"org": "Old name", "url": "https://jupiter.gov", "status": tr.DO_NOT_CONTACT}]

    def fetch(url):
        return FetchedPage(url, final_url="https://jupiter.gov/", title="Town of Jupiter FL",
                           status=200, html="<title>Town of Jupiter FL</title>")

    res = of.find_orgs(rows, [cand("Town of Jupiter", url="https://jupiterfl.org")], fetch,
                       log=quiet)
    assert res.found == [] and res.known == 1


def test_same_domain_twice_in_one_run_is_added_once():
    cands = [cand("City of Jupiter", pop=62000, url="https://jupiter.fl.us"),
             cand("Jupiter", segment="Clinic", pop=None, url="https://jupiter.fl.us/clinic")]
    res = of.find_orgs([], cands, good_pages, log=quiet)
    assert [f.candidate.org for f in res.found] == ["City of Jupiter"]


# ---- priority, region, cap -----------------------------------------------------------

def mixed():
    return [
        cand("Palm Clinic", segment="Clinic", pop=None, url="https://palmclinic.example"),
        cand("Palm Beach County School District", segment="School district", pop=1575726,
             url="https://palmschools.example"),
        cand("Palm Beach County", segment="County", pop=1575726, url="https://pbc.example"),
        cand("City of Tiny", pop=900),
        cand("City of Orlando", county="095", pop=320000),
        cand("City of Hollywood", county="011", pop=155000),
        cand("City of Boca Raton", pop=101000),
        cand("City of Homestead", county="086", pop=82000),
        cand("City of Small Broward", county="011", pop=20000),
    ]


def test_priority_region_first_then_big_cities_then_segments():
    order = [c.org for c in of.ordered(mixed(), "south-fl")]
    assert order == ["City of Hollywood", "City of Boca Raton", "City of Homestead",
                     "City of Small Broward", "City of Tiny", "Palm Beach County",
                     "Palm Beach County School District", "Palm Clinic", "City of Orlando"]


def test_statewide_and_south_only_regions():
    assert [c.org for c in of.ordered(mixed(), "statewide")][:2] == ["City of Orlando",
                                                                    "City of Hollywood"]
    assert "City of Orlando" not in [c.org for c in of.ordered(mixed(), "south-fl-only")]


def test_daily_cap_counts_added_rows_only():
    cands = [cand(f"City of C{i}", pop=100000 - i) for i in range(15)]
    cands[0].urls = []  # no URL: needs_manual, not counted in the cap
    res = of.find_orgs([], cands, good_pages, of.OrgFinderConfig(daily=10), log=quiet)
    assert len(res.added) == 10 and len(res.manual) == 1
    assert res.stopped == "OSIVEX_ORG_FINDER_DAILY=10 reached"


def test_check_limit_bounds_failing_runs():
    cands = [cand(f"City of C{i}", pop=100000 - i) for i in range(50)]
    res = of.find_orgs([], cands, named({}), of.OrgFinderConfig(daily=10, max_checks=30),
                       log=quiet)
    assert (len(res.added), len(res.manual)) == (0, 30)
    assert res.stopped == "OSIVEX_ORG_FINDER_MAX_CHECKS=30 reached"


def test_config_from_env():
    logs = []
    c = of.OrgFinderConfig.from_env({"OSIVEX_ORG_FINDER_DAILY": "5",
                                     "OSIVEX_ORG_FINDER_MAX_CHECKS": "x",
                                     "OSIVEX_ORG_REGION": "Statewide"}, log=logs.append)
    assert (c.daily, c.max_checks, c.region) == (5, 30, "statewide")
    assert "OSIVEX_ORG_FINDER_MAX_CHECKS" in logs[0]
    assert of.OrgFinderConfig.from_env({"OSIVEX_ORG_REGION": "mars"}, log=logs.append).region \
        == "south-fl"


# ---- tracker rows --------------------------------------------------------------------

def test_rows_and_events_in_the_tracker():
    html = ('<title>City of Jupiter FL</title><a href="/DocumentCenter/View/3">x</a>'
            '<script src="https://cdn.userway.org/widget.js"></script>')
    cands = [cand("City of Jupiter", pop=62000, url="https://jupiter.fl.us"),
             cand("Town of Nowhere", pop=3000, url="")]
    res = of.find_orgs([], cands, lambda u: FetchedPage(u, title="City of Jupiter FL",
                                                         status=200, html=html), log=quiet)
    store = tr.MemoryStore(now=lambda: NOW)
    t = tr.Tracker(store, log=quiet)
    of.record(t, res, TODAY, NOW)
    t.flush()
    rows = {r["org"]: r for r in store.rows}
    j = rows["City of Jupiter"]
    assert (j["status"], j["url"], j["track"], j["segment"], j["population"], j["employees"]) \
        == ("To research", "https://jupiter.fl.us", "Direct", "City", "50k+", "")
    assert (j["cms"], j["overlay"], j["notes"], j["verified"]) == \
        ("CivicPlus", "UserWay", "check mega-menu keyboard", TODAY)
    assert j["source"] == "Census V2025; URL: Wikidata P856"
    n = rows["Town of Nowhere"]
    assert (n["status"], n["url"], n["reason"], n["verified"]) == \
        ("needs_manual", "", "no_url_in_source", "")
    assert [e["event"] for e in store.events] == ["org_added", "org_needs_manual"]
    assert "cms CivicPlus" in store.events[0]["details"]

    # the next run sees both rows and adds nothing
    again = of.find_orgs(store.rows, cands, good_pages, log=quiet)
    assert again.found == [] and again.known == 2


def test_clinic_row_has_no_population_or_employees():
    c = Candidate("Foundcare", "Clinic", "099", "Palm Beach County", None,
                  urls=[("https://www.foundcare.org/", "HRSA")], match=["foundcare"],
                  data_source="HRSA health center (9 sites)")
    res = of.find_orgs([], [c], named({"www.foundcare.org": "FoundCare"}), log=quiet)
    row = res.found[0].row(TODAY)
    assert (row["segment"], row["population"], row.get("employees")) == ("Clinic", None, None)
    assert row["source"] == "HRSA health center (9 sites); URL: HRSA"


def test_csv_lines_have_no_private_keys():
    html = '<title>City of Jupiter FL</title><a href="/DocumentCenter/View/3">x</a>'
    res = of.find_orgs([], [cand("City of Jupiter", url="https://jupiter.fl.us")],
                       lambda u: FetchedPage(u, title="City of Jupiter FL", status=200,
                                             html=html), log=quiet)
    line = of.csv_lines(res, TODAY)[0]
    assert "_new_row_notes" not in line and line["cms"] == "CivicPlus"
    assert line["notes"] == "check mega-menu keyboard" and list(line) == of.CSV_COLUMNS
