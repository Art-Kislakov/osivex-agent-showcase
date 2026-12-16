"""One target end to end: check -> threshold -> files -> draft. Used by run.py.

Sends nothing. `check_fn` and `write_fn` can be swapped for stubs in tests.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from osivex import output

SEGMENTS = ["City", "County", "School district", "Clinic", "Web agency", "508 contractor"]
TRACKS = ["Direct", "Partner", "Hire-1099", "Hire-C2C", "Hire-W2"]
CHECKER_TRACKS = {"Direct", "Partner"}
# Tracks whose drafts go to Gmail Drafts of info@osivex.com. Hire-W2 is written by hand
# from Art's personal Gmail; Hire-C2C is disabled (rule 14).
GMAIL_TRACKS = {"Direct", "Partner", "Hire-1099"}
POPULATIONS = ["50k+", "under-50k"]
EMPLOYEES = ["15+", "under-15"]
TARGET_COLUMNS = ["org", "url", "track", "segment", "population", "employees", "contact",
                  "email", "email_source"]
# A plain address, nothing to inject into an email header. Never built by the agent:
# only addresses the organization published itself, with the page they came from (rule 5).
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SOURCE_RE = re.compile(r"https?://\S+")
NO_EMAIL_CHECK = ("No recipient email: the Gmail draft has an empty To. Add the address "
                  "the organization published (email + email_source) before sending")
C2C_DISABLED = "Hire-C2C is disabled until the OSIVEX LLC is registered (planned 2027-01-01)."

# A plain number is turned into a size category: (category if >= cutoff, otherwise).
SIZE_CUTOFFS = {
    "population": (50_000, "50k+", "under-50k", POPULATIONS),
    "employees": (15, "15+", "under-15", EMPLOYEES),
}
NUMBER_RE = re.compile(r"^\d{1,3}(?:[,\s]\d{3})+$|^\d+$")


def normalize_size(kind: str, raw: str | None) -> tuple[str | None, str | None, str | None]:
    """Population / employees -> (value, note, warning).

    Accepted values pass through. A plain number ("80380", "80,380") becomes its
    category, with a note so the conversion is visible. Anything else is never
    guessed: the value becomes None and a warning explains why.
    """
    if raw is None or not str(raw).strip():
        return None, None, None
    cutoff, big, small, allowed = SIZE_CUTOFFS[kind]
    v = str(raw).strip()
    if v in allowed:
        return v, None, None
    if NUMBER_RE.match(v):
        n = int(re.sub(r"[,\s]", "", v))
        cat = big if n >= cutoff else small
        return cat, f"{kind} {v} -> {cat}", None
    return None, None, (f"{kind} value {v!r} not recognized (use a number or one of "
                        f"{', '.join(allowed)}); treated as unknown, so the email has "
                        f"no compliance date")


def check_email(email: str | None, source: str | None) -> str | None:
    """None when the address can be used; otherwise a warning (the address is dropped)."""
    if not email:
        return None
    if not EMAIL_RE.fullmatch(email.strip()):
        return f"email {email!r} is not a plain email address; not used, To left empty"
    if not source or not SOURCE_RE.fullmatch(source.strip()):
        return ("email has no email_source (the URL of the page where the organization "
                "published it); not used, To left empty")
    return None


@dataclass
class Target:
    org: str = ""
    url: str | None = None
    track: str = "Direct"
    segment: str = "City"
    population: str | None = None
    employees: str | None = None
    contact: str | None = None                          # first name for the greeting
    email: str | None = None                            # published address (rule 5)
    email_source: str | None = None                     # page where it was published
    video: str | None = None
    built_for: str | None = None
    notes: list[str] = field(default_factory=list)     # conversions worth logging
    warnings: list[str] = field(default_factory=list)  # go to the console and VERIFY list

    def __post_init__(self) -> None:
        self.email = (self.email or "").strip() or None
        self.email_source = (self.email_source or "").strip() or None
        for kind in ("population", "employees"):
            value, note, warning = normalize_size(kind, getattr(self, kind))
            setattr(self, kind, value)
            if note:
                self.notes.append(note)
            if warning:
                self.warnings.append(warning)
        warning = check_email(self.email, self.email_source)
        if warning:
            self.warnings.append(warning)
            self.email = None

    @property
    def recipient(self) -> str | None:
        """The To address: only a valid, published address with its source URL."""
        return self.email if self.email and self.email_source else None

    def validate(self) -> None:
        if self.track not in TRACKS:
            raise ValueError(f"unknown track {self.track!r}")
        if self.track == "Hire-C2C":
            raise ValueError(C2C_DISABLED)
        if self.segment not in SEGMENTS:
            raise ValueError(f"unknown segment {self.segment!r}")
        if self.track in CHECKER_TRACKS and not self.url:
            raise ValueError(f"url is required for track {self.track}")
        if self.track not in CHECKER_TRACKS and not self.org:
            raise ValueError("org is required for Hire tracks")

    @property
    def name(self) -> str:
        return self.org or self.url or "target"


def read_targets(path: Path) -> list[tuple[int, dict]]:
    """Rows of targets.csv as (line number, row). Missing columns read as empty."""
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in ("org", "url", "track", "segment") if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path} is missing columns: {', '.join(missing)}")
        return [(i, row) for i, row in enumerate(reader, start=2)]


def target_from_row(row: dict) -> Target:
    def val(k: str) -> str | None:
        v = (row.get(k) or "").strip()
        return v or None

    t = Target(org=val("org") or "", url=val("url"), track=val("track") or "Direct",
               segment=val("segment") or "City", population=val("population"),
               employees=val("employees"), contact=val("contact"),
               email=val("email"), email_source=val("email_source"),
               video=val("video"), built_for=val("built_for"))
    t.validate()
    return t


def _default_check(url: str, max_pages: int) -> dict:
    from osivex.checker import check_site
    return check_site(url, max_pages=max_pages).to_dict()


def _default_write(t: Target, result: dict | None):
    from osivex.contacts import first_name
    from osivex.writer import write  # import here so --check-only needs no API key
    return write(t.org or (result or {}).get("title", ""), t.track, t.segment, result,
                 first_name(t.contact), video_url=t.video, population=t.population,
                 built_for=t.built_for, employees=t.employees)


def page_counts(result: dict | None) -> dict[str, int]:
    """Pages by status: {"ok": 2, "blocked": 1, ...}."""
    counts: dict[str, int] = {}
    for pg in (result or {}).get("pages", []):
        st = pg.get("status") or ("failed" if pg.get("error") else "ok")
        counts[st] = counts.get(st, 0) + 1
    return counts


def pages_summary(result: dict | None) -> str:
    """"3 checked" / "1 checked, 2 blocked" — what the summary table shows."""
    if not result:
        return "-"
    counts = page_counts(result)
    parts = [f"{counts.pop('ok', 0)} checked"]
    parts += [f"{v} {k}" for k, v in sorted(counts.items())]
    return ", ".join(parts)


def _blocked_key_pages(result: dict) -> list[dict]:
    return [pg for pg in result.get("pages", [])[1:] if pg.get("status") == "blocked"]


def process(t: Target, max_pages: int = 3, check_only: bool = False,
            out_root: Path | None = None,
            check_fn: Callable[[str, int], dict] = _default_check,
            write_fn: Callable = _default_write,
            log: Callable[[str], None] = print,
            runlog=None, contacts=None) -> dict:
    """Run one target and return its summary row.

    `contacts` (osivex/contact_step.ContactStep) looks for a published address on the
    site when the target has none, right before the Writer: only for targets worth
    contacting. A failed search does not change the status; the reason gets
    "no contact found: <why>".

    Statuses (osivex/runlog.py): ok, skipped, needs_manual, needs_draft, needs_human,
    failed. Every step goes to out/run-log.jsonl. FatalAPIError (bad key, invalid
    request) is logged and re-raised: it stops the batch.
    """
    from osivex.retry import FatalAPIError
    from osivex.runlog import RunLog, Timer

    rl = runlog or RunLog(out_root, mode="check-only" if check_only else "full")
    summary = {"org": t.name, "url": t.url or "", "status": "", "reason": "",
               "pages": "-", "draft": False, "dir": "",
               # for the tracker (osivex/tracker.py)
               "verdict": "", "pages_checked": "", "blocked_pages": "", "draft_path": "",
               "timestamp": ""}

    contact_note = {"res": None}

    def finish(status: str, reason: str) -> dict:
        from osivex.contact_step import reason_with_contact
        res = contact_note["res"]
        if res is not None and not res.found:
            reason = reason_with_contact(reason, res)
        summary.update(status=status, reason=reason)
        rec = rl.step(t.name, t.url, "target", status, reason)
        summary["timestamp"] = rec["timestamp"]
        return summary

    try:
        t.validate()
    except ValueError as e:
        rl.step(t.name, t.url, "validate", "failed", str(e))
        return finish("failed", f"invalid target: {e}")
    for note in t.notes:
        log(f"  Note: {note}")
    for w in t.warnings:
        log(f"  WARNING: {w}")
    rl.step(t.name, t.url, "validate", "ok", "; ".join(t.notes + t.warnings))

    d = output.target_dir(t.name, out_root)
    summary["dir"] = str(d)
    meta = {"org": t.org, "url": t.url, "track": t.track, "segment": t.segment,
            "max_pages": max_pages, "video": t.video}

    result = None
    extra_checks: list[str] = []
    if check_only and t.track not in CHECKER_TRACKS:
        return finish("skipped", "check-only: nothing to check for Hire tracks")
    if t.track in CHECKER_TRACKS:
        log(f"Checking {t.url} (up to {max_pages} page(s)) ...")
        try:
            with Timer() as tm:
                result = check_fn(t.url, max_pages)
        except Exception as e:  # noqa: BLE001 - a crashed browser fails this target only
            rl.step(t.name, t.url, "check", "failed", str(e)[:300], tm.seconds)
            log(f"  Check failed: {e}")
            return finish("failed", f"check crashed: {str(e)[:100]}")
        output.write_findings(d, result, meta)
        summary["pages"] = pages_summary(result)
        counts = page_counts(result)
        summary["pages_checked"] = counts.get("ok", 0)
        summary["blocked_pages"] = counts.get("blocked", 0)

        if result.get("blocked"):
            reason = f"homepage blocked: {result['blocked']}"
            rl.step(t.name, t.url, "check", "needs_manual", reason, tm.seconds)
            rl.add_manual(t.name, t.url, reason)
            log(f"  BLOCKED: {result['blocked']}. Not scanned; added to manual-queue.csv "
                f"for an ANDI review.")
            return finish("needs_manual", reason)
        if result.get("error"):
            rl.step(t.name, t.url, "check", "failed", result["error"][:300], tm.seconds)
            log(f"  Homepage failed: {result['error']}")
            return finish("failed", f"homepage failed: {result['error'][:100]}")
        rl.step(t.name, t.url, "check", "ok", summary["pages"], tm.seconds)

        for pg in result.get("pages", [])[1:]:
            st = pg.get("status") or ("failed" if pg.get("error") else "ok")
            note = (f"{pg['violations']} rule types" if st == "ok"
                    else f"{st}: {(pg.get('reason') or pg.get('error') or '')[:80]}")
            log(f"  key page {pg['url']} — {note}")
            if st != "ok":
                rl.step(t.name, pg["url"], "check", st, pg.get("reason") or pg.get("error") or "")
        log(f"  {result['total_violations']} rule types failed across pages. Top picks:")
        for f in result["findings"]:
            skipped = (f" (+{f['decorative_skipped']} decorative skipped)"
                       if f.get("decorative_skipped") else "")
            log(f"   - [{f['impact']}] {f['help']}  x{f['count']}{skipped}  "
                f"WCAG {f['wcag']}  on {f.get('page', '')}")
        if result["findings"]:
            log(f"  Saved: {output.write_verify(d, output.verify_rows(result))}")

        v = result.get("verdict") or {}
        worth = bool(v.get("worth_contacting"))
        reason = v.get("reason", "")
        blocked = _blocked_key_pages(result)
        summary["verdict"] = "worth contacting" if worth else "skip"
        log(f"  Verdict: {'WORTH CONTACTING' if worth else 'SKIP'} — {reason}")
        if not worth and blocked:
            # A SKIP based on the homepage alone is not trustworthy.
            urls = ", ".join(pg["url"] for pg in blocked)
            why = f"below threshold on checked pages, but key pages blocked: {urls}"
            rl.step(t.name, t.url, "threshold", "needs_manual", why)
            rl.add_manual(t.name, t.url, f"key pages blocked: {blocked[0].get('reason', '')}")
            log("  Key pages were blocked, so this SKIP is not reliable; "
                "added to manual-queue.csv.")
            return finish("needs_manual", why)
        rl.step(t.name, t.url, "threshold", "ok" if worth else "skipped", reason)
        if not worth:
            return finish("skipped", reason)
        if blocked:
            extra_checks.append("Key pages were blocked by bot protection and NOT checked: "
                                + ", ".join(pg["url"] for pg in blocked)
                                + " — check them in ANDI")
        if check_only:
            return finish("ok", f"worth contacting (check-only, no draft): {reason}")

    if contacts is not None:
        from osivex.contact_step import verify_items
        try:
            res, _ = contacts.apply(t, d, rl)
        except FatalAPIError as e:
            rl.step(t.name, t.url, "contact", "failed", str(e))
            finish("needs_draft", str(e))
            raise
        except Exception as e:  # noqa: BLE001 - no contact is not a reason to stop
            from osivex.contacts import not_found
            res = not_found(f"finder crashed: {str(e)[:150]}")
            rl.step(t.name, t.url, "contact", res.status, res.reason)
            log(f"  Contact finder failed: {e}")
        if res is not None:
            contact_note["res"] = res
            summary["contact"] = {k: v for k, v in res.to_dict().items() if k != "trace"}
            extra_checks.extend(verify_items(res))

    try:
        with Timer() as tm:
            draft = write_fn(t, result)
    except FatalAPIError as e:
        rl.step(t.name, t.url, "write", "failed", str(e), tm.seconds)
        finish("needs_draft", str(e))
        raise
    except Exception as e:  # noqa: BLE001 - findings are kept; draft can be redone
        rl.step(t.name, t.url, "write", "needs_draft", str(e)[:300], tm.seconds)
        log(f"  Writer failed: {e}. Findings are saved in {d}; re-run with --resume.")
        return finish("needs_draft", f"writer failed: {str(e)[:100]}")
    rl.step(t.name, t.url, "write", "ok", "", tm.seconds)

    problems = list(getattr(draft, "problems", []) or [])
    if t.track in GMAIL_TRACKS and not t.recipient:
        extra_checks.append(NO_EMAIL_CHECK)
    if hasattr(draft, "verify_checklist"):
        draft.verify_checklist.extend(extra_checks + t.warnings)
        text = draft.as_text()
    else:
        text = str(draft)
    path = output.write_draft(d, text)
    summary["draft"] = True
    summary["draft_path"] = f"out/{d.name}/{path.name}"
    if hasattr(draft, "subject"):  # what the Gmail step turns into a draft
        output.write_json(d, output.EMAIL_FILE, {
            "org": t.org, "url": t.url or "", "track": t.track, "subject": draft.subject,
            "body": draft.body, "signature": draft.signature, "email": t.recipient,
            "email_source": t.email_source if t.recipient else None, "video": t.video})
        summary["email_dir"] = str(d)
    log("\n" + text)
    log(f"Saved: {path}")
    if problems:
        why = "draft failed rule checks: " + "; ".join(problems)
        rl.step(t.name, t.url, "review", "needs_human", why)
        return finish("needs_human", why[:300])
    rl.step(t.name, t.url, "review", "ok")
    return finish("ok", "draft ready for ANDI verification")
