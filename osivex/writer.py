"""Writer: turn findings into a short personal email DRAFT, one template per Track.

Never sends anything. Output is a draft for Art to review, verify in ANDI,
and send manually. Every draft is checked in code (banned words, links, WCAG
numbers, length, prices); problems go to the top of the VERIFY checklist.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Callable

import anthropic

from osivex.retry import call_with_retry

MODEL = os.getenv("OSIVEX_MODEL") or "claude-sonnet-5-5"
MAX_TOKENS = 16000
EFFORT = os.getenv("OSIVEX_EFFORT") or "low"  # low | medium | high
# Short links on our own domain. The audits page goes ONLY in the signature,
# the sample report is the only link allowed in the body (plus the video).
A11Y_URL = os.getenv("OSIVEX_A11Y_URL") or "https://osivex.com/audits"
SAMPLE_URL = os.getenv("OSIVEX_SAMPLE_URL") or "https://osivex.com/sample"

TRACKS = ["Direct", "Partner", "Hire-1099", "Hire-C2C", "Hire-W2"]
CHECKER_TRACKS = {"Direct", "Partner"}       # these need site findings
HIRE_TRACKS = {"Hire-1099", "Hire-C2C", "Hire-W2"}
DISABLED_TRACKS = {  # CLAUDE.md rule 14
    "Hire-C2C": "Hire-C2C is disabled until the OSIVEX LLC is registered (planned 2027-01-01).",
}
POPULATIONS = ["50k+", "under-50k"]
EMPLOYEES = ["15+", "under-15"]
ADA_SEGMENTS = {"City", "County", "School district"}

WORDS_MIN, WORDS_MAX = 70, 110

# No "small" (Art, 2026-12-14): it undersells the offer. review_draft flags it.
INTRO = "I run OSIVEX, an accessibility testing firm in Boca Raton."
# The tools Art actually uses (Mac: VoiceOver; ANDI; JAWS). Never NVDA (Art does not
# use it); review_draft flags it.
TOOLS = "JAWS, VoiceOver and ANDI"
QUALIFICATION = ("As a DHS-certified Trusted Tester with Section 508 testing experience "
                 "on federal government projects")

# CAN-SPAM (rule 7): the full postal address (P.O. Box or virtual) comes from
# OSIVEX_POSTAL_ADDRESS. Until it is set the signature says only "Boca Raton, FL" and
# every Gmail draft starts with a NOT READY TO SEND line (osivex/gmail_drafts.py).
DEFAULT_LOCATION = "Boca Raton, FL"


def osivex_signature(postal_address: str | None = None) -> str:
    address = (postal_address if postal_address is not None
               else (os.getenv("OSIVEX_POSTAL_ADDRESS") or "")).strip() or DEFAULT_LOCATION
    return (f"Art Kislakov, DHS-Certified Trusted Tester\n"
            f"OSIVEX | Website Accessibility Audits\n"
            f"{A11Y_URL}\n"
            f"{address}\n"
            f"Not the right person? Just reply \"stop\" and I won't follow up.")


SIGNATURE_OSIVEX = osivex_signature()

# "FL 33431", "FL 33431-1234" or "P.O. Box 123": a postal address, not just a city.
POSTAL_RE = re.compile(r"\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b|(?i:\bP\.?\s*O\.?\s*Box\s+\d+)")


def has_postal_address(signature: str) -> bool:
    """True when the signature carries a full postal address (rule 7)."""
    return bool(POSTAL_RE.search(signature or ""))

# Hire-W2 goes from Art's personal Gmail: a personal signature, no company pitch.
SIGNATURE_PERSONAL = """Art Kislakov, DHS-Certified Trusted Tester
Not the right person? Just reply "stop" and I won't follow up."""


def signature_for(track: str) -> str:
    return SIGNATURE_PERSONAL if track == "Hire-W2" else osivex_signature()


# What a screen reader / low-vision user actually experiences, per axe rule.
# The model gets these instead of rule ids or WCAG numbers.
PLAIN_ISSUE = {
    "link-name": 'some links are announced only as "link", so a screen reader user '
                 "can't tell where they lead",
    "label": "some form fields have no label, so a screen reader user hears an empty "
             '"edit text" and has to guess what to type',
    "select-name": "a dropdown has no label, so a screen reader announces it without "
                   "saying what it is for",
    "button-name": 'some buttons are announced only as "button", with no hint of what '
                   "they do",
    "input-image-alt": "an image button has no text, so a screen reader user can't tell "
                       "what it does",
    "color-contrast": "some text has low contrast and is hard to read for people with "
                      "low vision",
    "image-alt": "some meaningful images have no text description, so a screen reader "
                 "reads a file name or skips them",
    "html-has-lang": "the page doesn't declare its language, so a screen reader may "
                     "read it with the wrong pronunciation",
    "document-title": "the page has no title, so a screen reader user can't tell which "
                      "page or tab they are on",
    "frame-title": "an embedded frame has no title, so a screen reader user can't tell "
                   "what's inside it",
}


def deadline_fact(track: str, segment: str, population: str | None,
                  employees: str | None = None) -> str:
    """One deadline sentence the model may use, or "" if the facts are not known.

    Only when the facts are known (Art, 2026-12-14): a public entity with a known
    population gets the ADA Title II date; a clinic gets the HHS Section 504 date only
    when 15+ employees is known. Anything else gets no date and no legal claim; the
    model may use `neutral_line` instead.
    """
    if track != "Direct":
        return ""
    if segment in ADA_SEGMENTS:
        if population == "50k+":
            return ("The DOJ's ADA Title II web rule has a compliance date of April 26, 2027 "
                    "for public entities serving 50,000 or more people.")
        if population == "under-50k":
            return ("The DOJ's ADA Title II web rule has a compliance date of April 26, 2028 "
                    "for public entities serving fewer than 50,000 people.")
        return ""  # unknown population: say nothing rather than guess
    if segment == "Clinic":
        if employees == "15+":
            return ("The HHS Section 504 rule has a compliance date of May 11, 2027 for "
                    "providers with 15 or more employees that receive federal funds "
                    "(such as Medicare or Medicaid).")
        # Under 15 or unknown staff size: whether and when the rule applies depends on
        # facts we do not have (federal funds, staff size), so no date at all.
        return ""
    return ""


def neutral_line(track: str, segment: str) -> str:
    """A context sentence with no date and no legal claim, for Direct emails whose
    deadline_fact is empty. "" for other tracks."""
    if track != "Direct":
        return ""
    if segment == "Clinic":
        return "Many healthcare providers are reviewing their websites for accessibility."
    return "Many public agencies are reviewing their websites for accessibility."


def amount_word(count: int) -> str:
    """axe counts are unverified (e.g. "more" arrows counted as links): no exact numbers."""
    if count <= 1:
        return "one"
    return "a few" if count <= 3 else "several"


def subject_for(track: str, org: str, on_homepage: bool = True) -> str | None:
    """Fixed subject for Direct: names the organization. None = the model writes it.

    "homepage" only when every finding in the email is on the homepage; otherwise
    "website", so the subject never points to the wrong page.
    """
    if track != "Direct" or not org.strip():
        return None
    name = org.strip()
    the = "" if name.lower().startswith("the ") else "the "
    where = "homepage" if on_homepage else "website"
    return f"A quick accessibility note on {the}{name} {where}"


EMAIL_FINDINGS = 1  # how many findings go into the email body


def email_findings(video_url: str | None, deadline: str | None) -> int:
    """One finding per email (Art, 2026-12-14, after the draft eval: two findings made
    Direct and Partner emails run past 110 words). The other findings stay in the
    VERIFY list and go into the free 3-page report. Arguments kept for callers."""
    return EMAIL_FINDINGS


def finding_page(f: dict, check_result: dict) -> str:
    """The page a finding's first example came from (homepage for Stage 1 results)."""
    ex = f.get("examples") or [{}]
    return f.get("page") or ex[0].get("page") or check_result.get("final_url", "")


def findings_on_homepage(check_result: dict | None, n: int = EMAIL_FINDINGS) -> bool:
    if not check_result:
        return True
    home = check_result.get("final_url", "")
    return all(finding_page(f, check_result) == home
               for f in check_result.get("findings", [])[:n])


STYLE_EXAMPLE = """Subject: A quick accessibility note on the [Org] homepage

Hello,

I run OSIVEX, an accessibility testing firm in Boca Raton. On your homepage, the main navigation links are announced only as "link", so a blind resident can't tell where they lead.

I recorded a 30-second clip of what that sounds like: [video link]

The DOJ's ADA Title II web rule has a compliance date of April 26, 2027 for cities your size.

I'm a DHS-certified Trusted Tester with Section 508 testing experience on federal government projects, and I write short plain-language reports like this sample: osivex.com/sample. If you'd like, I can check three key pages for free and send you what I find."""

COMMON_RULES = f"""You write short cold emails for Art Kislakov. Art is a manual web
accessibility tester and a DHS-certified Trusted Tester. Write in the first person.

Rules for every email:
- Plain text only, {WORDS_MIN}-{WORDS_MAX} words in the body. No markdown, no bullets.
  Separate paragraphs with exactly one empty line.
- Help, not threat. Calm, peer-to-peer. NEVER use: lawsuit, sued, violation,
  non-compliant, illegal, or any "guarantee". No prices, no rates, no costs.
- No WCAG criterion numbers (like 1.1.1) and no rule ids, ever. Direct and Partner:
  no jargon at all (not even the word WCAG, no tool names such as axe or ANDI);
  describe in human words what a screen reader user hears or experiences.
- Never call OSIVEX "small".
- Links in the body: at most ONE, the sample_report, written exactly as given; plus
  the video_url only if it is provided. Never write the audits page, the homepage or
  any other link in the body (the audits page is already in the signature).
- If video_url is null, leave out any sentence about a clip or recording.
- Use deadline_fact only if it is not empty, at most once, with the exact date and
  the words "compliance date". Never write other dates. If deadline_fact is empty,
  do NOT mention any law, rule, regulation, ADA, Section 504, compliance date or
  deadline; use neutral_line instead (if given) or nothing.
- Never invent facts about the organization, people, numbers or pages that are not
  in the input.
- Each finding has found_on_homepage and found_on_title. Say where it is in human
  words, never the page URL. Direct: "your homepage" only if found_on_homepage is
  true, otherwise name the page from its title (e.g. "your online bill pay page").
  Partner: the site belongs to the agency's CLIENT, so never "your homepage",
  "your page" or "your site"; write "the <built_for> site you built", "the
  <built_for> homepage" or "the enrollment page on the <built_for> site".
- End with one soft call to action that fits THIS email (the person, the track,
  whether there is a video). Vary it; do not default to "Would that be useful?".
  Examples: "If you'd like, I can check three key pages for free and send you what
  I find." / "Happy to run the same check on three key pages for free, if it helps."
- Never state an exact number of issues, links, images or fields: the counts are not
  verified. Use the given "amount" word ("several", "a few") or just "a" / "the"
  for a single item. "3 key pages" in the offer is fine.
- Greeting: "Hello," or "Hi <contact_first_name>," if a name is given.
- Do NOT include a signature; it is appended automatically.

Return ONLY JSON: {{"subject": "...", "body": "..."}}. Subject: short, no clickbait,
and it must contain the organization name exactly as given."""

TRACK_TEMPLATES = {
    "Direct": f"""Track: Direct (a city, county, school district or clinic about its own website).
Short paragraphs, in this order (each numbered item is its own paragraph):
1) Who I am, one sentence: "{INTRO}" Then the ONE finding on THEIR page, in human
   words (what a resident or patient using a screen reader hears), as ONE sentence
   of at most 20 words.
2) The video sentence, only if video_url is given.
3) The deadline_fact as its own short paragraph; if it is empty, the neutral_line
   (or skip this paragraph).
4) The qualification ("{QUALIFICATION}") with the sample_report link, then the offer
   of a free check of 3 key pages as the closing call to action.

Style example (a Direct email to a city). Use it for tone, structure and length
only. Do NOT copy it: write about THIS site and THESE findings.
---
{STYLE_EXAMPLE}
---""",
    "Partner": f"""Track: Partner (a web agency or studio). Offer white-label manual
accessibility audits they can resell or hand to their clients.
The site in the findings is their CLIENT's site (built_for), not theirs.
Subject: name the agency and the client site, e.g.
"Accessibility note on the <built_for> site, for <organization>".
Short paragraphs, in this order. Stay within the word limit: every sentence short.
1) Who I am, one sentence: "{INTRO}" Then the ONE finding: "While testing the
   <built_for> site you built, I noticed ..." (or "a client site you built" if
   built_for is null), one sentence of at most 20 words. Partner tone, no blame:
   at most a few words that it is common and easy to miss.
2) The video sentence, only if video_url is given.
3) The qualification ("{QUALIFICATION}") in one sentence. Only if there is no video,
   add that public-sector and healthcare clients increasingly ask for this testing.
4) The sample_report link and the offer as the closing call to action: a free check
   of 3 key pages on the <built_for> site (or another client site), white-label if
   they prefer.""",
    "Hire-1099": f"""Track: Hire-1099 (a Section 508 contractor or accessibility firm).
I offer myself as a 1099 accessibility tester for their projects. There are NO site
findings: do not mention problems on their website.
Structure, in this order:
1) Who I am: "I'm Art Kislakov. {INTRO}"
2) Experience in one or two sentences: "{QUALIFICATION}", manual testing with
   {TOOLS} (only these tools, never NVDA).
3) The offer: available as a 1099 tester for Section 508 / WCAG 2.1 AA testing on
   their projects, including overflow work. The word WCAG is fine here; criterion
   numbers are not.
4) Optionally the sample_report link as an example of my reports.
5) One short question that fits them, e.g. whether they bring on 1099 testers for
   overflow work.""",
    "Hire-W2": f"""Track: Hire-W2 (a federal contractor, health-IT or accessibility firm).
A personal note from Art asking them to keep him in mind for W2 accessibility tester
roles. There are NO site findings. Do not pitch OSIVEX services.
Structure, in this order:
1) Who I am: "I'm Art Kislakov, an accessibility tester based in Boca Raton."
2) Experience in one or two sentences: "{QUALIFICATION}", manual testing with
   {TOOLS} (only these tools, never NVDA).
3) Ask to be kept in mind for W2 accessibility / Section 508 tester roles.
4) Optionally the sample_report link as an example of my reports.
5) One short question, e.g. whether they have such roles open or coming up.""",
}


def system_prompt(track: str) -> str:
    key = "Hire-1099" if track == "Hire-C2C" else track
    return COMMON_RULES + "\n\n" + TRACK_TEMPLATES[key]


@dataclass
class Draft:
    subject: str
    body: str
    verify_checklist: list[str]
    signature: str = SIGNATURE_OSIVEX
    problems: list[str] = field(default_factory=list)  # review_draft results; empty = clean

    def as_text(self) -> str:
        checks = "\n".join(f"[ ] {c}" for c in self.verify_checklist)
        return (
            f"SUBJECT: {self.subject}\n\n{self.body}\n\n{self.signature}\n\n"
            f"---- VERIFY IN ANDI BEFORE SENDING (not part of email) ----\n{checks}\n"
        )


# Word-boundary patterns, so "issued" does not trip "sued".
BANNED = {
    "lawsuit": r"\blawsuits?\b",
    "sued": r"\bsued\b",
    "violation": r"\bviolations?\b",
    "non-compliant": r"\bnon-?compliant\b",
    "illegal": r"\billegal\b",
    "guarantee": r"\bguarantee[sd]?\b",
}
URL_RE = re.compile(
    r"(?:https?://|www\.)\S+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|gov|net|edu|us|io)(?:/\S*)?",
    re.I,
)
WCAG_RE = re.compile(r"\bWCAG\b|\b\d\.\d\.\d{1,2}\b", re.I)
CRITERION_RE = re.compile(r"\b\d\.\d\.\d{1,2}\b")  # Hire tracks: the word WCAG is fine
NVDA_RE = re.compile(r"\bNVDA\b", re.I)
SMALL_RE = re.compile(r"\bsmall\s+(?:[\w-]+\s+){0,3}?(?:firm|company|business|studio|shop)\b",
                      re.I)
# Partner: "your homepage", "your enrollment page"... about the CLIENT's site.
YOUR_SITE_RE = re.compile(
    r"\byour\s+((?:[\w'’-]+\s+){0,3}?)(?:home\s?page|web\s?site|site|page|form)s?\b", re.I)
# A legal claim or a date: allowed only with a known deadline_fact.
LEGAL_RE = re.compile(
    r"\bcompliance dates?\b|\bdeadlines?\b|\bTitle II\b|\bSection 504\b|\bADA\b|\bHHS\b|"
    r"\bDOJ\b|\bAmericans with Disabilities Act\b|\b(?:required|mandated) by (?:law|federal)|"
    r"\blaws? requires?\b|\blegally\b", re.I)
DATE_RE = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|"
    r"December)\s+\d{1,2},?\s+\d{4}\b|\b20\d\d\b")
_NUM = (r"\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
        r"thirteen|fourteen|fifteen|twenty|thirty|dozens?")
COUNT_RE = re.compile(
    rf"\b(?:{_NUM})\s+(?:[\w-]+\s+){{0,2}}?(?:links?|images?|pictures?|photos?|fields?|"
    r"buttons?|issues?|problems?|errors?|dropdowns?|menus?|headings?|forms?|items?|"
    r"places?|spots?|elements?|barriers?)\b",
    re.I,
)
OFFER_TRACKS = {"Direct", "Partner"}  # must offer the free check and link the sample
FREE_RE = re.compile(r"\bfree\b|\bno cost\b|\bat no charge\b", re.I)
THREE_PAGES_RE = re.compile(r"\b(?:3|three)\s+(?:[\w-]+\s+){0,2}?pages?\b", re.I)
PRICE_RE = re.compile(r"\$\s?\d|\b\d+\s?(?:usd|dollars)\b|\bper hour\b|/hr\b", re.I)


def banned_words(text: str) -> list[str]:
    return [w for w, pat in BANNED.items() if re.search(pat, text, re.I)]


def _norm(url: str) -> str:
    u = re.sub(r"^https?://", "", url.strip().rstrip(".,;:!?)\"'"), flags=re.I)
    return re.sub(r"^www\.", "", u, flags=re.I).rstrip("/").lower()


def body_links(body: str) -> list[str]:
    return [m.group(0).rstrip(".,;:!?)\"'") for m in URL_RE.finditer(body)]


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))


def exact_counts(text: str) -> list[str]:
    """Exact numbers of issues ("seven links", "33 images"). Unverified: not allowed."""
    return [m.group(0) for m in COUNT_RE.finditer(text)]


def has_offer(body: str) -> bool:
    """The one soft offer: a free check of 3 pages ("check 3 key pages for free")."""
    return bool(FREE_RE.search(body) and THREE_PAGES_RE.search(body))


def blank_line_problems(body: str) -> list[str]:
    """Paragraphs are separated by exactly one empty line; nothing before or after."""
    out = []
    if re.search(r"\n[ \t]*\n[ \t]*\n", body):
        out.append("More than one empty line in a row in the body")
    if body != body.strip():
        out.append("Empty lines or spaces at the start or end of the body")
    if re.search(r"[ \t]+\n", body):
        out.append("Spaces at the end of a line in the body")
    return out


def partner_site_problems(body: str, built_for: str | None) -> list[str]:
    """Partner: the site is the agency's client's. Never "your homepage / your page";
    name the client site when it is known."""
    out = []
    owned = [m.group(0) for m in YOUR_SITE_RE.finditer(body)
             if "client" not in m.group(1).lower()]
    if owned:
        out.append(f"Partner email calls the client's site the agency's own: "
                   f"{', '.join(owned)} (write 'the <client> site you built')")
    if built_for and built_for.strip().lower() not in body.lower():
        out.append(f"Partner email does not name the client site ({built_for})")
    return out


def regulatory_problems(body: str, deadline: str | None) -> list[str]:
    """A legal claim or a date only when the facts are known (deadline_fact not
    empty), and then only the date of that fact. deadline None = not checked."""
    if deadline is None:
        return []
    if not deadline:
        hits = [m.group(0) for m in LEGAL_RE.finditer(body)]
        hits += [m.group(0) for m in DATE_RE.finditer(body)]
        return [f"Legal claim or date without known facts: {', '.join(hits)} "
                f"(no population / 15+ employees given: use the neutral line)"] if hits else []
    allowed = {m.group(0) for m in DATE_RE.finditer(deadline)}
    other = [m.group(0) for m in DATE_RE.finditer(body) if m.group(0) not in allowed]
    return [f"Date in the body that is not the compliance date: {', '.join(other)}"] if other else []


def review_draft(subject: str, body: str, video_url: str | None = None,
                 org: str | None = None, track: str | None = None,
                 built_for: str | None = None, deadline: str | None = None) -> list[str]:
    """Rule checks on a finished draft. Returns problems; empty list = clean.
    With `track` Direct or Partner, the free 3-page offer and the sample report link
    are required. `deadline` is the deadline_fact the draft was written with ("" =
    facts unknown, so no legal claim or date); None skips that check."""
    problems = []
    if track == "Partner":
        problems += partner_site_problems(body, built_for)
    problems += regulatory_problems(body, deadline)
    if NVDA_RE.search(body):
        problems.append("Names NVDA, which Art does not use (tools: JAWS, VoiceOver, ANDI)")
    if SMALL_RE.search(body):
        problems.append("Calls OSIVEX small (dropped from the intro)")
    if track in OFFER_TRACKS:
        if not has_offer(body):
            problems.append("No offer of a free check of 3 pages in the body")
        if _norm(SAMPLE_URL) not in [_norm(l) for l in body_links(body)]:
            problems.append(f"No sample report link ({SAMPLE_URL}) in the body")
    problems += blank_line_problems(body)
    if org and org.strip().lower() not in subject.lower():
        problems.append(f"Subject does not name the organization ({org})")
    counts = exact_counts(body)
    if counts:
        problems.append(f"Exact counts in the body: {', '.join(counts)} "
                        f"(use 'several' / 'a few' unless confirmed in ANDI)")
    hits = banned_words(subject + " " + body)
    if hits:
        problems.append(f"Banned words: {', '.join(hits)}")

    video = _norm(video_url) if video_url else None
    links = [_norm(l) for l in body_links(body)]
    other = [l for l in links if l != video]
    bad = [l for l in other if l != _norm(SAMPLE_URL)]
    if bad:
        problems.append(f"Links not allowed in the body: {', '.join(bad)} "
                        f"(only {SAMPLE_URL} and the video)")
    if len(other) > 1:
        problems.append(f"{len(other)} links in the body besides the video (max 1)")

    if track in HIRE_TRACKS:
        if CRITERION_RE.search(body):
            problems.append("WCAG criterion number in the body (the word WCAG is fine)")
    elif WCAG_RE.search(body):
        problems.append("WCAG number in the body (keep them only in the VERIFY checklist)")
    if PRICE_RE.search(subject + " " + body):
        problems.append("Looks like a price (price is not decided yet)")
    n = word_count(body)
    if not WORDS_MIN <= n <= WORDS_MAX:
        problems.append(f"Body has {n} words (target {WORDS_MIN}-{WORDS_MAX})")
    return problems


def build_user_prompt(org: str, track: str, segment: str, contact_name: str | None,
                      check_result: dict | None, video_url: str | None = None,
                      population: str | None = None, built_for: str | None = None,
                      employees: str | None = None) -> str:
    deadline = deadline_fact(track, segment, population, employees)
    data: dict = {
        "organization": org,
        "track": track,
        "segment": segment,
        "contact_first_name": contact_name or None,
        "video_url": video_url or None,
        "deadline_fact": deadline,
        "sample_report": SAMPLE_URL,
    }
    if track == "Direct" and not deadline:
        data["neutral_line"] = neutral_line(track, segment)
    if track == "Partner":
        data["built_for"] = built_for or None
    if track in CHECKER_TRACKS and check_result:
        data["page_checked"] = check_result["final_url"]
        data["page_title"] = check_result["title"]
        # No WCAG numbers or rule ids here: they belong in the checklist only.
        titles = {pg.get("final_url"): pg.get("title", "")
                  for pg in check_result.get("pages", [])}
        home = check_result["final_url"]
        data["findings"] = []
        for f in check_result["findings"][:email_findings(video_url, deadline)]:
            page = finding_page(f, check_result)
            data["findings"].append({
                "what_the_user_experiences": PLAIN_ISSUE.get(f["rule_id"], f["help"]),
                "amount": amount_word(f["count"]),
                "example_html": f["examples"][0]["html"] if f["examples"] else "",
                "found_on_homepage": page == home,
                "found_on_title": check_result["title"] if page == home
                else titles.get(page, ""),
            })
    return json.dumps(data, indent=2)


def verify_checklist(track: str, check_result: dict | None, video_url: str | None,
                     segment: str, population: str | None,
                     employees: str | None = None) -> list[str]:
    items = []
    if track in CHECKER_TRACKS and check_result:
        for f in check_result["findings"]:
            sel = f["examples"][0]["selector"] if f["examples"] else "?"
            items.append(
                f"{f['help']} (WCAG {', '.join(f['wcag']) or 'n/a'}, x{f['count']}) "
                f"— page: {finding_page(f, check_result)} — selector: {sel}"
            )
        items.append("Remove any finding you could not confirm in ANDI; "
                     "if none is confirmed, skip this target")
    items.append("Contact email published by the organization itself (not guessed); "
                 "source URL saved")
    if track in CHECKER_TRACKS and not video_url:
        items.append("Record 20-40s VoiceOver video, upload (Drive/Loom), add link")
    if track == "Direct" and segment in ADA_SEGMENTS and not population:
        items.append("No --population given, so the email has no compliance date; "
                     "add it if you know the population")
    if track == "Direct" and segment == "Clinic" and not employees:
        items.append("No --employees given, so the email has no compliance date; "
                     "add --employees 15+ if you know the clinic has 15 or more")
    return items


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"Model did not return JSON: {text[:200]}")
    return json.loads(m.group(0))


def write(org: str, track: str, segment: str, check_result: dict | None = None,
          contact_name: str | None = None,
          client: anthropic.Anthropic | None = None,
          video_url: str | None = None, population: str | None = None,
          built_for: str | None = None, employees: str | None = None,
          sleep: Callable[[float], None] = time.sleep,
          log: Callable[[str], None] = print) -> Draft:
    """Ask Claude for a draft and run the rule checks on it.

    Temporary API errors are retried (osivex/retry.py); a permanent one raises
    FatalAPIError. A reply that is not usable JSON raises ValueError.
    """
    if track not in TRACKS:
        raise ValueError(f"Unknown track {track!r}; use one of {TRACKS}")
    if track in DISABLED_TRACKS:
        raise ValueError(DISABLED_TRACKS[track])
    if population is not None and population not in POPULATIONS:
        raise ValueError(f"population must be one of {POPULATIONS}")
    if employees is not None and employees not in EMPLOYEES:
        raise ValueError(f"employees must be one of {EMPLOYEES}")
    if track in CHECKER_TRACKS and not (check_result and check_result.get("findings")):
        raise ValueError("No findings to write about — skip this target.")
    if track in HIRE_TRACKS:
        video_url = None  # rule 12: videos only for Direct and Partner

    # Reads ANTHROPIC_API_KEY. SDK retries off: osivex/retry.py is the only retry layer.
    client = client or anthropic.Anthropic(max_retries=0)
    prompt = build_user_prompt(org, track, segment, contact_name, check_result, video_url,
                               population, built_for, employees)
    msg = call_with_retry(
        lambda: client.messages.create(
            model=MODEL,
            # Room for thinking plus a ~150-word JSON reply. With 2000 the model once
            # spent every token thinking and returned no text (LESSONS.md, Stage 3).
            max_tokens=MAX_TOKENS,
            # A short email needs little reasoning. Thinking cannot be switched off
            # on current models; effort is the lever.
            output_config={"effort": EFFORT},
            system=system_prompt(track),
            messages=[{"role": "user", "content": prompt}],
        ),
        sleep=sleep, log=log,
    )
    if getattr(msg, "stop_reason", None) == "max_tokens":
        raise ValueError(f"Model reply cut off at max_tokens={MAX_TOKENS} before the JSON "
                         f"was finished (OSIVEX_EFFORT={EFFORT})")
    # The reply may start with a thinking block: use only the text blocks.
    text_out = "".join(b.text for b in msg.content if b.type == "text")
    data = _parse_json(text_out)
    deadline = deadline_fact(track, segment, population, employees)
    n = email_findings(video_url, deadline)
    subject = (subject_for(track, org, findings_on_homepage(check_result, n))
               or data["subject"].strip())
    body = data["body"].strip()

    checklist = verify_checklist(track, check_result, video_url, segment, population,
                                 employees)
    problems = review_draft(subject, body, video_url, org, track,
                            built_for=built_for if track == "Partner" else None,
                            deadline=deadline)
    for p in reversed(problems):
        checklist.insert(0, f"!! {p} — fix before sending")
    return Draft(subject, body, checklist, signature_for(track), problems)
