"""Job fit rules: relevance, type, clearance, remote, score. Pure, no network."""
import pytest

from osivex import job_fit as jf
from osivex.job_sources import Job

PROFILE = jf.Profile.load()  # config/profile.toml if present, else profile.example.toml


def job(title="Accessibility Tester", description="", location="Remote", remote=None,
        employment="", clearance="", federal=False):
    return Job(source="greenhouse:x", company="X", title=title, url="https://x.example/1",
               location=location, remote=remote, employment=employment,
               clearance=clearance, federal=federal, description=description)


def test_profile_has_only_professional_facts_and_loads():
    assert PROFILE.clearance == "Public Trust"
    facts = " ".join(PROFILE.facts)
    assert "DHS Trusted Tester" in facts and PROFILE.remote_ok
    for real_gap in ("Postman", "CI/CD", "Tosca"):  # real gaps stay out
        assert real_gap.lower() not in facts.lower()
    for private in ("@", "http", "Department", "Agency", "Inc."):  # no contacts / employers
        assert private not in facts
    assert PROFILE.scoring["min_score"] == 25
    with pytest.raises(ValueError, match="clearance"):
        jf.Profile.from_dict({"profile": {"facts": ["x"], "clearance": "Secretish"}})
    with pytest.raises(ValueError, match="facts"):
        jf.Profile.from_dict({"profile": {}})


@pytest.mark.parametrize("title,desc,ok", [
    ("508 Compliance Specialist", "", True),
    ("Senior QA Engineer", "", True),
    ("Account Executive", "Section 508, WCAG, JAWS", False),       # not_title wins
    ("Design & Research Resume Drop Off", "accessibility", False),
    ("Backend Engineer", "We value accessibility.", False),         # one generic word
    ("Frontend Engineer", "Section 508 and WCAG 2.1 AA, screen readers", True),
])
def test_relevance(title, desc, ok):
    assert jf.relevant(job(title, desc), PROFILE) is ok


@pytest.mark.parametrize("kw,expected", [
    ({"federal": True, "description": "1099"}, "W2"),
    ({"description": "This is a 1099 contract role."}, "1099"),
    ({"description": "Corp-to-corp only.", "employment": "FullTime"}, "C2C"),
    ({"employment": "Contract"}, "contract"),
    ({"description": "A 6-month contract for an auditor."}, "contract"),
    ({"description": "This position is contingent upon contract award. The contractor "
                     "will not discharge or discriminate."}, ""),
    ({"description": "Benefits: 401(k), PTO."}, "W2"),
    ({"employment": "FullTime"}, "W2"),
    ({}, ""),
])
def test_job_type(kw, expected):
    assert jf.job_type(job(**kw)) == expected


@pytest.mark.parametrize("kw,expected", [
    ({"clearance": "Public Trust - Background Investigation"}, "Public Trust"),
    ({"clearance": "Top Secret/SCI"}, "Top Secret"),
    ({"clearance": "Secret"}, "Secret"),
    ({"clearance": "Not Required", "description": "Must hold an active secret clearance."},
     "Secret"),
    ({"description": "Ability to obtain a federal background investigation and/or a "
                     "security clearance."}, "background check"),
    ({"description": "Public Trust required."}, "Public Trust"),
    ({"clearance": "Not Required"}, ""),
])
def test_clearance(kw, expected):
    assert jf.clearance(job(**kw)) == expected


def test_remote():
    assert jf.is_remote(job(location="Anywhere in the U.S. (remote job)")) is True
    assert jf.is_remote(job(location="Tampa, FL")) is None
    assert jf.is_remote(job(location="Remote", remote=False)) is False


def test_a_strong_remote_508_job_scores_high_with_a_plain_reason():
    f = jf.score(job("Section 508 Trusted Tester", "JAWS and ANDI, WCAG, manual testing",
                     location="Remote", clearance="Public Trust"), PROFILE)
    assert f.score == 100
    assert f.reason.startswith("matches: DHS Trusted Tester, Section 508")
    assert "remote" in f.reason and "Public Trust (have Public Trust)" in f.reason


def test_florida_on_site_beats_on_site_elsewhere():
    fl = jf.score(job("Accessibility Tester", "Section 508", location="Tampa, FL"), PROFILE)
    co = jf.score(job("Accessibility Tester", "Section 508", location="Denver, CO",
                      remote=False), PROFILE)
    assert fl.score - co.score == 45  # +15 local vs -30 elsewhere
    assert "on-site in Denver, CO" in co.reason and "Florida" in fl.reason


def test_a_clearance_above_public_trust_is_penalized():
    base = jf.score(job("Accessibility Tester", "Section 508"), PROFILE)
    ts = jf.score(job("Accessibility Tester", "Section 508", clearance="Top Secret"), PROFILE)
    assert base.score - ts.score == 40 and "needs Top Secret clearance" in ts.reason


def test_ai_llm_evaluation_counts():
    f = jf.score(job("QA Engineer", "Test and evaluate AI chat assistants."), PROFILE)
    assert "AI / LLM evaluation" in f.matched


def test_profile_falls_back_to_the_example_when_the_real_one_is_missing():
    assert jf.PROFILE_EXAMPLE.exists()
    expected = jf.PROFILE_REAL if jf.PROFILE_REAL.exists() else jf.PROFILE_EXAMPLE
    assert jf.PROFILE_FILE == expected
    example = jf.Profile.load(jf.PROFILE_EXAMPLE)
    assert example.facts and example.skills and example.scoring["min_score"] == 25
