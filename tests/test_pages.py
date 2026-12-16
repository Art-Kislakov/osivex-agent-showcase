"""Key-page discovery tests. Plain link lists only: no browser, no network."""
from osivex.pages import pick_key_pages, same_site, score

HOME = "https://www.example.gov/"


def test_same_site_ignores_www_only():
    assert same_site("https://example.gov/pay", HOME)
    assert same_site("http://www.example.gov/x", HOME)
    assert not same_site("https://pay.example.gov/", HOME)
    assert not same_site("https://other.com/example.gov", HOME)


def test_picks_highest_scoring_pages():
    links = [
        ("https://www.example.gov/news", "News"),
        ("https://www.example.gov/contact-us", "Contact Us"),
        ("https://www.example.gov/utilities/pay-bill", "Pay Your Utility Bill"),
        ("https://www.example.gov/parks", "Parks"),
    ]
    assert pick_key_pages(HOME, links) == [
        "https://www.example.gov/utilities/pay-bill",
        "https://www.example.gov/contact-us",
    ]


def test_skips_external_files_schemes_and_login():
    links = [
        ("https://paymentvendor.com/example", "Pay online"),
        ("https://www.example.gov/forms/permit.pdf", "Permit form"),
        ("mailto:clerk@example.gov", "Contact the clerk"),
        ("tel:5555555555", "Contact us"),
        ("javascript:void(0)", "Apply"),
        ("https://www.example.gov/login", "Log in to pay"),
        ("https://www.example.gov/portal", "Sign in"),
    ]
    assert pick_key_pages(HOME, links) == []


def test_dedupes_fragments_slashes_and_homepage():
    links = [
        ("https://www.example.gov/#main", "Contact"),
        ("https://www.example.gov/contact", "Contact"),
        ("https://www.example.gov/contact/", "Contact us"),
        ("https://example.gov/contact#form", "Contact"),
    ]
    assert pick_key_pages(HOME, links) == ["https://www.example.gov/contact"]


def test_respects_limit_and_zero():
    links = [(f"https://www.example.gov/forms/{i}", "Forms") for i in range(5)]
    assert len(pick_key_pages(HOME, links, max_extra=2)) == 2
    assert pick_key_pages(HOME, links, max_extra=0) == []


def test_unscored_links_ignored_and_ties_keep_order():
    links = [
        ("https://www.example.gov/about", "About"),
        ("https://www.example.gov/a", "Contact"),
        ("https://www.example.gov/b", "Contact"),
    ]
    assert pick_key_pages(HOME, links) == ["https://www.example.gov/a", "https://www.example.gov/b"]


def test_score_uses_path_words():
    assert score("https://x.gov/patient-portal", "") > 0
    assert score("https://x.gov/repayment-history", "History") == 0  # whole words only


def test_sub_site_homepage_limits_scope():
    home = "https://www.w3.org/WAI/demos/bad/before/home.html"
    links = [
        ("https://www.w3.org/WAI/contacts", "Contacting WAI"),
        ("https://www.w3.org/WAI/demos/bad/before/survey.html", "Survey"),
        ("https://www.w3.org/WAI/demos/bad/before/tickets.html", "Tickets"),
        ("https://www.w3.org/WAI/demos/bad/before/news.html", "News"),
    ]
    assert pick_key_pages(home, links) == [
        "https://www.w3.org/WAI/demos/bad/before/survey.html",
        "https://www.w3.org/WAI/demos/bad/before/tickets.html",
    ]
