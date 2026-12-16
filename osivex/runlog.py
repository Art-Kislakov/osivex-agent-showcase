"""Run log, manual review queue and --resume.

out/run-log.jsonl — one JSON line per target per step:
    {"run_id", "timestamp", "org", "url", "step", "status", "reason", "duration_s", "mode"}
Steps: validate, check, threshold, write, review, target. The `target` line is the
final status of that target in that run and is what --resume reads.

out/manual-queue.csv — sites a human must check in ANDI because automated access
was blocked: org, url, reason, date. One row per org + url + date.

Both files live in out/ (git-ignored): they name real organizations.
"""
from __future__ import annotations

import csv
import json
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from osivex.output import OUT

RUN_LOG = "run-log.jsonl"
MANUAL_QUEUE = "manual-queue.csv"
MANUAL_COLUMNS = ["org", "url", "reason", "date"]

STATUSES = ("ok", "skipped", "needs_manual", "needs_draft", "needs_human", "failed")
DONE_STATUSES = {"ok", "skipped"}  # --resume does not run these again


def target_key(org: str, url: str | None) -> str:
    return f"{(org or '').strip().lower()}|{(url or '').strip().lower().rstrip('/')}"


class RunLog:
    def __init__(self, root: Path | None = None, run_id: str | None = None,
                 mode: str = "full", now: Callable[[], datetime] | None = None):
        self.root = root or OUT
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / RUN_LOG
        self.mode = mode  # "full" or "check-only"
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.run_id = run_id or self.now().strftime("%Y%m%dT%H%M%SZ")
        self.last: dict = {}  # the latest record written

    def step(self, org: str, url: str | None, step: str, status: str, reason: str = "",
             duration_s: float | None = None) -> dict:
        rec = {"run_id": self.run_id, "timestamp": self.now().isoformat(timespec="seconds"),
               "org": org, "url": url or "", "step": step, "status": status,
               "reason": reason,
               "duration_s": None if duration_s is None else round(duration_s, 2),
               "mode": self.mode}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        self.last = rec
        return rec

    def add_manual(self, org: str, url: str | None, reason: str,
                   today: date | None = None) -> Path:
        return add_manual(self.root / MANUAL_QUEUE, org, url, reason, today)


class Timer:
    """`with Timer() as t: ...` then t.seconds."""

    def __enter__(self):
        self.start = time.monotonic()
        self.seconds = 0.0
        return self

    def __exit__(self, *exc):
        self.seconds = time.monotonic() - self.start
        return False


def add_manual(path: Path, org: str, url: str | None, reason: str,
               today: date | None = None) -> Path:
    """Append to the manual review queue, once per org + url + date."""
    day = (today or date.today()).isoformat()
    rows = []
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    if any((r["org"], r["url"], r["date"]) == (org, url or "", day) for r in rows):
        return path
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=MANUAL_COLUMNS)
        if new:
            w.writeheader()
        w.writerow({"org": org, "url": url or "", "reason": reason, "date": day})
    return path


def last_final_statuses(path: Path) -> dict[str, dict]:
    """target_key -> the latest `target` record. Unreadable lines are ignored."""
    out: dict[str, dict] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("step") == "target":
            out[target_key(rec.get("org", ""), rec.get("url"))] = rec
    return out


def is_done(rec: dict | None, mode: str) -> bool:
    """Should --resume skip this target?

    `ok` and `skipped` are done. A check-only `ok` (worth contacting, no draft yet)
    is NOT done for a full run, otherwise that target would never get its draft.
    """
    if not rec or rec.get("status") not in DONE_STATUSES:
        return False
    if rec.get("status") == "ok" and rec.get("mode") == "check-only" and mode == "full":
        return False
    return True
