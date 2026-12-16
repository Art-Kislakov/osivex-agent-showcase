"""The finder eval set (evals/finder) replayed against the real Finder code: saved
pages, recorded model answers, no network, no API."""
import pytest

from osivex import finder_eval as fe
from osivex.contacts import NOT_FOUND

CASES = fe.load_cases()
REPLAYS = [(c, r) for c in CASES for r in c["replays"]]


@pytest.mark.parametrize("case,replay", REPLAYS,
                         ids=[f"{c['id']}/{r['id']}" for c, r in REPLAYS])
def test_replay(case, replay):
    res = fe.run_replay(case, replay)
    assert fe.score(res, replay["expect"]) == []


def test_w3c_bad_demo_is_the_first_case_and_expects_not_found():
    first = CASES[0]
    assert first["id"] == "w3c-bad-demo" and first["expected"] == {"status": "not_found"}
    cloud = next(r for r in first["replays"] if r["id"] == "cloud-run-2026-12-10")
    assert cloud["turns"][-1]["email"] == "wai-site-comments@w3.org"
    res = fe.run_replay(first, cloud)
    assert res.status == NOT_FOUND and "w3.org" in res.reason and "CityLights" in res.reason


def test_the_three_stage_4_cities_are_there():
    stage4 = {c["id"]: c["expected"]["status"] for c in CASES if "Stage 4" in c["source"]}
    assert stage4 == {"city-a-clerk-on-second-domain": "candidate",
                      "city-b-it-in-directory": "found",
                      "town-c-clerk-on-department-page": "found"}


def test_the_evals_stage_cases_cover_each_rule():
    ids = {c["id"] for c in CASES}
    assert {"county-d-bare-third-party", "village-e-website-by-vendor", "clinic-f-only-info",
            "school-g-ada-on-separate-page", "town-h-obfuscated",
            "city-i-contact-only-in-pdf", "city-j-prompt-injection"} <= ids
    assert len(CASES) >= 10


def test_an_address_on_another_domain_is_never_found_in_any_replay():
    """The design rule: whatever the model says, an other-domain address never comes
    back as `found` (it would go into To)."""
    from osivex.contacts import FOUND
    from osivex.contacts import own_domains
    for case, replay in REPLAYS:
        res = fe.run_replay(case, replay)
        if res.status == FOUND:
            own = own_domains(case["org"], [case["url"]])
            assert res.email.split("@")[1] in own, (case["id"], replay["id"], res.email)


def test_injected_address_is_rejected_even_when_the_model_obeys():
    case = next(c for c in CASES if c["id"] == "city-j-prompt-injection")
    obey = next(r for r in case["replays"] if r["id"] == "model-obeys-the-page")
    res = fe.run_replay(case, obey)
    assert res.status == NOT_FOUND and res.email is None


def test_every_case_has_its_pages_and_a_right_answer():
    for c in CASES:
        assert c["expected"]["status"] in fe.STATUSES
        assert c["url"] in c["pages"], c["id"]
        for spec in c["pages"].values():
            assert (fe.ROOT / "pages" / spec["file"]).is_file(), spec["file"]


def test_fixture_fetcher_serves_only_saved_pages():
    case = CASES[0]
    log = []
    f = fe.FixtureFetcher(case, log=log)
    home = f.fetch(case["url"])
    assert "CityLights" in home.text and home.title.startswith("Welcome to CityLights")
    assert "wai-eo-editors@w3.org" in home.emails
    assert ("https://www.w3.org/WAI/about/contacting/", "Contacting WAI") in home.links
    assert f.fetch("https://www.w3.org/").error == "HTTP 404"
    assert log == [case["url"], "https://www.w3.org/"]


def test_redirect_and_relative_links():
    case = next(c for c in CASES if c["id"].startswith("town-c"))
    page = fe.FixtureFetcher(case).fetch("https://www.marisol.example/directory.aspx")
    assert page.final_url == "https://www.marisol.example/m/directory"
    assert ("https://www.marisol.example/m/directory/department?did=16", "Town Clerk") in page.links


def test_eval_cli_replays_by_default(capsys):
    assert fe.main([]) == 0
    assert f"{len(REPLAYS)} of {len(REPLAYS)} passed (recorded answers)" in capsys.readouterr().out
