"""Run output: out/<org-slug>/findings.json, draft.txt, verify.csv.

verify.csv is filled by hand (confirmed_in_andi, notes) and is the seed for the
axe-vs-ANDI precision eval, so a re-run never overwrites a file that already has
manual input: the new rows go to verify-<date>.csv instead.
"""
from __future__ import annotations

import csv
import json
import re
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "out"
VERIFY_COLUMNS = ["page", "issue", "selector", "axe_rule", "confirmed_in_andi", "notes"]
MANUAL_COLUMNS = ("confirmed_in_andi", "notes")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "target"


def target_dir(name: str, root: Path | None = None) -> Path:
    d = (root or OUT) / slug(name)
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_findings(d: Path, result: dict, meta: dict, today: date | None = None) -> Path:
    """findings.json: run metadata + the full check result (pages, verdict, findings)."""
    data = {"date": (today or date.today()).isoformat(), **meta, "check": result}
    path = d / "findings.json"
    path.write_text(json.dumps(data, indent=2))
    return path


def verify_rows(result: dict) -> list[dict]:
    """One row per top finding, manual columns left empty."""
    rows = []
    for f in result.get("findings", []):
        ex = (f.get("examples") or [{}])[0]
        rows.append({
            "page": f.get("page") or ex.get("page") or result.get("final_url", ""),
            "issue": f.get("help", ""),
            "selector": ex.get("selector", ""),
            "axe_rule": f["rule_id"],
            "confirmed_in_andi": "",
            "notes": "",
        })
    return rows


def has_manual_input(path: Path) -> bool:
    if not path.exists():
        return False
    with path.open(newline="") as fh:
        return any((row.get(c) or "").strip() for row in csv.DictReader(fh)
                   for c in MANUAL_COLUMNS)


def write_verify(d: Path, rows: list[dict], today: date | None = None) -> Path:
    """Write verify.csv, or verify-<date>[-N].csv if the existing one has manual input."""
    path = d / "verify.csv"
    if has_manual_input(path):
        stamp = (today or date.today()).isoformat()
        path, n = d / f"verify-{stamp}.csv", 2
        while has_manual_input(path):
            path, n = d / f"verify-{stamp}-{n}.csv", n + 1
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=VERIFY_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return path


def write_draft(d: Path, text: str) -> Path:
    path = d / "draft.txt"
    path.write_text(text)
    return path


EMAIL_FILE = "email.json"        # the email exactly as the Writer produced it
GMAIL_FILE = "gmail-draft.json"  # the Gmail draft made from it (osivex/gmail_drafts.py)


def write_json(d: Path, name: str, data: dict) -> Path:
    path = d / name
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    return path


def read_json(d: Path, name: str) -> dict | None:
    """The file's content, or None when it is missing or unreadable."""
    try:
        data = json.loads((d / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
