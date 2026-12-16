"""Org finder verification, platform and overlay detection. Fake pages, no browser."""
from osivex import org_verify as ov
from osivex.contacts import FetchedPage
from osivex.org_sources import Candidate


def city(**kw):
    base = dict(org="City of Boca Raton", segment="City", county="099",
                county_name="Palm Beach County", population=101000,
                urls=[("https://bocaraton-fl.gov", ".gov registry")],
                data_source="Census V2025 place 1207300", match=["boca raton"],
                kind_words=("city", "town", "village", "fl", "florida"),
                registry_hosts={"bocaraton-fl.gov"})
    return Candidate(**{**base, **kw})


def page(url="https://bocaraton-fl.gov", title="Boca Raton, FL | Official Website", html="",
         **kw):
    return FetchedPage(url, title=title, status=200, html=html or f"<title>{title}</title>",
                       **kw)


def pages(mapping):
    return lambda url: mapping[url]


# ---- identity ------------------------------------------------------------------------

def test_identity_reads_title_meta_h1_header_and_logo_alt():
    html = """<html><head><title>Home</title>
      <meta property="og:site_name" content="Town of Sandpiper"></head><body>
      <header><img src="/x.png" alt="Seal of Somewhere"><span>Welcome</span></header>
      <h1>Parks &amp; Recreation</h1><img class="site-logo" alt="Sandpiper Logo">
      <p>Boca Raton is our neighbor</p></body></html>"""
    ident = ov.identity_text("Home", html)
    for phrase in ("town of sandpiper", "seal of somewhere", "welcome", "parks and recreation",
                   "sandpiper logo"):
        assert phrase in ident
    assert "neighbor" not in ident  # body text is not identity


# ---- verification --------------------------------------------------------------------

def test_city_page_with_its_name_is_accepted():
    v = ov.verify(city(), pages({"https://bocaraton-fl.gov": page()}))
    assert (v.ok, v.url, v.source, v.reason) == (True, "https://bocaraton-fl.gov",
                                                 ".gov registry", "")


def test_wrong_page_goes_to_manual_review():
    p = page(title="Welcome to Coral Shores", html="<title>Welcome to Coral Shores</title>")
    v = ov.verify(city(), pages({"https://bocaraton-fl.gov": p}))
    assert not v.ok and v.reason.startswith("bocaraton-fl.gov: name_not_on_page")
    assert v.url == "https://bocaraton-fl.gov"  # the source URL, kept for Art to check


def test_city_name_without_a_type_word_needs_the_registry_domain():
    c = city(urls=[("https://www.myboca.us/", "Wikidata P856")])
    bare = page("https://www.myboca.us/", title="Boca Raton", html="<title>Boca Raton</title>")
    assert not ov.verify(c, pages({"https://www.myboca.us/": bare})).ok
    ok = page("https://www.myboca.us/", title="City of Boca Raton")
    assert ov.verify(c, pages({"https://www.myboca.us/": ok})).ok
    gov = page(title="Boca Raton", html="<title>Boca Raton</title>")  # its .gov domain
    assert ov.verify(city(), pages({"https://bocaraton-fl.gov": gov})).ok


def test_another_city_containing_the_name_does_not_count():
    c = city(org="Town of Palm Beach", match=["palm beach"], registry_hosts=set(),
             urls=[("https://wpb.example", "Wikidata P856")],
             exclude=["north palm beach", "palm beach county", "west palm beach"])
    for title in ("City of West Palm Beach", "West Palm Beach, FL", "Palm Beach County, FL"):
        p = page("https://wpb.example", title=title)
        assert not ov.verify(c, pages({"https://wpb.example": p})).ok, title
    p = page("https://wpb.example", title="Town of Palm Beach | Palm Beach County, FL")
    assert ov.verify(c, pages({"https://wpb.example": p})).ok


def test_blocked_page_goes_to_manual_review():
    p = FetchedPage("https://bocaraton-fl.gov", blocked="Cloudflare challenge")
    v = ov.verify(city(), pages({"https://bocaraton-fl.gov": p}))
    assert not v.ok and "blocked: Cloudflare challenge" in v.reason


def test_load_error_and_http_error_go_to_manual_review():
    err = FetchedPage("https://bocaraton-fl.gov", error="net::ERR_NAME_NOT_RESOLVED")
    assert "load_failed: net::ERR_NAME_NOT_RESOLVED" in ov.verify(
        city(), pages({"https://bocaraton-fl.gov": err})).reason
    nf = FetchedPage("https://bocaraton-fl.gov", title="Boca Raton FL", status=404,
                     html="<title>Boca Raton FL</title>")
    assert "load_failed: HTTP 404" in ov.verify(city(), pages({"https://bocaraton-fl.gov": nf})).reason


def test_no_url_in_any_source_is_manual_and_nothing_is_fetched():
    def fetch(url):
        raise AssertionError("no URL may be made up")
    v = ov.verify(city(urls=[]), fetch)
    assert (v.ok, v.url, v.reason) == (False, "", "no_url_in_source")


def test_second_source_url_is_tried_when_the_first_fails():
    c = city(urls=[("https://bocaraton-fl.gov", ".gov registry"),
                   ("https://www.myboca.us/", "Wikidata P856")])
    v = ov.verify(c, pages({
        "https://bocaraton-fl.gov": FetchedPage("https://bocaraton-fl.gov", error="timeout"),
        "https://www.myboca.us/": page("https://www.myboca.us/", title="City of Boca Raton")}))
    assert (v.ok, v.url, v.source) == (True, "https://www.myboca.us/", "Wikidata P856")


def test_redirects():
    to_gov = page("https://www.myboca.us/", title="City of Boca Raton",
                  final_url="https://www.myboca.gov/")
    c = city(urls=[("https://www.myboca.us/", "Wikidata P856")])
    v = ov.verify(c, pages({"https://www.myboca.us/": to_gov}))
    assert (v.ok, v.url) == (True, "https://www.myboca.gov/")
    away = page("https://www.myboca.us/", title="City of Boca Raton",
                final_url="https://parked-domains.example/")
    v = ov.verify(c, pages({"https://www.myboca.us/": away}))
    assert not v.ok and "redirect_off_domain: myboca.us -> parked-domains.example" in v.reason
    same = page("http://www.myboca.us/", title="City of Boca Raton",
                final_url="https://myboca.us/home")
    assert ov.verify(city(urls=[("http://www.myboca.us/", "Wikidata P856")]),
                     pages({"http://www.myboca.us/": same})).ok


def test_county_needs_county_in_the_name():
    c = Candidate("Palm Beach County", "County", "099", "Palm Beach County", 1575726,
                  urls=[("https://pbc.gov", ".gov registry")], match=["palm beach county"])
    assert ov.verify(c, pages({"https://pbc.gov": page(
        "https://pbc.gov", title="Palm Beach County, FL")})).ok
    assert not ov.verify(c, pages({"https://pbc.gov": page(
        "https://pbc.gov", title="Town of Palm Beach")})).ok


def test_school_district_needs_school():
    c = Candidate("Saint Johns County School District", "School district", "109",
                  "St. Johns County", 300000, urls=[("http://www.stjohns.k12.fl.us/", "NCES CCD")],
                  match=["saint johns"], required_word="school")
    ok = page("http://www.stjohns.k12.fl.us/", title="St. Johns County School District")
    assert ov.verify(c, pages({"http://www.stjohns.k12.fl.us/": ok})).ok
    county = page("http://www.stjohns.k12.fl.us/", title="St. Johns County, Florida")
    assert not ov.verify(c, pages({"http://www.stjohns.k12.fl.us/": county})).ok


def test_clinic_name_full_or_distinctive_words():
    c = Candidate("Foundcare", "Clinic", "099", "Palm Beach County", None,
                  urls=[("https://www.foundcare.org/", "HRSA")], match=["foundcare"])
    assert ov.verify(c, pages({"https://www.foundcare.org/": page(
        "https://www.foundcare.org/", title="FoundCare | Health Care for All")})).ok
    generic = Candidate("Community Health Centers Inc", "Clinic", "095", "Orange County", None,
                        urls=[("https://chc.example/", "HRSA")],
                        match=["community health centers"])
    assert not ov.verify(generic, pages({"https://chc.example/": page(
        "https://chc.example/", title="Community Health | Florida Department of Health")})).ok
    assert ov.verify(generic, pages({"https://chc.example/": page(
        "https://chc.example/", title="Community Health Centers - Orlando")})).ok


def test_health_department_page_is_not_the_clinic():
    c = Candidate("Suncoast Care, Inc.", "Clinic", "099", "Palm Beach County", None,
                  urls=[("http://palmbeach.floridahealth.gov/", "HRSA")],
                  match=["suncoast care"])
    p = page("http://palmbeach.floridahealth.gov/",
             title="Florida Department of Health in Palm Beach")
    assert not ov.verify(c, pages({"http://palmbeach.floridahealth.gov/": p})).ok


# ---- platform and overlay ------------------------------------------------------------

def test_cms_detection():
    assert ov.detect_cms('<a href="/DocumentCenter/View/12">Agenda</a>') == "CivicPlus"
    assert ov.detect_cms('<script src="https://cdn.civicplus.com/x.js">') == "CivicPlus"
    assert ov.detect_cms('<link href="/wp-content/themes/a.css">') == "WordPress"
    assert ov.detect_cms('<script src="//cms.revize.com/x.js">') == "Revize"
    assert ov.detect_cms('<meta name="generator" content="Drupal 10">'
                         '<script type="application/json" data-drupal-selector='
                         '"drupal-settings-json">') == "Drupal"
    assert ov.detect_cms("<p>plain</p>") == ""


def test_overlay_detection():
    assert ov.detect_overlay('<script src="https://wsmcdn.audioeye.com/aem.js">') == "AudioEye"
    assert ov.detect_overlay('<script src="https://cdn.userway.org/widget.js">') == "UserWay"
    assert ov.detect_overlay('<script src="https://acsbapp.com/apps/app/dist/js/app.js">') \
        == "accessiBe"
    assert ov.detect_overlay("<p>accessibility statement</p>") == ""


def test_civicplus_page_gets_the_mega_menu_note():
    html = ('<title>City of Boca Raton</title><a href="/DocumentCenter/View/1">x</a>'
            '<script src="https://wsmcdn.audioeye.com/aem.js"></script>')
    v = ov.verify(city(), pages({"https://bocaraton-fl.gov": page(html=html)}))
    assert (v.ok, v.cms, v.overlay, v.notes) == (True, "CivicPlus", "AudioEye",
                                                 "check mega-menu keyboard")
