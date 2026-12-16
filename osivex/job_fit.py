"""Job fit (Stage 7): rules only, pure functions, everything tunable in config/profile.toml.

    relevant(job)     worth scoring at all (title, or several specific description hits)
    job_type(job)     W2 | 1099 | C2C | contract | "" (unknown)
    clearance(job)    Public Trust | Secret | Top Secret | "background check" | ""
    is_remote(job)    True | False | None
    score(job)        0-100, with the matched skills and the rule-based fit_reason

The rule-based reason is written for every job. The model (osivex/job_reason.py) may
replace it for the top few; it never changes the score.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from osivex.job_sources import ROOT, Job

# The real profile (git-ignored) when it exists, else the fake example shipped in git.
PROFILE_REAL = ROOT / "config" / "profile.toml"
PROFILE_EXAMPLE = ROOT / "config" / "profile.example.toml"
PROFILE_FILE = PROFILE_REAL if PROFILE_REAL.exists() else PROFILE_EXAMPLE
CLEARANCE_ORDER = ["", "background check", "Public Trust", "Secret", "Top Secret"]


def _rx(patterns) -> list[re.Pattern]:
    return [re.compile(p, re.I) for p in patterns or []]


@dataclass
class Skill:
    name: str
    weight: int
    patterns: list[re.Pattern]

    def hit(self, text: str) -> bool:
        return any(p.search(text) for p in self.patterns)


@dataclass
class Profile:
    facts: list[str]
    clearance: str
    locations: list[str]
    remote_ok: bool
    skills: list[Skill]
    scoring: dict
    title: list[re.Pattern]
    not_title: list[re.Pattern]
    description: list[re.Pattern]
    description_hits: int

    @classmethod
    def load(cls, path: Path | None = None) -> "Profile":
        return cls.from_dict(tomllib.loads((path or PROFILE_FILE).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: dict) -> "Profile":
        p, rel = data.get("profile") or {}, data.get("relevance") or {}
        if not p.get("facts"):
            raise ValueError("config/profile.toml: [profile] facts is empty")
        clr = p.get("clearance") or ""
        if clr not in CLEARANCE_ORDER:
            raise ValueError(f"config/profile.toml: clearance {clr!r} is not one of "
                             f"{', '.join(c for c in CLEARANCE_ORDER if c)}")
        skills = [Skill(s["name"], int(s["weight"]), _rx(s["patterns"]))
                  for s in data.get("skills") or []]
        return cls(facts=list(p["facts"]), clearance=clr, locations=list(p.get("locations") or []),
                   remote_ok=bool(p.get("remote_ok", True)), skills=skills,
                   scoring={"title_bonus": 10, "remote_bonus": 15, "local_bonus": 15,
                            "elsewhere_penalty": -30, "clearance_penalty": -40,
                            "min_score": 25, **(data.get("scoring") or {})},
                   title=_rx(rel.get("title")), not_title=_rx(rel.get("not_title")),
                   description=_rx(rel.get("description")),
                   description_hits=int(rel.get("description_hits", 2)))


# ---- extraction -------------------------------------------------------------------------

def relevant(job: Job, prof: Profile) -> bool:
    if any(p.search(job.title) for p in prof.not_title):
        return False
    if any(p.search(job.title) for p in prof.title):
        return True
    return sum(1 for p in prof.description if p.search(job.description)) >= prof.description_hits


_1099 = re.compile(r"\b1099\b")
_C2C = re.compile(r"\bcorp[- ]to[- ]corp\b|\bc2c\b", re.I)
_CONTRACT = re.compile(
    r"\bcontract[- ]to[- ]hire\b|\b(?:contract|contractor|temporary|temp)\s+(?:role|position|"
    r"basis|assignment|engagement|opportunity)\b|\b\d+[- ]month\s+contract\b|"
    r"\bhourly\s+contract\b|\bfreelance\b|\bindependent contractor\b", re.I)
_W2 = re.compile(r"\bw-?2\b|\bfull[- ]time employee\b|\b401\(?k\)?|\bbenefits package\b|"
                 r"\bpaid time off\b|\bPTO\b", re.I)


def job_type(job: Job) -> str:
    """W2, 1099, C2C, contract, or '' when the posting does not say.

    A federal (USAJOBS) position is an employee: W2. Otherwise the text decides first
    (a "1099" or "C2C" in the text beats the board's FullTime), then the board's
    employment type, then employee signals (W-2, 401(k), benefits)."""
    if job.federal:
        return "W2"
    text = f"{job.title} {job.description}"
    if _1099.search(text):
        return "1099"
    if _C2C.search(text):
        return "C2C"
    emp = job.employment.lower().replace(" ", "").replace("-", "")
    if emp in ("contract", "contractor", "temporary", "freelance") or _CONTRACT.search(text):
        return "contract"
    if emp in ("fulltime", "parttime") or _W2.search(text):
        return "W2"
    return ""


_TS = re.compile(r"\btop[- ]secret\b|\bTS/SCI\b|\bTS-SCI\b", re.I)
_SECRET = re.compile(r"\b(?:active|current|interim)?\s*secret\s+(?:security\s+)?clearance\b|"
                     r"\bclearance(?:\s+level)?:?\s+secret\b", re.I)
_PT = re.compile(r"\bpublic[- ]trust\b", re.I)
_BG = re.compile(r"\bbackground investigation\b|\bsecurity clearance\b|\bsuitability\b", re.I)
_NONE = re.compile(r"^\s*(?:not (?:required|applicable)|none|n/a)\s*$", re.I)


def clearance(job: Job) -> str:
    """The highest clearance the posting asks for. USAJOBS has a field for it; for the
    boards it comes from the text ("background check" = a clearance is mentioned without
    a level)."""
    field_value = job.clearance.strip()
    if field_value and _NONE.match(field_value):
        field_value = ""
    for text in (field_value, f"{job.title} {job.description}"):
        if not text:
            continue
        if _TS.search(text):
            return "Top Secret"
        if _SECRET.search(text) or re.fullmatch(r"\s*secret\s*", text, re.I):
            return "Secret"
        if _PT.search(text):
            return "Public Trust"
        if _BG.search(text):
            return "background check"
    return ""


def is_remote(job: Job) -> bool | None:
    if job.remote is not None:
        return job.remote
    where = f"{job.location} {job.title}".lower()
    if "remote" in where or "anywhere in the u.s." in where:
        return True
    return None


def is_local(job: Job, prof: Profile) -> bool:
    loc = f" {job.location} "
    return any(x.lower() in loc.lower() for x in prof.locations)


# ---- score ------------------------------------------------------------------------------

@dataclass
class Fit:
    score: int
    reason: str
    matched: list[str] = field(default_factory=list)
    type: str = ""
    clearance: str = ""
    remote: bool | None = None


def score(job: Job, prof: Profile) -> Fit:
    s = prof.scoring
    text = f"{job.title} {job.description}"
    total, matched, notes = 0, [], []
    for sk in prof.skills:
        if sk.hit(text):
            total += sk.weight
            matched.append(sk.name)
            if sk.hit(job.title):
                total += int(s["title_bonus"])
    remote, local = is_remote(job), is_local(job, prof)
    if remote and prof.remote_ok:
        total += int(s["remote_bonus"])
        notes.append("remote")
    elif local:
        total += int(s["local_bonus"])
        notes.append("Florida")
    elif job.location:
        total += int(s["elsewhere_penalty"])
        notes.append(f"on-site in {job.location[:60]}")
    clr = clearance(job)
    if CLEARANCE_ORDER.index(clr) > CLEARANCE_ORDER.index(prof.clearance):
        total += int(s["clearance_penalty"])
        notes.append(f"needs {clr} clearance")
    elif clr in ("Public Trust", "background check"):
        notes.append(f"{clr} (have {prof.clearance})" if prof.clearance else clr)
    t = job_type(job)
    total = max(0, min(100, total))
    reason = ("matches: " + ", ".join(matched) if matched else "no profile skill named")
    if notes:
        reason += "; " + "; ".join(notes)
    return Fit(score=total, reason=reason, matched=matched, type=t, clearance=clr,
               remote=remote)
