"""A short fit_reason from a cheap model for the top few jobs (Stage 7).

Only the top OSIVEX_JOBS_REASON_MAX jobs (default 5) of a run get a model reason; the
rest keep the rule-based one from osivex/job_fit.py. The model sees the profile facts
(config/profile.toml) and the job text, nothing else, and its answer is checked:

- one or two sentences, at most MAX_CHARS characters, plain text;
- every "claim term" in it (a certification, a tool, a clearance, a degree, a number
  of years) must appear in the profile or in the job text. A term found in neither is
  an invented fact, and the rule-based reason is kept instead;
- a claim term that is in the job text but not in the profile facts is a gap: it may
  only appear in a clause that says so ("not in the profile", "none of which ..."), so
  the reason never credits Art with a skill the profile does not list. The other way
  round, a profile term in such a clause is rejected too (no "lacks Selenium" when the
  profile lists Selenium).

The score is never changed by the model. Any error (API, cut-off reply, failed check)
keeps the rule-based reason; a FatalAPIError (bad key) stops the remaining calls.
"""
from __future__ import annotations

import os
import re
from typing import Callable

from osivex.job_fit import Fit, Profile
from osivex.job_sources import Job

MODEL_ENV, MAX_ENV = "OSIVEX_JOBS_MODEL", "OSIVEX_JOBS_REASON_MAX"
DEFAULT_MODEL = "claude-haiku-5-5"
MAX_TOKENS = 2000  # room for thinking plus two sentences (LESSONS.md, Stage 3)
MAX_CHARS = 400  # 300 cut too many once the profile listed 13 facts
DESC_CHARS = 4000

SYSTEM = (
    "You help a job seeker triage job postings. Write one or two short sentences (at most "
    "40 words) on how well the posting fits the candidate. Use ONLY the candidate facts "
    "given and the posting text. Never claim the candidate has any skill, tool, "
    "certification, clearance, degree, years of experience or location that is not in "
    "the candidate facts. When the posting asks for something the facts do not show, say "
    "so plainly (\"the posting asks for X, not in the profile\"). Plain text, no lists, "
    "no quotes, no preamble.")

# Words that state a fact about a person. Each one in a reason must be in the profile
# or in the job text.
CLAIM_TERMS = [
    r"trusted tester", r"\bcpacc\b", r"\bwas\b(?= cert)", r"\biaap\b", r"\bcpwa\b",
    r"\bjaws\b", r"\bnvda\b", r"voiceover", r"talkback", r"dragon", r"zoomtext",
    r"\bandi\b", r"\baxe\b", r"\bwave\b", r"\bpmp\b", r"\bcissp\b", r"security\+",
    r"\bistqb\b", r"public trust", r"top secret", r"\bsecret\b", r"\bts/sci\b",
    r"bachelor", r"master'?s", r"\bphd\b", r"\bdegree\b", r"\bselenium\b", r"\bcypress\b",
    r"\bplaywright\b", r"\bjava\b", r"\bpython\b", r"\bjavascript\b", r"\bpdf\b",
    r"\bremediat", r"\bvpat\b", r"\bacr\b", r"\bcertified\b", r"\bcertification\b",
    r"\bpostman\b", r"\btosca\b", r"\bci/cd\b", r"\bjenkins\b", r"github actions",
    r"\bappium\b", r"\bcucumber\b", r"\bsql\b", r"\bdeepeval\b", r"\bragas\b",
    r"\bopenai\b", r"\bjmeter\b", r"\bloadrunner\b", r"\btestrail\b", r"rest assured",
    r"\btypescript\b", r"\bc#", r"\.net\b", r"\baws\b", r"\bdocker\b", r"\bkubernetes\b",
    r"\bhebrew\b", r"\bspanish\b", r"\bisaca\b", r"\bscrum master\b",
]
# A clause that names a gap says so: "not in the profile", "none of which", "lacks" ...
_GAP_SAID = re.compile(
    r"\bnot\b|\bnone\b|\bno\b|n't\b|\black|\bmissing\b|\bgaps?\b|\bwithout\b"
    r"|\babsent\b|\bunlisted\b", re.I)
_CLAUSES = re.compile(r"[.;!?]\s+|\s+(?:but|while|whereas|though|although)\s+", re.I)
_YEARS = re.compile(r"\b(\d+)\+?\s*(?:years?|yrs?)\b", re.I)


def invented(reason: str, prof: Profile, job: Job) -> list[str]:
    """Claim terms in the reason that are in neither the profile nor the job text."""
    # Only the facts, not the whole profile file: its comments and patterns name things
    # Art does not have ("Secret, Top Secret", "NVDA").
    known = f"{' '.join(prof.facts)}\n{job.title}\n{job.description}\n" \
            f"{job.location}\n{job.clearance}".lower()
    bad = []
    for t in CLAIM_TERMS:
        m = re.search(t, reason, re.I)
        if m and not re.search(t, known, re.I):
            bad.append(m.group(0))
    for m in _YEARS.finditer(reason):
        if not re.search(rf"\b{m.group(1)}\+?\s*(?:years?|yrs?)\b", known, re.I):
            bad.append(m.group(0))
    return bad


def claimed_gaps(reason: str, prof: Profile) -> tuple[list[str], list[str]]:
    """(credited, denied): claim terms outside the profile facts in a clause that does not
    call them a gap (the reason would credit Art with a skill he has not listed), and
    profile terms in a clause that does call something a gap (the reason would say Art
    lacks a skill he has)."""
    facts = " ".join(prof.facts).lower()
    credited, denied = [], []
    for clause in _CLAUSES.split(reason):
        gap = bool(_GAP_SAID.search(clause))
        for t in CLAIM_TERMS:
            m = re.search(t, clause, re.I)
            if not m:
                continue
            in_profile = bool(re.search(t, facts, re.I))
            if not gap and not in_profile:
                credited.append(m.group(0))
            elif gap and in_profile and _product(clause, m).lower() in facts:
                denied.append(m.group(0))
    return credited, denied


def _product(clause: str, m: re.Match) -> str:
    """The term with the capitalized words right next to it: "Oracle SQL Developer" is
    another product than the "SQL" in the profile, "Selenium WebDriver" is the same."""
    left = re.search(r"(?:[A-Z][\w/+.-]* )+$", clause[:m.start()])
    right = re.match(r"(?: [A-Z][\w/+.-]*)+", clause[m.end():])
    return ((left.group(0) if left else "") + m.group(0)
            + (right.group(0) if right else "")).strip().rstrip(".-/+")


def check(reason: str, prof: Profile, job: Job) -> str:
    """'' when the reason can be used, otherwise why not."""
    r = reason.strip()
    if not r:
        return "empty reply"
    if len(r) > MAX_CHARS:
        return f"longer than {MAX_CHARS} characters"
    if "\n" in r or r.startswith(("-", "*", "#")):
        return "not one short paragraph"
    bad = invented(r, prof, job)
    if bad:
        return f"mentions what is not in the profile or the posting: {', '.join(bad)}"
    credited, denied = claimed_gaps(r, prof)
    if credited:
        return f"credits the profile with what it does not list: {', '.join(credited)}"
    if denied:
        return f"calls a profile skill missing: {', '.join(denied)}"
    return ""


def prompt(job: Job, fit: Fit, prof: Profile) -> str:
    facts = "\n".join(f"- {f}" for f in prof.facts)
    return (f"Candidate facts (the whole truth about the candidate):\n{facts}\n\n"
            f"Posting:\nTitle: {job.title}\nCompany: {job.company}\n"
            f"Location: {job.location or 'not stated'}"
            f"{' (remote)' if fit.remote else ''}\nType: {fit.type or 'not stated'}\n"
            f"Clearance: {fit.clearance or 'not stated'}\n"
            f"Text: {job.description[:DESC_CHARS]}\n\n"
            f"Rule-based match for reference: {fit.reason}\n\n"
            "Write the fit reason now.")


class Reasoner:
    """Model reasons for at most `limit` jobs per run."""

    def __init__(self, prof: Profile, client=None, model: str | None = None,
                 limit: int | None = None, env: dict | None = None,
                 sleep: Callable[[float], None] | None = None,
                 log: Callable[[str], None] = print):
        env = os.environ if env is None else env
        self.prof = prof
        self._client = client
        self.model = model or (env.get(MODEL_ENV) or "").strip() or DEFAULT_MODEL
        if limit is None:
            raw = (env.get(MAX_ENV) or "").strip()
            limit = int(raw) if raw.isdigit() else 5
            if raw and not raw.isdigit():
                log(f"WARNING: {MAX_ENV}={raw!r} is not a whole number >= 0; using 5")
        self.limit = limit
        self.sleep = sleep
        self.log = log
        self.used = self.kept = self.rejected = 0
        self.stopped = ""

    @property
    def client(self):
        if self._client is None:
            import anthropic  # reads ANTHROPIC_API_KEY; our retry layer only
            self._client = anthropic.Anthropic(max_retries=0)
        return self._client

    def reason(self, job: Job, fit: Fit) -> str | None:
        """The model's reason, or None (limit reached, error, failed check)."""
        from osivex.retry import FatalAPIError, call_with_retry
        if self.stopped or self.used >= self.limit:
            return None
        self.used += 1
        kw = {"log": self.log}
        if self.sleep is not None:
            kw["sleep"] = self.sleep
        try:
            msg = call_with_retry(lambda: self.client.messages.create(
                model=self.model, max_tokens=MAX_TOKENS, output_config={"effort": "low"},
                system=SYSTEM, messages=[{"role": "user", "content": prompt(job, fit, self.prof)}]),
                **kw)
        except FatalAPIError as e:
            self.stopped = str(e)[:200]
            self.log(f"  Model reasons stopped: {self.stopped}")
            return None
        except Exception as e:  # noqa: BLE001 - the rule-based reason stays
            self.log(f"  Model reason for {job.title[:40]!r} failed: {str(e)[:120]}")
            self.rejected += 1
            return None
        if getattr(msg, "stop_reason", None) == "max_tokens":
            self.rejected += 1
            return None
        text = " ".join("".join(b.text for b in msg.content
                                if getattr(b, "type", "") == "text").split())
        why = check(text, self.prof, job)
        if why:
            self.rejected += 1
            self.log(f"  Model reason for {job.title[:40]!r} dropped: {why}")
            return None
        self.kept += 1
        return text

    def describe(self) -> str:
        line = f"model reasons: {self.kept} of {self.used} kept ({self.model})"
        return line + (f"; stopped: {self.stopped}" if self.stopped else "")
