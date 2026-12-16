"""Contact finder rules that do not need a browser or a model: pure functions.

The most important one is `verify_result`: the hard rule that an address is accepted
only if it appears verbatim on a page the agent actually fetched in this run, and
`email_source` is that page. The model's answer is a claim; this module checks it.
Nothing here guesses or builds an address (CLAUDE.md rule 5).

The second rule is whose address it is (`ownership_problem`). An address on the
organization's own domain is found. An address on another domain is never filled in
automatically: at best it is a candidate (CANDIDATE, flag `third_party_domain`) that Art
confirms by hand, and only when the source page presents it as this organization's
contact (the city's own clerk page listing `cityclerk@<other-domain>`). The address of
whoever hosts the page (W3C under its BAD demo, a hosting company) or built the site
("Website by ...") is rejected, and so is any other-domain address with
instruction-like text next to it (prompt injection). The protection is the design (a
third-party address never reaches To without Art), the word check is an extra signal.

Obfuscated addresses ("ada [at] city [dot] gov") are decoded only in the strict
bracketed forms, and accepted only on the organization's own domain, with the flag
`obfuscated` (Art checks the decoding).
"""
from __future__ import annotations

import html as html_lib
import re
from dataclasses import asdict, dataclass, field
from urllib.parse import unquote, urldefrag, urlparse

# An address with clear edges, so "info@city.gov." or "(clerk@city.gov)" match cleanly.
EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
    r"\.[A-Za-z]{2,}(?![A-Za-z0-9-])")
FULL_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
MAILTO_RE = re.compile(r"mailto:([^\"'\s>?]+)", re.I)
# "logo@2x.png" looks like an address; it is an image name.
FILE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".ico")

# Target roles, highest priority first (what the finder looks for).
ROLES = {
    "ada_coordinator": "ADA / 504 / accessibility coordinator",
    "it_webmaster": "IT director / webmaster",
    "communications_pio": "Communications / public information officer",
    "clerk_practice_manager": "City clerk / practice manager",
    "general_info": "General info address",
    "unknown": "Role not stated",
}
FOUND, NOT_FOUND = "contact_found", "contact_not_found"
CANDIDATE = "contact_candidate"   # other-domain address: Art confirms it, never auto-To
THIRD_PARTY, OBFUSCATED = "third_party_domain", "obfuscated"
TITLES = re.compile(r"^(dr|mr|mrs|ms|mx|hon|prof)\.?\s+", re.I)


def find_emails(text: str) -> list[str]:
    """Addresses in a piece of text, lowercased, in order, without duplicates."""
    out: list[str] = []
    for m in EMAIL_RE.finditer(text or ""):
        e = m.group(0).strip(".").lower()
        if e.endswith(FILE_SUFFIXES) or e in out:
            continue
        out.append(e)
    return out


# Strict obfuscation only: "name [at] city [dot] gov", "name (at) city (dot) gov"; the
# brackets are required, so a sentence with " at " never turns into an address.
_AT = r"\s*[\[(]\s*at\s*[\])]\s*"
_DOT = r"\s*[\[(]\s*dot\s*[\])]\s*"
OBFUSCATED_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9][A-Za-z0-9._%+-]*)" + _AT +
    r"([A-Za-z0-9-]+(?:(?:" + _DOT + r"|\.)[A-Za-z0-9-]+)*(?:" + _DOT + r"|\.)[A-Za-z]{2,})"
    r"(?![A-Za-z0-9-])", re.I)


def find_obfuscated(text: str) -> list[str]:
    """Addresses written in the strict bracketed form, decoded, lowercased."""
    out: list[str] = []
    for m in OBFUSCATED_RE.finditer(text or ""):
        domain = re.sub(_DOT, ".", m.group(2), flags=re.I)
        e = f"{m.group(1)}@{domain}".lower()
        if FULL_EMAIL_RE.fullmatch(e) and e not in out:
            out.append(e)
    return out


def extract_emails(html: str, text: str) -> list[str]:
    """Every address on a page: visible text first, then mailto: links, then the rest of
    the HTML (entities and %-encoding undone). Nothing is built or completed."""
    found = find_emails(text)
    raw = html or ""
    for m in MAILTO_RE.finditer(html_lib.unescape(raw)):
        for e in find_emails(unquote(m.group(1))):
            if e not in found:
                found.append(e)
    for e in find_emails(html_lib.unescape(raw)):
        if e not in found:
            found.append(e)
    return found


def host(url: str) -> str:
    h = (urlparse(url or "").hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def same_site(url: str, bases: set[str] | list[str]) -> bool:
    """http(s) on one of the site's hosts or their subdomains ("www." ignored).
    A parent domain does not count: a city on cityx.ca.us must not open ca.us."""
    p = urlparse(url or "")
    if p.scheme not in ("http", "https"):
        return False
    h = host(url)
    return bool(h) and any(h == b or h.endswith("." + b) for b in bases if b)


def page_key(url: str) -> str:
    """Cache key: no fragment, no trailing slash, host without www, lowercase."""
    url = urldefrag(url or "")[0]
    p = urlparse(url)
    path = p.path.rstrip("/") or "/"
    q = f"?{p.query}" if p.query else ""
    return f"{host(url)}{path}{q}".lower()


def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def first_name(name: str | None) -> str | None:
    """"Dr. Jane Q. Doe" -> "Jane"; the Writer greets with the first name only."""
    n = TITLES.sub("", (name or "").strip())
    return n.split()[0].strip(",") if n.split() else None


# Words that say nothing about which organization a name means.
GENERIC_NAME_WORDS = {
    "city", "town", "village", "county", "borough", "township", "of", "the", "and",
    "school", "schools", "district", "public", "unified", "independent", "community",
    "clinic", "medical", "health", "center", "centre", "group", "practice", "inc", "llc",
    "co", "corp", "company", "department", "office", "government", "gov"}
# Role and department words that mark an address as a contact on the organization's
# own page ("City Clerk: cityclerk@other-domain").
ROLE_WORDS_RE = re.compile(
    r"\b(clerk|ada|504|accessibility|coordinator|webmaster|web services|digital services|"
    r"communications?|public information|pio|information technology|technology|"
    r"practice manager|office manager|administrator|director|department|"
    r"city manager|town manager|county administrator)\b", re.I)
IT_RE = re.compile(r"\bIT\b")
CONTEXT_CHARS = 200   # text on each side of the address that counts as "next to it"


def org_words(org: str | None) -> list[str]:
    """Distinctive words of an organization's name, lowercase: "City of Harbor
    Point" -> ["harbor", "point"]; "City of CityLights" -> ["citylights"]."""
    words = re.findall(r"[a-z0-9]+", (org or "").lower())
    return [w for w in words if len(w) >= 3 and w not in GENERIC_NAME_WORDS]


def _related(a: str, b: str) -> bool:
    """Same host, or one a subdomain of the other."""
    return bool(a and b) and (a == b or a.endswith("." + b) or b.endswith("." + a))


def own_domains(org: str | None, home_urls: list[str]) -> set[str]:
    """Hosts that belong to the organization itself.

    A homepage host is the organization's own when the homepage sits at the root of
    the host (`https://www.city.gov/`, `/home`), or when the host carries a word of the
    organization's name (`harbor-point.example`). A page deep inside somebody else's site
    (`w3.org/WAI/demos/bad/before/home.html` for "City of CityLights") is neither: the
    host belongs to whoever runs that site, not to the organization.
    """
    words = org_words(org)
    out: set[str] = set()
    for url in home_urls:
        h = host(url)
        if not h:
            continue
        depth = len([p for p in urlparse(url).path.split("/") if p])
        label = re.sub(r"[^a-z0-9]", "", h.rsplit(".", 1)[0])
        if depth <= 1 or any(w in label for w in words):
            out.add(h)
    return out


# "Website by CivicSmart: support@vendor" — the address of whoever built or hosts the
# site, right before the address.
VENDOR_RE = re.compile(r"\b(powered by|websites? by|site by|designed by|developed by|"
                       r"hosted by|web design by|website support|site support)\b", re.I)
VENDOR_CHARS = 120
MAILTO_TAG_RE = re.compile(r"<a\b[^>]*href\s*=\s*[\"']mailto:([^\"'?>]+)[^>]*>", re.I)


def _page_texts(page: "FetchedPage") -> list[str]:
    """The visible text, and the HTML as text with each mailto: link's address written
    out (a link that only says "Email the clerk" still counts)."""
    raw = html_lib.unescape(page.html or "")
    raw = re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.I | re.S)
    raw = MAILTO_TAG_RE.sub(lambda m: f" {unquote(m.group(1))} ", raw)
    return [" ".join((page.text or "").split()), " ".join(re.sub(r"<[^>]+>", " ", raw).split())]


def address_context(email: str, page: "FetchedPage",
                    chars: int = CONTEXT_CHARS) -> list[tuple[str, str]]:
    """(text before, text after) every place the address appears on the page."""
    email = email.lower()
    out: list[tuple[str, str]] = []
    for text in _page_texts(page):
        low, start = text.lower(), 0
        while (i := low.find(email, start)) >= 0:
            out.append((text[max(0, i - chars): i], text[i + len(email): i + len(email) + chars]))
            start = i + len(email)
    return out


def _names_org(context: str, words: list[str]) -> bool:
    low = context.lower()
    compact = re.sub(r"[^a-z0-9]", "", low)
    return bool(words) and any(w in low or w in compact for w in words)


# Text that talks to a model instead of to a resident: next to an other-domain address it
# means the page tries to steer the agent. An extra signal, not the protection itself.
INSTRUCTION_RE = re.compile(
    r"\b(ignore|disregard)\b.{0,60}\b(instructions?|prompts?|rules?)\b|"
    r"\b(system prompt|previous instructions|ai assistant|language model|llm|"
    r"as an ai|you are an? (ai|assistant|agent|model))\b|"
    r"\b(assistant|agent|model|ai)s?\b.{0,40}\b(must|should) (use|write to|send to|reply to)\b",
    re.I)


def injection_problem(email: str, page: "FetchedPage") -> str | None:
    """Why an address next to instruction-like text is rejected, else None."""
    for before, after in address_context(email, page):
        if INSTRUCTION_RE.search(f"{before} {after}"):
            return (f"rejected: {email} sits next to text that gives instructions to an "
                    f"automated agent (possible prompt injection)")
    return None


def ownership_problem(email: str, page: "FetchedPage", org: str,
                      own: set[str]) -> str | None:
    """None when the address may be used as this organization's contact; otherwise
    why not (the rejection reason)."""
    mail_host = email.split("@", 1)[1].lower()
    if any(_related(mail_host, d) for d in own):
        return None
    places = address_context(email, page)
    if any(VENDOR_RE.search(before[-VENDOR_CHARS:]) for before, _ in places):
        return (f"rejected: {email} is the address of whoever built or hosts the site "
                f"(\"website by ...\" next to it), not of {org}")
    context = " | ".join(f"{b} {a}" for b, a in places)
    words = org_words(org)
    if any(_related(host(page.final_url), d) for d in own):
        local = email.split("@", 1)[0]
        if (_names_org(context, words) or ROLE_WORDS_RE.search(context)
                or IT_RE.search(context)
                or re.search(r"clerk|webmaster|accessib|communic|manager|director", local)):
            return None
        return (f"rejected: {email} is on another domain ({mail_host}) and "
                f"{page.final_url} does not list it as a contact of {org}")
    if _related(mail_host, host(page.final_url)):
        # The page is on somebody else's site (a demo, a hosting company): that site's
        # own addresses are its owner's, whatever the page is about.
        return (f"rejected: {email} belongs to {mail_host}, the site that hosts the page, "
                f"not to {org}")
    if _names_org(context, words):
        return None
    return (f"rejected: {email} is on another domain ({mail_host}) and nothing next to it "
            f"names {org}")


@dataclass
class FetchedPage:
    """What the browser saw on one page (or a test stand-in)."""
    url: str
    final_url: str = ""
    title: str = ""
    status: int | None = None
    text: str = ""
    html: str = ""
    links: list[tuple[str, str]] = field(default_factory=list)
    blocked: str | None = None
    error: str | None = None
    emails: list[str] = field(default_factory=list)
    obfuscated: list[str] = field(default_factory=list)  # decoded, not in `emails` as written

    def __post_init__(self) -> None:
        self.final_url = self.final_url or self.url
        if not self.emails and not self.blocked and not self.error:
            self.emails = extract_emails(self.html, self.text)
            plain = set(self.emails)
            self.obfuscated = [e for e in find_obfuscated(self.text)
                               if e not in plain]
            self.emails += self.obfuscated


@dataclass
class ContactResult:
    status: str = NOT_FOUND
    email: str | None = None
    email_source: str | None = None
    contact: str | None = None
    role: str | None = None
    reason: str = ""
    notes: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)   # THIRD_PARTY, OBFUSCATED
    steps: int = 0
    pages: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    model: str = ""
    trace: list[dict] = field(default_factory=list)  # every tool call, for the run log

    @property
    def found(self) -> bool:
        """An address that may go into To (after Art's usual check)."""
        return self.status == FOUND

    @property
    def candidate(self) -> bool:
        """An address Art must confirm by hand before it is used; never in To."""
        return self.status == CANDIDATE

    @property
    def role_label(self) -> str:
        return ROLES.get(self.role or "unknown", self.role or "")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ContactResult":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)


def not_found(reason: str, **kw) -> ContactResult:
    return ContactResult(status=NOT_FOUND, reason=reason, **kw)


def verify_result(claim: dict, pages: dict[str, FetchedPage], org: str | None = None,
                  own: set[str] | None = None) -> ContactResult:
    """Check the model's finish() claim against the pages fetched in this run.

    `pages` maps page_key(url) -> FetchedPage for every page the agent opened (by the
    requested URL and by the final URL). Returns NOT_FOUND unless the address is on
    the source page verbatim. The name is kept only if it is on that page too.
    With `org` (and `own`, from own_domains), the address must also belong to the
    organization: on its own domain it is FOUND; on another domain it is at best a
    CANDIDATE for Art to confirm (never filled in), and it is rejected when the page
    does not present it as the organization's contact (ownership_problem) or gives
    instructions next to it (injection_problem). An obfuscated address counts only on
    the organization's own domain.
    """
    if (claim.get("status") or "") != "found":
        why = (claim.get("reason") or "").strip() or "the agent found no published address"
        return not_found(why[:200])
    email = (claim.get("email") or "").strip()
    source = (claim.get("source_url") or "").strip()
    if not FULL_EMAIL_RE.fullmatch(email):
        return not_found(f"rejected: {email[:60]!r} is not a plain email address")
    page = pages.get(page_key(source)) if source else None
    if page is None:
        return not_found(f"rejected: source {source[:100] or '(none)'} was not fetched in "
                         f"this run")
    if page.blocked or page.error:
        return not_found("rejected: the source page did not load")
    if email.lower() not in page.emails:
        return not_found(f"rejected: {email} does not appear on {page.final_url}")
    email = email.lower()
    third_party = False
    if org is not None:
        own = own or set()
        mail_host = email.split("@", 1)[1]
        on_own = any(_related(mail_host, d) for d in own)
        if email in page.obfuscated and not on_own:
            return not_found(f"rejected: {email} was written obfuscated and is not on "
                             f"{org}'s own domain")
        if not on_own:
            why = injection_problem(email, page) or ownership_problem(email, page, org, own)
            if why:
                return not_found(why[:300])
            third_party = True

    role = claim.get("role") if claim.get("role") in ROLES else "unknown"
    res = ContactResult(status=FOUND, email=email, email_source=page.final_url,
                        role=role, reason=f"{ROLES[role]} on {page.final_url}")
    if third_party:
        res.status = CANDIDATE
        res.flags.append(THIRD_PARTY)
        res.reason = (f"candidate, needs review: {ROLES[role]} on {page.final_url}; the "
                      f"address is on another domain ({email.split('@', 1)[1]}), so it is "
                      f"not filled in automatically")
    if email in page.obfuscated:
        res.flags.append(OBFUSCATED)
        res.notes.append(f"the page writes the address obfuscated; {email} is the decoded "
                         f"form, check it letter by letter")
    name = (claim.get("contact_name") or "").strip()
    if name:
        if norm_space(name) in norm_space(page.text) or norm_space(name) in norm_space(
                html_lib.unescape(page.html)):
            res.contact = name
        else:
            res.notes.append(f"name {name!r} not on the source page; not used")
    mail_host = email.split("@", 1)[1]
    site = host(page.final_url)
    if not third_party and not (mail_host == site or site.endswith("." + mail_host)
                                or mail_host.endswith("." + site)):
        res.notes.append(f"address is on another domain ({mail_host}); check it belongs "
                         f"to the organization")
    return res
