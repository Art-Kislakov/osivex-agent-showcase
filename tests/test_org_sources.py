"""Org finder sources: parsers and candidates from fixture files. No network."""
from pathlib import Path

import pytest

from osivex import org_sources as src

FIX = Path(__file__).parent / "fixtures" / "orgs"


def text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture
def data():
    cities, counties = src.parse_census(text("census.csv"))
    return {"cities": cities, "counties": counties,
            "school_districts": src.parse_nces(text("nces.csv"), counties),
            "health_centers": src.parse_hrsa(text("hrsa.csv")),
            "wikidata": src.parse_wikidata(text("wikidata_place.csv"), "place")
            + src.parse_wikidata(text("wikidata_county.csv"), "county"),
            "dotgov": src.parse_dotgov(text("dotgov.csv"))}


def by_org(cands):
    return {c.org: c for c in cands}


# ---- names ---------------------------------------------------------------------------

def test_words_normalizes_saint_fort_and_punctuation():
    assert src.words("Port St. Lucie") == src.words("Port Saint Lucie") == "port saint lucie"
    assert src.words("Ft. Lauderdale") == "fort lauderdale"
    assert src.words("Miami-Dade County") == "miami dade county"
    assert src.words("Broward Community & Family") == "broward community and family"


def test_census_names_become_tracker_names():
    assert src.census_city_name("Boca Raton city") == ("City of Boca Raton", "City")
    assert src.census_city_name("Palm Beach town") == ("Town of Palm Beach", "Town")
    assert src.census_city_name("Miami Shores village") == ("Village of Miami Shores", "Village")
    assert src.tidy_title("ST. JOHNS") == "St. Johns"
    assert src.tidy_title("MIAMI-DADE") == "Miami-Dade"


def test_host_ignores_www_scheme_and_junk():
    assert src.host("https://www.Harbor-Point.example/") == "harbor-point.example"
    assert src.host("WWW.X.ORG/a?b=1") == "x.org"
    assert src.host("unkn") == src.host("n/a") == src.host("") == ""


# ---- parsers -------------------------------------------------------------------------

def test_census_florida_cities_with_county_and_population():
    cities, counties = src.parse_census(text("census.csv"))
    names = {c["name"]: c for c in cities}
    assert "Atlanta city" not in names  # Georgia
    assert names["Boca Raton city"] == {"place": "07300", "name": "Boca Raton city",
                                        "county": "099", "population": "101000"}
    assert names["Split city"]["county"] == "011"  # the county with most of its people
    assert {c["name"] for c in counties} == {"Palm Beach County", "Broward County",
                                            "Orange County"}


def test_dotgov_keeps_florida_city_county_school_rows():
    rows = src.parse_dotgov(text("dotgov.csv"))
    assert {r["domain"] for r in rows} == {"bocaraton-fl.gov", "bocapd.gov", "pbc.gov",
                                           "pbso.gov", "orlando.gov"}


def test_wikidata_codes_match_census_codes():
    rows = src.parse_wikidata(text("wikidata_place.csv"), "place")
    assert rows[0] == {"kind": "place", "code": "32000", "item": "Q1",
                       "site": "http://www.hollywoodfl.org"}
    assert src.parse_wikidata(text("wikidata_county.csv"), "county")[0]["code"] == "011"


def test_nces_regular_open_florida_districts_only():
    _, counties = src.parse_census(text("census.csv"))
    rows = src.parse_nces(text("nces.csv"), counties)
    assert [(r["name"], r["county"]) for r in rows] == [("PALM BEACH", "099"),
                                                        ("BROWARD", "011")]


def test_hrsa_one_row_per_organization_with_site_roots():
    rows = {r["name"]: r for r in src.parse_hrsa(text("hrsa.csv"))}
    assert set(rows) == {"SUNCOAST CARE, INC.", "COMMUNITY HEALTH CENTERS INC"}  # FL only
    s = rows["SUNCOAST CARE, INC."]
    assert s["county"] == "099" and s["sites"] == "4"  # the inactive site is left out
    assert s["website"].split() == ["https://www.suncoastcare.example/",
                                    "http://palmbeach.floridahealth.gov/"]
    assert rows["COMMUNITY HEALTH CENTERS INC"]["website"] == ""


# ---- candidates ----------------------------------------------------------------------

def test_city_urls_come_from_the_registry_first_then_wikidata(data):
    c = by_org(src.build_candidates(data))
    boca = c["City of Boca Raton"]
    assert boca.urls == [("https://bocaraton-fl.gov", ".gov registry"),
                         ("https://www.myboca.us/", "Wikidata P856")]
    assert boca.registry_hosts == {"bocaraton-fl.gov"}  # not the police department
    assert (boca.segment, boca.population, boca.population_bucket, boca.county_name) == \
        ("City", 101000, "50k+", "Palm Beach County")
    assert c["Town of Palm Beach"].population_bucket == "under-50k"
    assert c["Town of Palm Beach"].urls == []  # no source has a URL: never guessed
    assert c["Town of Palm Beach"].exclude == ["palm beach county"]
    assert c["City of Hollywood"].urls == [("http://www.hollywoodfl.org", "Wikidata P856")]


def test_county_urls_skip_the_sheriff(data):
    c = by_org(src.build_candidates(data))
    assert c["Palm Beach County"].urls == [("https://pbc.gov", ".gov registry")]
    assert c["Palm Beach County"].match == ["palm beach county"]
    assert c["Broward County"].urls == [("https://www.broward.org/", "Wikidata P856")]


def test_school_district_takes_county_population(data):
    c = by_org(src.build_candidates(data))
    sd = c["Palm Beach County School District"]
    assert (sd.segment, sd.population_bucket, sd.required_word) == \
        ("School district", "50k+", "school")
    assert sd.urls == [("http://www.palmbeachschools.org", "NCES CCD")]


def test_clinic_has_no_population_and_no_employees(data):
    c = by_org(src.build_candidates(data))
    cl = c["Suncoast Care, Inc."]
    assert (cl.segment, cl.population, cl.population_bucket) == ("Clinic", None, None)
    assert cl.match == ["suncoast care"]
    assert [h for h, _ in cl.urls] == ["https://www.suncoastcare.example/",
                                       "http://palmbeach.floridahealth.gov/"]


# ---- snapshot ------------------------------------------------------------------------

def test_committed_snapshot_loads_and_builds():
    data = src.load_snapshot()
    cands = src.build_candidates(data)
    segs = {c.segment for c in cands}
    assert segs == {"City", "County", "School district", "Clinic"}
    assert len([c for c in cands if c.segment == "County"]) == 67
    assert all(c.county for c in cands if c.segment in ("City", "School district"))


def test_missing_snapshot_file_is_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="refresh-sources"):
        src.load_snapshot(tmp_path)


def test_live_dotgov_falls_back_to_the_copy(tmp_path):
    src.write_csv(tmp_path / src.FILES["dotgov"], src.COLUMNS["dotgov"],
                  [{"domain": "x.gov", "type": "City", "org": "City of X", "city": "X"}])
    logs = []

    def down(url):
        raise OSError("network down")

    rows = src.live_dotgov(down, tmp_path, log=logs.append)
    assert rows[0]["domain"] == "x.gov" and "copy in data/fl" in logs[0]
    live = src.live_dotgov(lambda u: text("dotgov.csv").encode(), tmp_path, log=logs.append)
    assert len(live) == 5


def test_refresh_writes_every_file_or_nothing(tmp_path):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("lea.csv", text("nces.csv"))
    files = {src.CENSUS_URL: text("census.csv").encode(),
             src.DOTGOV_URL: text("dotgov.csv").encode(), src.NCES_URL: buf.getvalue(),
             src.HRSA_URL: (FIX / "hrsa.csv").read_bytes()}

    def fetch(url):
        if url.startswith(src.WIKIDATA_SPARQL):
            return text("wikidata_county.csv" if "P882" in url else
                        "wikidata_place.csv").encode()
        return files[url]

    counts = src.refresh(fetch, tmp_path, today="2026-12-14", log=lambda *_: None)
    assert counts == {"cities": 6, "counties": 3, "school_districts": 2, "health_centers": 2,
                      "wikidata": 4, "dotgov": 5}
    assert "2026-12-14" in (tmp_path / "SOURCES.md").read_text()
    loaded = src.load_snapshot(tmp_path)
    assert len(src.build_candidates(loaded)) == 6 + 3 + 2 + 2

    empty = tmp_path / "empty"
    files[src.HRSA_URL] = b"Health Center Name\n"
    with pytest.raises(ValueError, match="health_centers"):
        src.refresh(fetch, empty, log=lambda *_: None)
    assert not empty.exists()
