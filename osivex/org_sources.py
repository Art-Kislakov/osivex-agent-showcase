"""Where new Florida organizations come from (Stage 6, org finder).

Only authoritative public data, never guessed (DECISIONS.md, Stage 6):

    cities, counties     US Census Bureau, Vintage 2025 population estimates
                         (SUB-EST2025): names, population, the county of each city
    school districts     NCES Common Core of Data, LEA directory 2024-25 (WEBSITE)
    clinics              HRSA Health Center Service Delivery and Look-Alike Sites (Site
                         Web Address)
    city / county sites  the .gov registry (CISA, cisagov/dotgov-data): the domain and
                         the organization that registered it
                         Wikidata P856 "official website" (CC0): a CANDIDATE only

Every file is US federal data in the public domain (17 U.S.C. 105) or CC0, so a small
Florida extract is kept in the repo (data/fl/, SOURCES.md there) and refreshed with
`python run.py --refresh-sources`. The .gov registry changes daily: it is fetched at
run time, with the copy in data/fl/ as the fallback.

No URL is ever made up here: a candidate URL is one a source published for that
organization, and osivex/org_verify.py accepts it only after the page loads and names
the organization.

Parsers and `build_candidates` are pure (text in, data out) so tests need no network.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

STATE_FIPS = "12"  # Florida
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "fl"

CENSUS_URL = ("https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/cities/"
              "totals/sub-est2025.csv")
DOTGOV_URL = "https://raw.githubusercontent.com/cisagov/dotgov-data/main/current-full.csv"
NCES_URL = "https://nces.ed.gov/ccd/Data/zip/ccd_lea_029_2425_w_1a_073025.zip"
HRSA_URL = ("https://data.hrsa.gov/DataDownload/DD_Files/"
            "Health_Center_Service_Delivery_and_LookAlike_Sites.csv")
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
# Two small queries by FIPS code (a recursive "located in Florida" query times out).
WIKIDATA_QUERIES = {
    "county": 'SELECT ?item ?code ?site WHERE { ?item wdt:P882 ?code . '
              'FILTER(STRSTARTS(?code, "12")) ?item wdt:P856 ?site . }',
    "place": 'SELECT ?item ?code ?site WHERE { ?item wdt:P774 ?code . '
             'FILTER(STRSTARTS(?code, "12-")) ?item wdt:P856 ?site . }',
}

# Labels written to the tracker's `source` column: where the URL came from.
SRC_DOTGOV = ".gov registry"
SRC_WIKIDATA = "Wikidata P856"
SRC_NCES = "NCES CCD"
SRC_HRSA = "HRSA"
SRC_CENSUS = "Census V2025"

FILES = {"cities": "cities.csv", "counties": "counties.csv",
         "school_districts": "school_districts.csv", "health_centers": "health_centers.csv",
         "wikidata": "wikidata_sites.csv", "dotgov": "dotgov_fl.csv"}
COLUMNS = {
    "cities": ["place", "name", "county", "population"],
    "counties": ["county", "name", "population"],
    "school_districts": ["leaid", "name", "county", "website"],
    "health_centers": ["name", "city", "county", "website", "sites"],
    "wikidata": ["kind", "code", "item", "site"],
    "dotgov": ["domain", "type", "org", "city"],
}

SEGMENT_ORDER = ("City", "County", "School district", "Clinic")


# ---- names --------------------------------------------------------------------------

def words(text: str | None) -> str:
    """Lowercase words separated by single spaces: '&' -> 'and', 'St.' -> 'saint',
    'Ft.' -> 'fort', punctuation (incl. '-') -> space. Used for every name comparison."""
    s = (text or "").lower().replace("&", " and ").replace("’", "'").replace("'", "")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\bst\b", "saint", s)
    s = re.sub(r"\bft\b", "fort", s)
    return " ".join(s.split())


CITY_TYPE_WORDS = {"city", "town", "village"}
_DROP_CITY = CITY_TYPE_WORDS | {"of", "the", "fl", "florida"}
_DROP_COUNTY = {"county", "board", "of", "commissioners", "commission", "bocc",
                "government", "the", "fl", "florida"}


def city_core(name: str) -> str:
    """'Boca Raton city' / 'City of Boca Raton' -> 'boca raton'."""
    return " ".join(w for w in words(name).split() if w not in _DROP_CITY)


def county_core(name: str) -> str:
    """'Palm Beach County' / 'Palm Beach County Board of County Commissioners' ->
    'palm beach'."""
    return " ".join(w for w in words(name).split() if w not in _DROP_COUNTY)


def census_city_name(name: str) -> tuple[str, str]:
    """Census 'Boca Raton city' -> ('City of Boca Raton', 'City'). Census writes the
    kind (city, town, village) last, in lowercase."""
    parts = name.rsplit(" ", 1)
    if len(parts) == 2 and parts[1] in CITY_TYPE_WORDS:
        return f"{parts[1].capitalize()} of {parts[0]}", parts[1].capitalize()
    return name, "City"


def tidy_title(name: str) -> str:
    """'PALM BEACH' -> 'Palm Beach', 'ST. JOHNS' -> 'St. Johns'; 'DeSoto' kept as is."""
    if name.upper() != name:
        return name.strip()
    out = []
    for w in name.strip().split():
        out.append("-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")))
    return " ".join(out)


def host(url: str | None) -> str:
    """Host without 'www.' ('' for no URL); accepts a bare 'www.x.org'."""
    u = (url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    try:
        h = (urlparse(u).hostname or "").lower()
    except ValueError:
        return ""
    if "." not in h or not re.fullmatch(r"[a-z0-9.-]+", h):
        return ""  # 'unkn', 'n/a', junk typed into a source field
    return h[4:] if h.startswith("www.") else h


def full_url(url: str, root_only: bool = False) -> str:
    """'www.x.org/a' -> 'https://www.x.org/a' (or the site root with root_only)."""
    u = url.strip()
    if "://" not in u:
        u = "https://" + u
    p = urlparse(u)
    if root_only:
        return f"{p.scheme.lower()}://{(p.hostname or '').lower()}/"
    return u


# ---- parsers (pure) ----------------------------------------------------------------

def _rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))


def _int(v) -> int | None:
    try:
        return int(str(v).strip())
    except ValueError:
        return None


def parse_census(text: str) -> tuple[list[dict], list[dict]]:
    """(cities, counties) of Florida from SUB-EST2025. A city's county is the county
    holding most of its people (SUMLEV 157 parts); population is the newest year."""
    rows = [r for r in _rows(text) if r.get("STATE") == STATE_FIPS]
    pop_col = sorted(c for c in (rows[0] if rows else {}) if c.startswith("POPESTIMATE")
                     and c[-4:].isdigit())[-1:] or ["POPESTIMATE2025"]
    pop_col = pop_col[0]
    parts: dict[str, list[tuple[int, str]]] = {}
    for r in rows:
        if r.get("SUMLEV") == "157":
            parts.setdefault(r["PLACE"], []).append((_int(r.get(pop_col)) or 0, r["COUNTY"]))
    cities = []
    for r in rows:
        if r.get("SUMLEV") == "162" and r.get("FUNCSTAT", "A") == "A":
            county = max(parts.get(r["PLACE"], [(0, "")]))[1]
            cities.append({"place": r["PLACE"], "name": r["NAME"], "county": county,
                           "population": str(_int(r.get(pop_col)) or "")})
    counties = [{"county": r["COUNTY"], "name": r["NAME"],
                 "population": str(_int(r.get(pop_col)) or "")}
                for r in rows if r.get("SUMLEV") == "050"]
    return cities, counties


DOTGOV_TYPES = {"City", "County", "School district"}


def parse_dotgov(text: str) -> list[dict]:
    """Florida rows of the .gov registry: domain, type, registrant organization."""
    out = []
    for r in _rows(text):
        if (r.get("State") or "").strip() == "FL" and r.get("Domain type") in DOTGOV_TYPES:
            out.append({"domain": r["Domain name"].strip().lower(), "type": r["Domain type"],
                        "org": (r.get("Organization name") or "").strip(),
                        "city": (r.get("City") or "").strip()})
    return out


def parse_wikidata(text: str, kind: str) -> list[dict]:
    """SPARQL CSV (item, code, site) -> rows keyed by the Census code: county '099',
    place '07300' (Wikidata writes '12099' and '12-07300')."""
    out = []
    for r in _rows(text):
        code = (r.get("code") or "").strip()
        code = code[3:] if code.startswith("12-") else code[2:] if code.startswith("12") else ""
        if code and (r.get("site") or "").strip():
            out.append({"kind": kind, "code": code,
                        "item": (r.get("item") or "").rsplit("/", 1)[-1],
                        "site": r["site"].strip()})
    return out


def parse_nces(text: str, counties: list[dict]) -> list[dict]:
    """Florida's regular school districts (LEA_TYPE 1: one per county) with the
    website NCES publishes. Charter, lab and state-run agencies are left out."""
    by_core = {county_core(c["name"]): c["county"] for c in counties}
    out = []
    for r in _rows(text):
        if r.get("ST") != "FL" or str(r.get("LEA_TYPE")).strip() != "1":
            continue
        if (r.get("SY_STATUS_TEXT") or "").strip().lower() == "closed":
            continue
        out.append({"leaid": r["LEAID"], "name": r["LEA_NAME"].strip(),
                    "county": by_core.get(county_core(r["LEA_NAME"]), ""),
                    "website": (r.get("WEBSITE") or "").strip()})
    return out


def parse_hrsa(text: str) -> list[dict]:
    """One row per Florida health center organization (HRSA lists service sites).
    Website: up to three site roots its sites publish, most used first. County: the county of
    the sites in the organization's own city, else of most sites."""
    orgs: dict[str, list[dict]] = {}
    for r in _rows(text):
        if (r.get("Site State Abbreviation") or "").strip() != "FL":
            continue
        if (r.get("Site Status Description") or "Active").strip().lower() != "active":
            continue
        orgs.setdefault((r.get("Health Center Name") or "").strip(), []).append(r)
    out = []
    for name, sites in sorted(orgs.items()):
        if not name:
            continue
        city = (sites[0].get("Health Center Organization City") or "").strip()
        fips = [(s.get("State and County Federal Information Processing Standard Code")
                 or "").strip()[-3:] for s in sites
                if (s.get("Site City") or "").strip().lower() == city.lower()] or \
               [(s.get("State and County Federal Information Processing Standard Code")
                 or "").strip()[-3:] for s in sites]
        fips = [f for f in fips if f]
        webs = [s.get("Site Web Address", "").strip() for s in sites
                if s.get("Site Web Address", "").strip()]
        hosts = Counter(host(w) for w in webs if host(w))
        # Up to three site roots, most used first (some sites list the host building's
        # site, e.g. a county health department): verification picks the right one.
        website = " ".join(full_url(next(w for w in webs if host(w) == h), root_only=True)
                           for h, _ in hosts.most_common(3))
        out.append({"name": name, "city": city,
                    "county": Counter(fips).most_common(1)[0][0] if fips else "",
                    "website": website, "sites": str(len(sites))})
    return out


# ---- candidates ----------------------------------------------------------------------

@dataclass
class Candidate:
    """One organization the finder may add. `urls` are (url, source label) pairs in
    the order they are tried; only sources' URLs, never a constructed one."""
    org: str
    segment: str
    county: str  # 3-digit county FIPS ('' if unknown)
    county_name: str
    population: int | None
    urls: list[tuple[str, str]] = field(default_factory=list)
    data_source: str = ""
    match: list[str] = field(default_factory=list)  # name phrases the page must show
    kind_words: tuple[str, ...] = ()  # one must be on the page too (cities)
    registry_hosts: set[str] = field(default_factory=set)  # .gov domains of this org
    required_word: str = ""  # e.g. "school" for a school district
    # Longer names that contain `match` but are another organization ('west palm beach',
    # 'palm beach county' for the Town of Palm Beach): ignored on the page.
    exclude: list[str] = field(default_factory=list)

    @property
    def population_bucket(self) -> str | None:
        if self.population is None or self.segment == "Clinic":
            return None
        return "50k+" if self.population >= 50_000 else "under-50k"


def _add_url(c: Candidate, url: str, label: str, root_only: bool = False) -> None:
    if not url.strip():
        return
    u = full_url(url, root_only=root_only)
    if host(u) and host(u) not in {host(x) for x, _ in c.urls}:
        c.urls.append((u, label))


def build_candidates(data: dict[str, list[dict]]) -> list[Candidate]:
    """Every candidate from the snapshot (`load_snapshot`) plus the .gov registry."""
    counties = {c["county"]: c for c in data.get("counties", [])}
    wiki = {(w["kind"], w["code"]): [] for w in data.get("wikidata", [])}
    for w in data.get("wikidata", []):
        wiki[(w["kind"], w["code"])].append(w["site"])
    gov_city: dict[str, list[str]] = {}
    gov_county: dict[str, list[str]] = {}
    for g in data.get("dotgov", []):
        if g["type"] == "City":
            gov_city.setdefault(city_core(g["org"]), []).append(g["domain"])
        elif g["type"] == "County":
            gov_county.setdefault(county_core(g["org"]), []).append(g["domain"])

    def county_name(code: str) -> str:
        return (counties.get(code) or {}).get("name", "")

    out: list[Candidate] = []
    others = sorted({city_core(r["name"]) for r in data.get("cities", [])}
                    | {f"{county_core(c['name'])} county" for c in counties.values()})

    def longer(core: str) -> list[str]:
        return [o for o in others if o != core and f" {core} " in f" {o} "]

    for r in data.get("cities", []):
        org, _kind = census_city_name(r["name"])
        core = city_core(r["name"])
        c = Candidate(org, "City", r["county"], county_name(r["county"]),
                      _int(r["population"]), data_source=f"{SRC_CENSUS} place 12{r['place']}",
                      match=[core], kind_words=("city", "town", "village", "fl", "florida"),
                      registry_hosts=set(gov_city.get(core, [])), exclude=longer(core))
        for d in sorted(gov_city.get(core, []), key=lambda d: (core.replace(" ", "") not in d, d)):
            _add_url(c, "https://" + d, SRC_DOTGOV)
        for s in sorted(wiki.get(("place", r["place"]), [])):
            _add_url(c, s, SRC_WIKIDATA)
        out.append(c)
    for code, r in sorted(counties.items()):
        core = county_core(r["name"])
        c = Candidate(r["name"], "County", code, r["name"], _int(r["population"]),
                      data_source=f"{SRC_CENSUS} county 12{code}", match=[f"{core} county"],
                      registry_hosts=set(gov_county.get(core, [])))
        for d in sorted(gov_county.get(core, []), key=lambda d: (core.replace(" ", "") not in d, d)):
            _add_url(c, "https://" + d, SRC_DOTGOV)
        for s in sorted(wiki.get(("county", code), [])):
            _add_url(c, s, SRC_WIKIDATA)
        out.append(c)
    for r in data.get("school_districts", []):
        cn = county_name(r["county"])
        core = county_core(cn) if cn else words(r["name"])
        label = f"{cn} School District" if cn else f"{tidy_title(r['name'])} School District"
        pop = _int((counties.get(r["county"]) or {}).get("population", ""))
        c = Candidate(label, "School district", r["county"], cn, pop,
                      data_source=f"{SRC_NCES} LEA {r['leaid']}", match=[core],
                      required_word="school")
        _add_url(c, r["website"], SRC_NCES)
        out.append(c)
    for r in data.get("health_centers", []):
        c = Candidate(tidy_title(r["name"]), "Clinic", r["county"], county_name(r["county"]),
                      None, data_source=f"{SRC_HRSA} health center ({r['sites']} sites)",
                      match=[clinic_core(r["name"])])
        for u in r["website"].split():
            _add_url(c, u, SRC_HRSA, root_only=True)
        out.append(c)
    return out


_DROP_CLINIC = {"inc", "incorporated", "corp", "corporation", "llc", "the", "co"}


def clinic_core(name: str) -> str:
    """'FOUNDCARE, INC.' -> 'foundcare'."""
    return " ".join(w for w in words(name).split() if w not in _DROP_CLINIC)


# ---- snapshot on disk ----------------------------------------------------------------

def load_snapshot(data_dir: Path = DATA_DIR) -> dict[str, list[dict]]:
    """The Florida extract in data/fl/. A missing file is an error: the snapshot is
    committed, so a missing one means a broken checkout."""
    out = {}
    for key, name in FILES.items():
        p = data_dir / name
        if not p.exists():
            raise FileNotFoundError(f"{p} is missing (run `python run.py --refresh-sources`)")
        out[key] = _rows(p.read_text(encoding="utf-8"))
    return out


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


Fetch = Callable[[str], bytes]
UA = "OSIVEX-org-finder (+https://osivex.com/audits)"  # honest: who we are, no browser disguise


def http_get(url: str, timeout: float = 120) -> bytes:
    """Plain download for the source files (no browser needed). `requests` carries its
    own CA bundle, so it works on a bare macOS Python too."""
    import requests
    r = requests.get(url, headers={"User-Agent": UA, "Accept": "text/csv, */*"},
                     timeout=timeout)
    r.raise_for_status()
    return r.content


def live_dotgov(fetch: Fetch, data_dir: Path = DATA_DIR,
                log: Callable[[str], None] = print) -> list[dict]:
    """The .gov registry fetched now; on any failure the copy in data/fl/ (one line in
    the log). The registry is the only source fetched at run time."""
    try:
        rows = parse_dotgov(fetch(DOTGOV_URL).decode("utf-8", "replace"))
        if not rows:
            raise ValueError("no Florida rows (format changed?)")
        return rows
    except Exception as e:  # noqa: BLE001 - the committed copy is good enough
        log(f"  .gov registry not fetched ({str(e)[:120]}); using the copy in data/fl/")
        return _rows((data_dir / FILES["dotgov"]).read_text(encoding="utf-8"))


def refresh(fetch: Fetch, data_dir: Path = DATA_DIR, today: str = "",
            log: Callable[[str], None] = print) -> dict[str, int]:
    """Download every source and rewrite data/fl/ (+ SOURCES.md). Returns row counts.
    Nothing is written unless every source downloaded and parsed."""
    import zipfile
    from urllib.parse import urlencode

    log("Census ...")
    cities, counties = parse_census(fetch(CENSUS_URL).decode("latin-1"))
    log(".gov registry ...")
    dotgov = parse_dotgov(fetch(DOTGOV_URL).decode("utf-8", "replace"))
    log("NCES ...")
    with zipfile.ZipFile(io.BytesIO(fetch(NCES_URL))) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        lea_text = z.read(name).decode("latin-1")
    districts = parse_nces(lea_text, counties)
    log("HRSA ...")
    clinics = parse_hrsa(fetch(HRSA_URL).decode("utf-8-sig", "replace"))
    log("Wikidata ...")
    wiki = []
    for kind, q in WIKIDATA_QUERIES.items():
        url = f"{WIKIDATA_SPARQL}?{urlencode({'query': q})}"
        wiki += parse_wikidata(fetch(url).decode("utf-8"), kind)
    data = {"cities": cities, "counties": counties, "school_districts": districts,
            "health_centers": clinics, "wikidata": wiki, "dotgov": dotgov}
    for key, rows in data.items():
        if not rows:
            raise ValueError(f"{key}: no rows parsed; data/fl/ left unchanged")
    for key, rows in data.items():
        key_col = COLUMNS[key][0]
        rows = sorted(rows, key=lambda r: (r.get(key_col, ""), r.get("code", ""),
                                           r.get("site", ""), r.get("domain", "")))
        write_csv(data_dir / FILES[key], COLUMNS[key], rows)
    (data_dir / "SOURCES.md").write_text(sources_md(today, {k: len(v) for k, v in data.items()}),
                                         encoding="utf-8")
    return {k: len(v) for k, v in data.items()}


def sources_md(today: str, counts: dict[str, int]) -> str:
    return f"""# Florida source data (Stage 6, org finder)

Small Florida extracts of public data, refreshed with `python run.py --refresh-sources`
(last refresh: {today or "unknown"}). Do not edit by hand: the next refresh overwrites them.

| File | Rows | Source | Terms |
|---|---|---|---|
| cities.csv | {counts.get("cities", "")} | US Census Bureau, Vintage 2025 population estimates, SUB-EST2025 ({CENSUS_URL}) | US government work, public domain (17 U.S.C. 105) |
| counties.csv | {counts.get("counties", "")} | same file (SUMLEV 050) | public domain |
| school_districts.csv | {counts.get("school_districts", "")} | NCES Common Core of Data, LEA directory 2024-25 ({NCES_URL}); regular districts only | public domain |
| health_centers.csv | {counts.get("health_centers", "")} | HRSA, Health Center Service Delivery and Look-Alike Sites ({HRSA_URL}); one row per organization | public domain (federal data, no usage limits stated) |
| dotgov_fl.csv | {counts.get("dotgov", "")} | CISA .gov registry ({DOTGOV_URL}); fallback copy, the run fetches it live | public domain |
| wikidata_sites.csv | {counts.get("wikidata", "")} | Wikidata P856 "official website" by FIPS code (P882 county, P774 place), {WIKIDATA_SPARQL} | CC0 |

Wikidata is community-edited: its URL is only a candidate. Every URL, from any source,
is accepted only after the page loads and names the organization (osivex/org_verify.py).
A school district's population is its county's (Florida districts are county-wide).
Clinics have no employee count in any source, so `employees` stays empty.
"""
