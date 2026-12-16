"""Model fit reasons: the fact check and the call limits, with a fake client. No API."""
import re
from types import SimpleNamespace

import pytest

from osivex import job_fit as jf
from osivex import job_reason as jr
from osivex.job_sources import Job
from tests.test_retry import api_error

PROFILE = jf.Profile.load()


def job(description="Section 508 testing with JAWS. 3+ years of experience."):
    return Job(source="greenhouse:x", company="X", title="Accessibility Tester",
               url="https://x.example/1", location="Remote", description=description)


def fit(j):
    return jf.score(j, PROFILE)


def quiet(*_):
    pass


def test_a_reason_from_the_profile_and_the_job_passes():
    r = ("Strong fit: Section 508 and JAWS match the profile; the posting asks for 3+ years, "
         "which the profile does not state.")
    assert jr.check(r, PROFILE, job()) == ""


def test_an_invented_fact_is_caught():
    j = job()
    assert "nvda" in jr.check("Good fit: the candidate knows NVDA.", PROFILE, j).lower()
    assert "CPACC" in jr.check("Good fit thanks to the CPACC certification.", PROFILE, j)
    assert "5 years" in jr.check("Fits: 5 years of experience.", PROFILE, j)
    assert "Top Secret" in jr.check("Fits: holds Top Secret.", PROFILE, j)


def test_a_term_from_the_job_text_is_allowed():
    j = job("Section 508 testing with NVDA.")
    assert jr.check("The posting asks for NVDA, not in the profile.", PROFILE, j) == ""


def test_shape_checks():
    assert jr.check("", PROFILE, job()) == "empty reply"
    assert "longer" in jr.check("x" * (jr.MAX_CHARS + 1), PROFILE, job())
    assert "paragraph" in jr.check("- one\n- two", PROFILE, job())


def test_the_prompt_holds_only_profile_facts_and_the_job():
    j = job()
    p = jr.prompt(j, fit(j), PROFILE)
    for fact in PROFILE.facts:
        assert fact in p
    assert "Accessibility Tester" in p and "Section 508 testing with JAWS" in p


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        stop = "max_tokens" if r is None else "end_turn"
        return SimpleNamespace(stop_reason=stop, content=[
            SimpleNamespace(type="thinking", thinking="..."),
            SimpleNamespace(type="text", text=r or "")])


def test_reasoner_keeps_good_drops_bad_and_stops_at_the_limit():
    c = FakeClient(["Fits: Section 508 and JAWS.", "Fits: knows NVDA.", "never asked"])
    r = jr.Reasoner(PROFILE, client=c, limit=2, env={}, log=quiet)
    j = job()
    assert r.reason(j, fit(j)) == "Fits: Section 508 and JAWS."
    assert r.reason(j, fit(j)) is None  # NVDA invented
    assert r.reason(j, fit(j)) is None  # limit
    assert len(c.calls) == 2 and (r.kept, r.rejected) == (1, 1)
    assert c.calls[0]["model"] == "claude-haiku-5-5"
    assert "1 of 2 kept" in r.describe()


def test_reasoner_settings_from_env():
    r = jr.Reasoner(PROFILE, client=FakeClient([]), env={"OSIVEX_JOBS_MODEL": "m-1",
                                                         "OSIVEX_JOBS_REASON_MAX": "0"},
                    log=quiet)
    assert (r.model, r.limit) == ("m-1", 0)
    assert r.reason(job(), fit(job())) is None


def test_a_cut_off_reply_is_not_used():
    r = jr.Reasoner(PROFILE, client=FakeClient([None]), limit=5, env={}, log=quiet)
    assert r.reason(job(), fit(job())) is None


def test_a_bad_key_stops_the_remaining_calls():
    c = FakeClient([api_error(401), "never asked"])
    r = jr.Reasoner(PROFILE, client=c, limit=5, env={}, log=quiet)
    assert r.reason(job(), fit(job())) is None
    assert r.reason(job(), fit(job())) is None
    assert len(c.calls) == 1 and "stopped" in r.describe()


# --- fit_reason never claims a skill outside the profile -------------------------------

# Skills the profile does not list (Art's real gaps first). Each is in the job text below,
# so only the "credits the profile" rule can stop a reason that claims it.
OUTSIDE = ["Postman", "Tosca", "CI/CD", "Jenkins", "NVDA", "CPACC", "TalkBack", "Cypress",
           "Java", "TypeScript", "AWS", "Docker", "ISTQB", "PMP", "JMeter"]
GAP_JOB = job("Section 508 and JAWS testing. " + ", ".join(OUTSIDE) + ". 5+ years.")


def test_the_outside_skills_are_really_outside_the_profile():
    facts = " ".join(PROFILE.facts)
    for term in OUTSIDE:
        assert not re.search(rf"(?<!\w){re.escape(term)}(?!\w)", facts, re.I), term
        assert any(re.search(t, term, re.I) for t in jr.CLAIM_TERMS), term


@pytest.mark.parametrize("term", OUTSIDE)
@pytest.mark.parametrize("claim", [
    "Strong fit: the candidate brings {t} and Section 508 experience.",
    "Section 508 and {t} match the profile, and the role is remote.",
    "Good fit; {t} experience lines up with the posting.",
    "The posting asks for Postman, not in the profile, but {t} matches.",
])
def test_a_reason_that_credits_an_outside_skill_is_rejected(term, claim):
    why = jr.check(claim.format(t=term), PROFILE, GAP_JOB)
    assert why.startswith("credits the profile"), why


@pytest.mark.parametrize("term", OUTSIDE)
@pytest.mark.parametrize("gap", [
    "Section 508 and JAWS match; the posting asks for {t}, which is not in the profile.",
    "Section 508 and JAWS match, but the profile lacks {t}.",
    "Remote Section 508 role; it also wants {t}, none of which the profile shows.",
])
def test_an_outside_skill_named_as_a_gap_is_fine(term, gap):
    assert jr.check(gap.format(t=term), PROFILE, GAP_JOB) == ""


def test_a_reason_that_calls_a_profile_skill_missing_is_rejected():
    j = job("Section 508 testing with Selenium, Playwright and Postman.")
    old = ("Strong overlap on Section 508. The posting also asks for Selenium, Playwright "
           "and Postman, which the profile does not show.")
    assert "calls a profile skill missing" in jr.check(old, PROFILE, j)
    good = ("Section 508, Selenium and Playwright match the profile; the posting also asks "
            "for Postman, which the profile does not show.")
    assert jr.check(good, PROFILE, j) == ""
    # Another product that contains a profile term is a real gap ("SQL" is in the profile).
    j = job("Section 508 testing; Oracle SQL Developer or TOAD; Selenium WebDriver.")
    product = ("SQL and Section 508 match; the posting asks for Oracle SQL Developer or "
               "TOAD, none of which appear in the profile.")
    assert jr.check(product, PROFILE, j) == ""
    same = "Section 508 matches, but the profile lacks Selenium WebDriver."
    assert "calls a profile skill missing" in jr.check(same, PROFILE, j)


def test_axe_is_in_the_profile_and_never_called_a_gap():
    j = job("Section 508 testing with Axe or pa11y, and Cypress.")
    # The reason the first real run wrote for Ad Hoc QA Engineer III, before axe-core
    # was in the profile: now rejected.
    old = ("Strong fit on Section 508. The posting asks for Cypress and Axe/pa11y, none of "
           "which appear in the profile.")
    assert "calls a profile skill missing: Axe" in jr.check(old, PROFILE, j)
    assert "missing" in jr.check("Section 508 fits, but the profile lacks axe-core.",
                                 PROFILE, j)
    good = ("Section 508 and axe-core match the profile; the posting also asks for "
            "Cypress and pa11y, which the profile does not list.")
    assert jr.check(good, PROFILE, j) == ""
    assert "automated accessibility testing (axe-core)" in fit(j).matched


def test_the_reasoner_keeps_the_rule_reason_when_the_model_credits_an_outside_skill():
    j = GAP_JOB
    m = jr.Reasoner(PROFILE, client=FakeClient([
        "Great fit: Section 508, JAWS and Postman all match the profile."]),
        limit=5, log=quiet)
    assert m.reason(j, fit(j)) is None and m.rejected == 1 and m.kept == 0
