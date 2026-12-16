"""Writer tests: prompt building and rule checks. Stub client, no network, no API."""
import json
from types import SimpleNamespace

import pytest

from osivex import writer as w

CHECK = {
    "final_url": "https://www.w3.org/WAI/demos/bad/before/home.html",
    "title": "Welcome to CityLights!",
    "findings": [
        {"rule_id": "link-name", "help": "Links must have discernible text", "wcag": ["2.4.4", "4.1.2"],
         "count": 7, "examples": [{"selector": "#home > a", "html": "<a href='home.html'><img></a>"}]},
        {"rule_id": "select-name", "help": "Select element must have an accessible name",
         "wcag": ["4.1.2"], "count": 1, "examples": [{"selector": "select", "html": "<select>"}]},
        {"rule_id": "color-contrast", "help": "Elements must meet minimum color contrast",
         "wcag": ["1.4.3"], "count": 2, "examples": [{"selector": "b", "html": "<b>x</b>"}]},
    ],
}

GOOD_BODY = (
    "Hello,\n\nI run OSIVEX, an accessibility testing firm in Boca Raton. While testing "
    "your homepage with a screen reader, I noticed that the main navigation links are "
    "announced only as \"link\", so a blind resident can't tell where they lead. The "
    "dropdown also has no label.\n\nThe DOJ's ADA Title II web rule has a compliance date "
    "of April 26, 2027 for cities your size. As a DHS-certified Trusted Tester with Section "
    "508 testing experience on federal government projects, I'd be glad to check 3 key "
    "pages for free and send a short written summary. Here's a sample: "
    "https://osivex.com/sample\n\nWould that be useful?"
)
DEADLINE_50K = w.deadline_fact("Direct", "City", "50k+")

# A Partner body: the site is the agency's client's, named, never "your homepage".
PARTNER_BODY = (
    "Hi Maya,\n\nI run OSIVEX, an accessibility testing firm in Boca Raton. While testing "
    "the City of X site you built, I noticed the main navigation links are announced only "
    "as \"link\", so a screen reader user can't tell where they lead. It's an easy one to "
    "miss.\n\nAs a DHS-certified Trusted Tester with Section 508 testing experience on "
    "federal government projects, I see public-sector clients asking for this testing more "
    "often. Here's a sample report: https://osivex.com/sample\n\nIf it helps, I can check "
    "three key pages on the City of X site for free, white-label if you prefer."
)


def prompt(**kw):
    args = dict(org="City of X", track="Direct", segment="City", contact_name=None,
                check_result=CHECK, video_url=None, population="50k+")
    args.update(kw)
    return json.loads(w.build_user_prompt(**args))


# ---- prompt building -------------------------------------------------------

def test_prompt_has_plain_findings_without_wcag_numbers():
    p = prompt()
    assert len(p["findings"]) == 1
    text = json.dumps(p["findings"])
    assert "WCAG" not in text and "4.1.2" not in text and "link-name" not in text
    assert "announced only as" in p["findings"][0]["what_the_user_experiences"]


@pytest.mark.parametrize("pop,date,other", [("50k+", "April 26, 2027", "2028"),
                                            ("under-50k", "April 26, 2028", "2027")])
def test_population_gives_one_compliance_date(pop, date, other):
    fact = prompt(population=pop)["deadline_fact"]
    assert date in fact and "compliance date" in fact and other not in fact


def test_no_population_no_deadline_and_checklist_reminder():
    assert prompt(population=None)["deadline_fact"] == ""
    items = w.verify_checklist("Direct", CHECK, None, "City", None)
    assert any("--population" in i for i in items)


def test_partner_and_hire_have_no_deadline():
    assert prompt(track="Partner", segment="Web agency")["deadline_fact"] == ""
    assert prompt(track="Hire-1099", segment="508 contractor")["deadline_fact"] == ""


def test_hire_prompt_has_no_findings():
    p = prompt(track="Hire-1099", segment="508 contractor")
    assert "findings" not in p and "page_checked" not in p


def test_system_prompt_per_track():
    direct = w.system_prompt("Direct")
    assert "Track: Direct" in direct and "Style example" in direct
    assert "Do NOT copy it" in direct
    assert "white-label" in w.system_prompt("Partner")
    assert "NO site" in w.system_prompt("Hire-1099")
    assert "W2" in w.system_prompt("Hire-W2")
    for t in ("Direct", "Partner", "Hire-1099", "Hire-W2"):
        assert w.QUALIFICATION in w.system_prompt(t)


def test_sample_link_and_video_in_prompt():
    p = prompt(video_url="https://loom.com/share/abc")
    assert p["sample_report"] == w.SAMPLE_URL
    assert p["video_url"] == "https://loom.com/share/abc"
    assert w.A11Y_URL not in json.dumps(p)  # audits page only in the signature


# ---- banned words ----------------------------------------------------------

@pytest.mark.parametrize("text", ["You could face a lawsuit", "cities were sued",
                                  "this is a violation", "your site is non-compliant",
                                  "noncompliant pages", "that is illegal", "we guarantee it"])
def test_banned_words_found(text):
    assert w.banned_words(text)


def test_banned_words_no_false_positive():
    assert w.banned_words("The permit was issued last week.") == []


# ---- links and other rules -------------------------------------------------

def test_good_body_is_clean():
    assert w.review_draft("A quick note on your homepage", GOOD_BODY) == []


def test_two_links_flagged():
    body = GOOD_BODY.replace("Would that", "More: https://osivex.com/audits Would that")
    problems = w.review_draft("s", body)
    assert any("not allowed" in p for p in problems)
    assert any("2 links" in p for p in problems)


def test_bare_homepage_flagged():
    body = GOOD_BODY.replace("Would that", "See osivex.com. Would that")
    assert any("osivex.com" in p for p in w.review_draft("s", body))


def test_video_link_is_allowed_extra():
    video = "https://www.loom.com/share/abc123"
    body = GOOD_BODY.replace("The DOJ", f"I recorded a short clip: {video}\n\nThe DOJ")
    assert w.review_draft("s", body, video_url=video) == []
    assert w.review_draft("s", body, video_url=None)  # same link without --video: flagged


def test_short_sample_without_scheme_counts_as_sample():
    body = GOOD_BODY.replace("https://osivex.com/sample", "osivex.com/sample")
    assert w.review_draft("s", body) == []


def test_wcag_number_price_and_length_flagged():
    assert any("WCAG" in p for p in w.review_draft("s", GOOD_BODY.replace("dropdown", "WCAG 4.1.2 dropdown")))
    assert any("price" in p for p in w.review_draft("s", GOOD_BODY.replace("for free", "for $300")))
    assert any("words" in p for p in w.review_draft("s", "Hello, short."))


# ---- write() with a stub client ---------------------------------------------

class StubClient:
    def __init__(self, reply):
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)
        self.reply = reply

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(content=[
            SimpleNamespace(type="thinking", thinking="..."),
            SimpleNamespace(type="text", text=json.dumps(self.reply)),
        ])


def test_write_skips_thinking_block_and_adds_signature():
    c = StubClient({"subject": "A quick note", "body": GOOD_BODY})
    d = w.write("City of X", "Direct", "City", CHECK, client=c, population="50k+")
    assert d.body == GOOD_BODY
    assert "Art Kislakov, DHS-Certified Trusted Tester\nOSIVEX" in d.as_text()
    assert w.A11Y_URL in d.signature
    assert not any(i.startswith("!!") for i in d.verify_checklist)
    assert any("Record 20-40s" in i for i in d.verify_checklist)
    assert any("WCAG 2.4.4" in i for i in d.verify_checklist)  # numbers stay in VERIFY


def test_write_puts_problems_on_top_of_checklist():
    c = StubClient({"subject": "s", "body": GOOD_BODY + " You may be sued."})
    d = w.write("City of X", "Direct", "City", CHECK, client=c, population="50k+")
    assert d.verify_checklist[0].startswith("!! Banned words: sued")


def test_c2c_disabled_and_no_api_call():
    c = StubClient({"subject": "s", "body": "b"})
    with pytest.raises(ValueError, match="LLC"):
        w.write("Acme", "Hire-C2C", "508 contractor", client=c)
    assert c.calls == []


def test_direct_without_findings_refused():
    with pytest.raises(ValueError, match="skip"):
        w.write("X", "Direct", "City", {"findings": []}, client=StubClient({}))


def test_hire_drops_video_and_w2_uses_personal_signature():
    c = StubClient({"subject": "s", "body": GOOD_BODY})
    d = w.write("Acme", "Hire-W2", "508 contractor", client=c, video_url="https://loom.com/x")
    assert json.loads(c.calls[0]["messages"][0]["content"])["video_url"] is None
    assert "OSIVEX" not in d.signature
    assert not any("Record 20-40s" in i for i in d.verify_checklist)


# ---- Stage 1 final fixes ------------------------------------------------------

def test_prompt_has_no_exact_counts():
    p = prompt()
    text = json.dumps(p["findings"])
    assert "occurrences" not in text and '"7"' not in text and ": 7" not in text
    assert [f["amount"] for f in p["findings"]] == ["several"]
    assert "Never state an exact number" in w.system_prompt("Direct")


@pytest.mark.parametrize("n,word", [(1, "one"), (2, "a few"), (3, "a few"), (4, "several"), (33, "several")])
def test_amount_word(n, word):
    assert w.amount_word(n) == word


@pytest.mark.parametrize("text", ['I found seven links announced only as "link".',
                                  "There are 33 images without a description.",
                                  "I noticed 3 form fields with no label.",
                                  "two unlabeled buttons"])
def test_exact_counts_flagged(text):
    assert w.exact_counts(text)
    body = GOOD_BODY.replace("the main navigation links", text)
    assert any("Exact counts" in p for p in w.review_draft("s", body))


def test_vague_amounts_and_offer_pages_allowed():
    assert w.exact_counts("several links, a few images, one dropdown; I can check 3 key pages") == []
    assert w.exact_counts("Section 508 testing experience, April 26, 2027 for 50,000 or more people") == []


@pytest.mark.parametrize("org,subject", [
    ("City of X", "A quick accessibility note on the City of X homepage"),
    ("The Town of Y", "A quick accessibility note on The Town of Y homepage"),
])
def test_direct_subject_names_org(org, subject):
    assert w.subject_for("Direct", org) == subject
    c = StubClient({"subject": "Something else", "body": GOOD_BODY})
    d = w.write(org, "Direct", "City", CHECK, client=c, population="50k+")
    assert d.subject == subject
    assert not any(i.startswith("!!") for i in d.verify_checklist)


def test_non_direct_subject_without_org_flagged():
    assert w.subject_for("Hire-1099", "Acme") is None
    assert any("Subject does not name" in p for p in w.review_draft("Hello there", GOOD_BODY, org="Acme"))
    assert not any("Subject" in p for p in w.review_draft("A note for Acme", GOOD_BODY, org="Acme"))


def test_clinic_with_15_or_more_employees_gets_the_hhs_date():
    fact = prompt(segment="Clinic", population=None, employees="15+")["deadline_fact"]
    assert "May 11, 2027" in fact and "compliance date" in fact and "2028" not in fact


@pytest.mark.parametrize("emp", ["under-15", None])
def test_clinic_without_15_plus_gets_a_neutral_line_and_no_date(emp):
    p = prompt(segment="Clinic", population=None, employees=emp)
    assert p["deadline_fact"] == ""
    line = p["neutral_line"]
    assert line and not w.DATE_RE.search(line) and not w.LEGAL_RE.search(line)


@pytest.mark.parametrize("segment", ["City", "County", "School district"])
def test_public_entity_without_population_gets_a_neutral_line(segment):
    p = prompt(segment=segment, population=None)
    assert p["deadline_fact"] == "" and p["neutral_line"]
    assert not w.LEGAL_RE.search(p["neutral_line"])


def test_known_facts_give_no_neutral_line():
    assert "neutral_line" not in prompt(population="50k+")
    assert "neutral_line" not in prompt(segment="Clinic", population=None, employees="15+")
    assert "neutral_line" not in prompt(track="Partner", segment="Web agency")


def test_clinic_without_employees_no_date_and_reminder():
    assert prompt(segment="Clinic", population=None)["deadline_fact"] == ""
    items = w.verify_checklist("Direct", CHECK, None, "Clinic", None, None)
    assert any("--employees" in i for i in items)
    assert not any("--population" in i for i in items)


def test_bad_employees_value_refused():
    with pytest.raises(ValueError, match="employees"):
        w.write("X", "Direct", "Clinic", CHECK, client=StubClient({}), employees="50")


# ---- Stage 1b: findings from key pages ----------------------------------------

PAY = "https://www.example.gov/pay"
MULTI = {
    "final_url": "https://www.example.gov/",
    "title": "City of X",
    "pages": [{"final_url": "https://www.example.gov/", "title": "City of X"},
              {"final_url": PAY, "title": "Pay Your Utility Bill"}],
    "findings": [
        {**CHECK["findings"][0], "page": "https://www.example.gov/"},
        {**CHECK["findings"][1], "page": PAY,
         "examples": [{"selector": "select", "html": "<select>", "page": PAY}]},
    ],
}


def _key_page_first(check):
    return dict(check, findings=check["findings"][::-1])


def test_prompt_says_where_each_finding_is():
    assert prompt(check_result=MULTI)["findings"][0]["found_on_homepage"] is True
    p = prompt(check_result=_key_page_first(MULTI))
    assert [f["found_on_homepage"] for f in p["findings"]] == [False]
    assert p["findings"][0]["found_on_title"] == "Pay Your Utility Bill"
    assert PAY not in json.dumps(p["findings"])  # no URLs for the model to copy
    assert "found_on_homepage" in w.system_prompt("Direct")


def test_stage1_results_count_as_homepage():
    assert w.findings_on_homepage(CHECK)
    assert all(f["found_on_homepage"] for f in prompt()["findings"])


def test_subject_says_website_when_a_finding_is_on_a_key_page():
    assert w.findings_on_homepage(MULTI)  # only the first finding goes in the email
    assert not w.findings_on_homepage(_key_page_first(MULTI))
    c = StubClient({"subject": "x", "body": GOOD_BODY})
    d = w.write("City of X", "Direct", "City", _key_page_first(MULTI), client=c,
                population="50k+")
    assert d.subject == "A quick accessibility note on the City of X website"


def test_checklist_names_the_page():
    items = w.verify_checklist("Direct", MULTI, None, "City", "50k+")
    assert any(f"page: {PAY}" in i and "selector: select" in i for i in items)


# ---- postal address in the signature (CAN-SPAM, rule 7) --------------------------

def test_signature_without_postal_address_is_flagged(monkeypatch):
    monkeypatch.delenv("OSIVEX_POSTAL_ADDRESS", raising=False)
    sig = w.signature_for("Direct")
    assert "Boca Raton, FL" in sig
    assert not w.has_postal_address(sig)


def test_signature_takes_postal_address_from_env(monkeypatch):
    monkeypatch.setenv("OSIVEX_POSTAL_ADDRESS", "P.O. Box 1234, Boca Raton, FL 33431")
    sig = w.signature_for("Partner")
    assert "P.O. Box 1234, Boca Raton, FL 33431" in sig
    assert w.has_postal_address(sig)
    assert w.osivex_signature("").count("Boca Raton, FL") == 1  # explicit empty: city


@pytest.mark.parametrize("text,ok", [
    ("100 Main St, Boca Raton, FL 33431", True),
    ("Boca Raton, FL 33431-1234", True),
    ("PO Box 77, Boca Raton", True),
    ("p.o. box 5", True),
    ("Boca Raton, FL", False),
    ("", False),
])
def test_has_postal_address(text, ok):
    assert w.has_postal_address(text) is ok


def test_personal_signature_never_gets_the_company_address(monkeypatch):
    monkeypatch.setenv("OSIVEX_POSTAL_ADDRESS", "P.O. Box 1234, Boca Raton, FL 33431")
    assert "P.O. Box" not in w.signature_for("Hire-W2")


# ---- offer, sample link and empty lines (Stage 3) -------------------------------

CITYLIGHTS_BODY = (  # the real Stage 3 draft for the W3C BAD demo: clean
    "Hello,\n\nI run OSIVEX, an accessibility testing firm in Boca Raton. On your "
    "homepage, several navigation links are announced only as \"link\", so a blind "
    "resident can't tell where they lead. On your survey page, several form fields have "
    "no label, so users hear an empty \"edit text\".\n\nHere's a short clip of what that "
    "sounds like: https://osivex.com/video-test\n\nThe DOJ's ADA Title II web rule has a "
    "compliance date of April 26, 2027. As a DHS-certified Trusted Tester with Section 508 "
    "testing experience on federal government projects, I'd gladly check 3 key pages for "
    "free and send a short summary. Sample: https://osivex.com/sample\n\nWould that be "
    "useful?")


def test_good_body_passes_offer_checks():
    assert w.review_draft("City of X note", GOOD_BODY, org="City of X", track="Direct",
                          deadline=DEADLINE_50K) == []
    assert w.review_draft("Note on the City of X site, for Acme", PARTNER_BODY, org="Acme",
                          track="Partner", built_for="City of X", deadline="") == []


def test_real_citylights_body_is_clean():
    assert w.review_draft("A quick accessibility note on the City of CityLights website",
                          CITYLIGHTS_BODY, video_url="https://osivex.com/video-test",
                          org="City of CityLights", track="Direct") == []


@pytest.mark.parametrize("track", ["Direct", "Partner"])
def test_missing_offer_is_flagged(track):
    body = GOOD_BODY.replace("I'd be glad to check 3 key pages for free and send a short "
                             "written summary", "I'd be glad to help")
    problems = w.review_draft("s", body, track=track)
    assert any("free check of 3 pages" in p for p in problems)


@pytest.mark.parametrize("variant", [
    "check three pages at no cost", "review 3 pages for free", "a free check of 3 key pages",
])
def test_offer_wording_variants(variant):
    assert w.has_offer(f"I'd {variant}.")


@pytest.mark.parametrize("text", ["I'd check your pages for free.", "I'd check 3 key pages.",
                                  "free shipping on three items"])
def test_not_an_offer(text):
    assert not w.has_offer(text)


@pytest.mark.parametrize("track", ["Direct", "Partner"])
def test_missing_sample_link_is_flagged(track):
    body = GOOD_BODY.replace(" Here's a sample: https://osivex.com/sample", "")
    problems = w.review_draft("s", body, track=track)
    assert any("No sample report link" in p for p in problems)


@pytest.mark.parametrize("track", ["Hire-1099", "Hire-W2", None])
def test_hire_tracks_need_no_offer_or_sample(track):
    body = GOOD_BODY.replace(" Here's a sample: https://osivex.com/sample", "")
    assert not any("sample" in p or "offer" in p for p in w.review_draft("s", body,
                                                                        track=track))


@pytest.mark.parametrize("body,expected", [
    (GOOD_BODY.replace("\n\nWould", "\n\n\nWould"), "More than one empty line"),
    (GOOD_BODY.replace("\n\nWould", "\n \n\nWould"), "More than one empty line"),
    ("\n" + GOOD_BODY, "start or end"),
    (GOOD_BODY + "\n\n", "start or end"),
    (GOOD_BODY.replace("Hello,\n", "Hello,  \n"), "end of a line"),
])
def test_blank_line_problems(body, expected):
    assert any(expected in p for p in w.review_draft("s", body, track="Direct"))


def test_write_flags_missing_offer_in_the_checklist():
    reply = {"subject": "Note for City of X", "body": GOOD_BODY.replace(
        " Here's a sample: https://osivex.com/sample", "")}
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: SimpleNamespace(
        content=[SimpleNamespace(type="text", text=json.dumps(reply))])))
    d = w.write("City of X", "Direct", "City", CHECK, client=client, population="50k+")
    assert any(c.startswith("!! No sample report link") for c in d.verify_checklist)
    assert d.problems


# ---- thinking budget (Stage 3) ----------------------------------------------------

def _client(reply, stop="end_turn", seen=None):
    def create(**kw):
        if seen is not None:
            seen.update(kw)
        return SimpleNamespace(stop_reason=stop, content=[
            SimpleNamespace(type="thinking", thinking=""),
            *([SimpleNamespace(type="text", text=json.dumps(reply))] if reply else [])])
    return SimpleNamespace(messages=SimpleNamespace(create=create))


def test_write_asks_for_low_effort_and_room_for_thinking():
    seen = {}
    w.write("City of X", "Direct", "City", CHECK, population="50k+",
            client=_client({"subject": "City of X note", "body": GOOD_BODY}, seen=seen))
    assert seen["output_config"] == {"effort": w.EFFORT}
    assert seen["max_tokens"] >= 16000 and "thinking" not in seen


def test_reply_cut_off_by_max_tokens_is_a_clear_error():
    with pytest.raises(ValueError, match="cut off at max_tokens"):
        w.write("City of X", "Direct", "City", CHECK, population="50k+",
                client=_client(None, stop="max_tokens"))


# ---- one finding per email (Stage 3: with video + deadline; evals: always) ---------

@pytest.mark.parametrize("kw", [dict(video_url="https://osivex.com/v", population="50k+"),
                                dict(video_url=None, population="50k+"),
                                dict(video_url="https://osivex.com/v", population=None),
                                dict(track="Partner", segment="Web agency",
                                     video_url="https://osivex.com/v", population=None)])
def test_one_finding_in_every_email(kw):
    assert len(prompt(**kw)["findings"]) == 1


def test_verify_list_keeps_every_finding_when_the_email_has_one():
    items = w.verify_checklist("Direct", CHECK, "https://osivex.com/v", "City", "50k+")
    assert sum(1 for i in items if "selector:" in i) == len(CHECK["findings"])


# ---- review checks from the draft eval (2026-12-14) -------------------------------

def _partner(body, built_for="City of X"):
    return w.review_draft("Note on the City of X site, for Acme", body, org="Acme",
                          track="Partner", built_for=built_for, deadline="")


@pytest.mark.parametrize("phrase", ["your homepage", "your online payments page",
                                    "your enrollment page", "your site", "your website",
                                    "your contact form"])
def test_partner_never_calls_the_client_site_theirs(phrase):
    body = PARTNER_BODY.replace("the City of X site you built", f"{phrase} (City of X)")
    assert any("client's site the agency's own" in p for p in _partner(body))


def test_partner_may_talk_about_their_client_sites():
    body = PARTNER_BODY.replace("on the City of X site for free",
                                "on the City of X site or one of your client sites for free")
    assert _partner(body) == []


def test_partner_must_name_the_client_site_when_known():
    body = PARTNER_BODY.replace("the City of X site you built", "a client site you built") \
                       .replace("on the City of X site", "on that site")
    assert any("does not name the client site" in p for p in _partner(body))
    assert not any("does not name" in p for p in _partner(body, built_for=None))


def test_your_homepage_is_fine_for_direct():
    assert not any("agency's own" in p for p in w.review_draft(
        "City of X note", GOOD_BODY, org="City of X", track="Direct", deadline=DEADLINE_50K))


HIRE_BODY = (
    "Hi Jordan,\n\nI'm Art Kislakov. I run OSIVEX, an accessibility testing firm in Boca "
    "Raton. As a DHS-certified Trusted Tester with Section 508 testing experience on federal "
    "government projects, I test by hand with JAWS, VoiceOver and ANDI.\n\n"
    "I'm available as a 1099 tester for Section 508 and WCAG 2.1 "
    "AA testing on your projects, including overflow work. Here's a sample of my reports: "
    "https://osivex.com/sample\n\nDo you bring on 1099 testers when projects pile up?"
)


def test_hire_may_say_wcag_but_not_criterion_numbers():
    assert w.review_draft("1099 tester for Acme", HIRE_BODY, org="Acme", track="Hire-1099",
                          deadline="") == []
    body = HIRE_BODY.replace("WCAG 2.1 AA testing", "WCAG 2.1 AA testing (e.g. 1.4.3)")
    assert any("criterion number" in p for p in w.review_draft("s", body, track="Hire-1099"))


def test_direct_still_may_not_say_wcag():
    body = GOOD_BODY.replace("The dropdown", "Under WCAG the dropdown")
    assert any("WCAG" in p for p in w.review_draft("s", body, track="Direct"))


@pytest.mark.parametrize("track", ["Hire-1099", "Hire-W2", "Direct"])
def test_nvda_is_flagged(track):
    body = HIRE_BODY.replace("JAWS, VoiceOver and ANDI", "JAWS, NVDA, VoiceOver and ANDI")
    assert any("NVDA" in p for p in w.review_draft("s", body, track=track))


def test_hire_prompts_list_only_the_tools_art_uses():
    for track in ("Hire-1099", "Hire-W2"):
        prompt_text = w.system_prompt(track)
        assert "JAWS, VoiceOver and ANDI" in prompt_text
        assert "NVDA" not in prompt_text.replace("never NVDA", "")


@pytest.mark.parametrize("text", ["a small accessibility testing firm",
                                  "a small firm", "a small testing company"])
def test_small_is_flagged(text):
    body = GOOD_BODY.replace("an accessibility testing firm", text)
    assert any("small" in p for p in w.review_draft("s", body, track="Direct"))
    assert "small" not in w.INTRO


def test_small_in_other_words_is_fine():
    body = GOOD_BODY.replace("The dropdown also", "A small dropdown also")
    assert not any("small" in p for p in w.review_draft("s", body, track="Direct"))


# Regulatory sentence only when the facts are known.
NEUTRAL_BODY = GOOD_BODY.replace(
    "The DOJ's ADA Title II web rule has a compliance date of April 26, 2027 for cities "
    "your size.", "Many public agencies are reviewing their websites for accessibility.")


def test_known_facts_allow_the_compliance_date():
    assert w.regulatory_problems(GOOD_BODY, DEADLINE_50K) == []


@pytest.mark.parametrize("segment,population,employees", [
    ("City", None, None), ("Clinic", None, None), ("Clinic", None, "under-15")])
def test_unknown_facts_reject_any_legal_claim_or_date(segment, population, employees):
    deadline = w.deadline_fact("Direct", segment, population, employees)
    assert deadline == ""
    assert any("without known facts" in p for p in w.regulatory_problems(GOOD_BODY, deadline))
    assert w.regulatory_problems(NEUTRAL_BODY, deadline) == []


@pytest.mark.parametrize("claim", ["The ADA requires accessible websites.",
                                   "Section 504 applies to clinics like yours.",
                                   "There is a deadline coming up.",
                                   "This is required by law.",
                                   "Many clinics are updating sites in 2027."])
def test_each_kind_of_claim_is_caught_without_facts(claim):
    body = NEUTRAL_BODY.replace("Many public agencies are reviewing their websites for "
                                "accessibility.", claim)
    assert w.regulatory_problems(body, "")


def test_clinic_under_15_with_the_hhs_date_is_flagged():
    body = GOOD_BODY.replace(
        "The DOJ's ADA Title II web rule has a compliance date of April 26, 2027 for cities "
        "your size.", "The HHS Section 504 rule has a compliance date of May 11, 2028.")
    deadline = w.deadline_fact("Direct", "Clinic", None, "under-15")
    assert w.regulatory_problems(body, deadline)


def test_known_facts_reject_a_different_date():
    body = GOOD_BODY.replace("April 26, 2027", "April 26, 2028")
    assert any("not the compliance date" in p
               for p in w.regulatory_problems(body, DEADLINE_50K))


def test_review_without_deadline_skips_the_regulatory_check():
    assert w.regulatory_problems(GOOD_BODY, None) == []


def test_write_checks_the_regulatory_sentence():
    c = StubClient({"subject": "x", "body": GOOD_BODY})
    d = w.write("City of X", "Direct", "City", CHECK, client=c, population=None)
    assert any("without known facts" in p for p in d.problems)
    d = w.write("City of X", "Direct", "City", CHECK, client=StubClient(
        {"subject": "x", "body": GOOD_BODY}), population="50k+")
    assert not any("known facts" in p or "compliance date" in p for p in d.problems)


def test_write_checks_partner_site_wording():
    c = StubClient({"subject": "Note on the City of X site, for Acme",
                    "body": PARTNER_BODY.replace("the City of X site you built",
                                                 "your homepage")})
    d = w.write("Acme", "Partner", "Web agency", CHECK, client=c, built_for="City of X")
    assert any("agency's own" in p for p in d.problems)


def test_prompts_carry_the_new_rules():
    direct, partner = w.system_prompt("Direct"), w.system_prompt("Partner")
    assert "neutral_line" in direct and "small" not in w.STYLE_EXAMPLE
    assert "site you built" in partner and "never \"your homepage\"" in partner
    assert "Would that be useful?" not in w.STYLE_EXAMPLE
