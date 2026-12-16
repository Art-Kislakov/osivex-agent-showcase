"""`run.py --sync-tracker`: rebuild the tracker from local results.

Sources (all in out/, git-ignored):
- out/run-log.jsonl — every `target` line is one outcome (status, reason, timestamp,
  mode). Replayed in order through the same merge rules as a live run, so statuses
  still only move forward and human-owned cells stay untouched.
- out/<org-slug>/findings.json — track, segment, video, verdict and page counts.
- out/<org-slug>/draft.txt — the draft path; for older runs without `video` in
  findings.json, a "Record ... video" item in its VERIFY list means no video yet.
- out/<org-slug>/email.json — track and video for Hire targets (no findings.json).
- out/<org-slug>/gmail-draft.json — the Gmail draft id and link (Stage 3); thread id
  and Message-ID (Stage 5, for follow-ups in the same thread).
- out/<org-slug>/email.json — also the subject (Stage 5: follow-ups reply "Re: ...").
- out/<org-slug>/contact.json — the contact finder result (Stage 4): fills empty
  email / email_source / contact / contact_role and logs contact_found / _not_found.

Safe to run any number of times: events are keyed by timestamp + org + url + event
and never written twice; unchanged cells are not written.
"""
from __future__ import annotations

import json
from pathlib import Path

from osivex import output
from osivex.pipeline import page_counts
from osivex.runlog import RUN_LOG, target_key
from osivex.tracker import Tracker, outcome

NO_VIDEO_MARKER = "VoiceOver video"


def target_records(log_path: Path) -> list[dict]:
    """All `target` lines of the run log, oldest first. Unreadable lines are ignored."""
    out = []
    if not log_path.exists():
        return out
    for line in log_path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("step") == "target":
            out.append(rec)
    return out


def local_details(org: str, root: Path) -> dict:
    """What out/<org-slug>/ tells us about the latest run of this target."""
    d = root / output.slug(org)
    info: dict = {}
    f = d / "findings.json"
    if f.exists():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
        check = data.get("check") or {}
        counts = page_counts(check)
        verdict = (check.get("verdict") or {})
        info.update(track=data.get("track") or "", segment=data.get("segment") or "",
                    video=data.get("video"), pages_checked=counts.get("ok", 0),
                    blocked_pages=counts.get("blocked", 0))
        if verdict:
            info["verdict"] = "worth contacting" if verdict.get("worth_contacting") else "skip"
    email = output.read_json(d, output.EMAIL_FILE) or {}
    if email and not info.get("track"):
        info.update(track=email.get("track") or "", video=email.get("video"))
    gm = output.read_json(d, output.GMAIL_FILE) or {}
    if gm.get("draft_id"):
        info.update(gmail_draft_id=str(gm["draft_id"]), gmail_draft_link=gm.get("link") or "")
        for k, src in (("gmail_thread_id", "thread_id"),
                       ("gmail_message_id", "message_id_header")):
            if gm.get(src):
                info[k] = str(gm[src])
    subject = gm.get("subject") or email.get("subject")
    if subject:
        info["subject"] = subject
    draft = d / "draft.txt"
    if draft.exists():
        info["draft_path"] = f"out/{d.name}/draft.txt"
        if info.get("video") is None:
            info["video"] = None if NO_VIDEO_MARKER in draft.read_text(encoding="utf-8") \
                else "unknown"
    return info


def _sync_contact(tracker: Tracker, org: str, url: str, root: Path) -> None:
    from osivex.contact_step import CONTACT_FILE, contact_outcome
    from osivex.contacts import ContactResult
    data = output.read_json(root / output.slug(org), CONTACT_FILE)
    if data:
        tracker.record(*contact_outcome(org, url, ContactResult.from_dict(data),
                                        timestamp=data.get("timestamp")))


def sync(tracker: Tracker, root: Path | None = None, log=print) -> int:
    """Queue every outcome from the run log into the tracker and flush once.
    Returns the number of targets found."""
    root = root or output.OUT
    recs = target_records(root / RUN_LOG)
    last = {target_key(r.get("org", ""), r.get("url")): i for i, r in enumerate(recs)}
    infos: dict[str, dict] = {}
    for i, rec in enumerate(recs):
        org, url = rec.get("org", ""), rec.get("url", "")
        key = target_key(org, url)
        if key not in infos:
            infos[key] = local_details(org, root)
        info = infos[key]  # track and video apply to every run of this target
        summary = {"status": rec.get("status", "failed"), "reason": rec.get("reason", ""),
                   "timestamp": rec.get("timestamp")}
        if last[key] == i:  # files in out/ describe the latest run only
            if summary["status"] in ("ok", "needs_human"):
                summary["draft_path"] = info.get("draft_path", "")
            for k in ("verdict", "pages_checked", "blocked_pages"):
                if k in info:
                    summary[k] = info[k]
        row, event = outcome(org, url, summary, mode=rec.get("mode", "full"),
                             track=info.get("track", ""), has_video=bool(info.get("video")))
        row.update({k: info[k] for k in ("track", "segment") if info.get(k)})
        if last[key] == i and summary["status"] == "ok":
            row.update({k: info[k] for k in ("gmail_draft_id", "gmail_draft_link",
                                             "gmail_thread_id", "gmail_message_id",
                                             "subject") if info.get(k)})
        tracker.record(row, event)
        if last[key] == i:
            _sync_contact(tracker, org, url, root)
    log(f"Sync: {len(last)} target(s), {len(recs)} outcome(s) from {RUN_LOG}")
    tracker.flush()
    return len(last)
