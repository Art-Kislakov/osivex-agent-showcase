"""Block-page detection. Pure function: no browser, no network."""
import pytest

from osivex.blocks import detect_block


@pytest.mark.parametrize("title,expected", [
    ("Access Denied", "Access Denied"),                     # real batch, 2026-12-07 (city A)
    ("Attention Required! | Cloudflare", "Cloudflare"),     # real batch, 2026-12-07 (city B)
    ("Just a moment...", "Cloudflare"),
    ("Pardon Our Interruption", "bot protection"),
])
def test_block_titles(title, expected):
    assert expected in detect_block(200, title, "<html><body></body></html>")


def test_cloudflare_marker_in_html():
    html = '<script src="/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1"></script>'
    assert detect_block(200, "", html) == "Cloudflare challenge"


@pytest.mark.parametrize("status", [401, 403, 429])
def test_blocking_statuses(status):
    assert f"HTTP {status}" in detect_block(status, "Home", "<html>")


def test_normal_pages_are_not_blocked():
    assert detect_block(200, "City of X, FL | Official Website", "<html lang=en>") is None
    assert detect_block(None, "Home", None) is None


def test_contact_form_with_recaptcha_is_not_a_block():
    html = ('<form><input name="email"><div class="g-recaptcha"></div>'
            '<script src="https://www.google.com/recaptcha/api.js"></script></form>')
    assert detect_block(200, "Contact Us | City of X", html) is None


def test_title_mentioning_access_is_not_a_block():
    assert detect_block(200, "Public Records Access | City of X", "<html>") is None
    assert detect_block(200, "Forbidden Fruit Festival", "<html>") is None


def test_503_alone_is_not_a_block():
    assert detect_block(503, "Site under maintenance", "<html>") is None
