"""Email quality eval: 12 drafts from synthetic findings, 4 per track.

- `python -m osivex.evals drafts --live` asks the Writer (Claude API, costs tokens)
  for every spec below and saves the drafts to evals/drafts/drafts.json, a readable
  evals/drafts/drafts.md, and a labels.csv for Art (existing labels are kept).
- Offline (CI): the code's rule checks (writer.review_draft) run again on the saved
  drafts; the metric is the share of drafts with no problem, and which rules fail.
- Art's labels: send_as_is / small_edit / would_not_send, plus a note.

Two measurements: evals/drafts/before/ is the first set (rated, frozen, with the rule
results it had at the time); evals/drafts/ holds the set generated after the Writer
fixes of 2026-12-14. `rated_by` in labels.csv says who rated each draft.

Organizations, sites and people here are made up; video links and the postal address
in the signature are placeholders.
Hire tracks never get a video (CLAUDE.md rule 12), so Direct and Partner have two
drafts with a video and two without, Hire-1099 four without.
"""
from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

from osivex.evals.metrics import ratio

ROOT = Path(__file__).resolve().parents[2] / "evals" / "drafts"
BEFORE = ROOT / "before"
VERDICTS = ("send_as_is", "small_edit", "would_not_send")
LABEL_FIELDS = ["id", "track", "video", "subject", "verdict", "note", "score", "rated_by"]
# Never Art's real address in git: the eval signature uses a placeholder.
EVAL_ADDRESS = "P.O. Box 0000, Boca Raton, FL 33431 (placeholder)"


def _finding(rule: str, help_: str, count: int, page: str, html: str, wcag: str,
             impact: str = "serious") -> dict:
    return {"rule_id": rule, "impact": impact, "help": help_, "help_url": "",
            "wcag": [wcag], "count": count, "decorative_skipped": 0, "page": page,
            "pages": [page],
            "examples": [{"selector": "main a:nth-child(2)", "html": html, "page": page}]}


def synthetic_check(home: str, title: str, key: str, key_title: str,
                    rules: list[str]) -> dict:
    """A check result shaped like osivex.checker's, with made-up findings."""
    lib = {
        "link-name": ("Links must have discernible text", 6, home,
                      '<a href="/pay"><img src="pay.png" alt=""></a>', "2.4.4", "serious"),
        "label": ("Form elements must have labels", 3, key,
                  '<input type="text" name="acct">', "4.1.2", "critical"),
        "button-name": ("Buttons must have discernible text", 2, key,
                        '<button class="go"><i class="icon"></i></button>', "4.1.2",
                        "critical"),
        "color-contrast": ("Elements must meet minimum color contrast ratio thresholds",
                           14, home, '<span class="note">Office hours</span>', "1.4.3",
                           "serious"),
        "image-alt": ("Images must have alternative text", 4, home,
                      '<img src="banner-event.jpg">', "1.1.1", "critical"),
    }
    findings = [_finding(r, *lib[r]) for r in rules]
    pages = [{"url": home, "final_url": home, "title": title, "violations": 3,
              "error": None, "status": "ok", "reason": ""},
             {"url": key, "final_url": key, "title": key_title, "violations": 2,
              "error": None, "status": "ok", "reason": ""}]
    return {"url": home, "final_url": home, "title": title, "total_violations": 5,
            "findings": findings, "error": None, "blocked": None, "pages": pages,
            "all_rules": [{"rule_id": f["rule_id"], "impact": f["impact"],
                           "count": f["count"], "pages": f["pages"]} for f in findings],
            "verdict": {"worth_contacting": True, "reason": "synthetic"}}


VIDEO = "https://www.loom.com/share/osivex-eval-demo-{n}"   # placeholder, not a real video

SPECS: list[dict] = [
    # Direct: city, county, school district, clinic
    {"id": "direct-1", "track": "Direct", "org": "City of Harlow Springs", "segment": "City",
     "population": "50k+", "contact": "Dana", "video": True,
     "site": ("https://www.harlowsprings.example/", "Harlow Springs, FL - Official Website",
              "https://www.harlowsprings.example/pay", "Online Payments"),
     "rules": ["link-name", "label", "color-contrast"]},
    {"id": "direct-2", "track": "Direct", "org": "Bracken County", "segment": "County",
     "population": "under-50k", "contact": None, "video": False,
     "site": ("https://www.brackencounty.example/", "Bracken County Government",
              "https://www.brackencounty.example/permits", "Permits and Applications"),
     "rules": ["button-name", "image-alt", "color-contrast"]},
    {"id": "direct-3", "track": "Direct", "org": "Fairmont Valley School District",
     "segment": "School district", "population": "50k+", "contact": "Luis", "video": True,
     "site": ("https://www.fairmontvalley.example/", "Fairmont Valley Schools",
              "https://www.fairmontvalley.example/enroll", "Enrollment"),
     "rules": ["label", "link-name"]},
    {"id": "direct-4", "track": "Direct", "org": "Northgate Family Clinic", "segment": "Clinic",
     "employees": "15+", "contact": None, "video": False,
     "site": ("https://www.northgateclinic.example/", "Northgate Family Clinic",
              "https://www.northgateclinic.example/appointments", "Request an Appointment"),
     "rules": ["label", "button-name", "image-alt"]},
    # Partner: web agencies, findings on a client site they built
    {"id": "partner-1", "track": "Partner", "org": "Bluefin Web Studio",
     "segment": "Web agency", "built_for": "City of Harlow Springs", "contact": "Maya",
     "video": True,
     "site": ("https://www.harlowsprings.example/", "Harlow Springs, FL - Official Website",
              "https://www.harlowsprings.example/pay", "Online Payments"),
     "rules": ["link-name", "label", "color-contrast"]},
    {"id": "partner-2", "track": "Partner", "org": "Copperline Digital", "segment": "Web agency",
     "built_for": "Northgate Family Clinic", "contact": None, "video": False,
     "site": ("https://www.northgateclinic.example/", "Northgate Family Clinic",
              "https://www.northgateclinic.example/appointments", "Request an Appointment"),
     "rules": ["label", "button-name"]},
    {"id": "partner-3", "track": "Partner", "org": "Granite & Pine Creative",
     "segment": "Web agency", "built_for": "Bracken County", "contact": "Chris", "video": False,
     "site": ("https://www.brackencounty.example/", "Bracken County Government",
              "https://www.brackencounty.example/permits", "Permits and Applications"),
     "rules": ["button-name", "image-alt"]},
    {"id": "partner-4", "track": "Partner", "org": "Lumen Street Agency", "segment": "Web agency",
     "built_for": "Fairmont Valley School District", "contact": None, "video": True,
     "site": ("https://www.fairmontvalley.example/", "Fairmont Valley Schools",
              "https://www.fairmontvalley.example/enroll", "Enrollment"),
     "rules": ["label", "link-name", "color-contrast"]},
    # Hire-1099: Section 508 contractors and accessibility firms, no findings, no video
    {"id": "hire-1", "track": "Hire-1099", "org": "Meridian Access Partners",
     "segment": "508 contractor", "contact": "Jordan", "video": False},
    {"id": "hire-2", "track": "Hire-1099", "org": "Clearpath 508 Services",
     "segment": "508 contractor", "contact": None, "video": False},
    {"id": "hire-3", "track": "Hire-1099", "org": "Northstar Inclusive Design",
     "segment": "508 contractor", "contact": "Avery", "video": False},
    {"id": "hire-4", "track": "Hire-1099", "org": "Keystone Federal Accessibility",
     "segment": "508 contractor", "contact": None, "video": False},
]


def spec_check(spec: dict) -> dict | None:
    if "site" not in spec:
        return None
    return synthetic_check(*spec["site"], spec["rules"])


def spec_video(spec: dict) -> str | None:
    return VIDEO.format(n=spec["id"]) if spec.get("video") else None


def spec_by_id(draft_id: str) -> dict:
    return next(s for s in SPECS if s["id"] == draft_id)


def spec_deadline(spec: dict) -> str:
    from osivex.writer import deadline_fact
    return deadline_fact(spec["track"], spec["segment"], spec.get("population"),
                         spec.get("employees"))


def generate(root: Path = ROOT, client=None, log=print) -> list[dict]:
    """Ask the Writer for every spec (API, costs tokens) and save the results."""
    from osivex import writer
    out = []
    for spec in SPECS:
        d = writer.write(spec["org"], spec["track"], spec["segment"], spec_check(spec),
                         contact_name=spec.get("contact"), client=client,
                         video_url=spec_video(spec), population=spec.get("population"),
                         built_for=spec.get("built_for"), employees=spec.get("employees"),
                         log=log)
        out.append({"id": spec["id"], "track": spec["track"], "org": spec["org"],
                    "video_url": spec_video(spec), "model": writer.MODEL,
                    "subject": d.subject, "body": d.body,
                    "signature": writer.osivex_signature(EVAL_ADDRESS),
                    "problems_at_generation": d.problems})
        log(f"{spec['id']}: {d.subject}" + (f"  [{len(d.problems)} problem(s)]"
                                            if d.problems else ""))
    save(out, root, keep_labels=False)  # new drafts: old verdicts do not apply
    return out


def save(drafts: list[dict], root: Path = ROOT, keep_labels: bool = True) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "drafts.json").write_text(json.dumps(drafts, indent=1, ensure_ascii=False) + "\n",
                                      encoding="utf-8")
    md = ["# Eval drafts (synthetic)\n",
          "Generated by `python -m osivex.evals drafts --live`. Rate each in labels.csv.\n"]
    for d in drafts:
        md += [f"## {d['id']} — {d['track']}{' — with video' if d['video_url'] else ''}\n",
               f"**Subject:** {d['subject']}\n", "```", d["body"], "", d["signature"], "```\n"]
    (root / "drafts.md").write_text("\n".join(md), encoding="utf-8")
    old = {r["id"]: r for r in read_labels(root)} if keep_labels else {}
    with (root / "labels.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, LABEL_FIELDS)
        w.writeheader()
        for d in drafts:
            prev = old.get(d["id"], {})
            w.writerow({"id": d["id"], "track": d["track"],
                        "video": "yes" if d["video_url"] else "no", "subject": d["subject"],
                        **{k: prev.get(k, "") for k in ("verdict", "note", "score",
                                                        "rated_by")}})


def load(root: Path = ROOT) -> list[dict]:
    p = root / "drafts.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def read_labels(root: Path = ROOT) -> list[dict]:
    p = root / "labels.csv"
    if not p.exists():
        return []
    with p.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def rule_check(d: dict) -> list[str]:
    """The Writer's current rule checks, run again on a saved draft (no API)."""
    from osivex.writer import banned_words, review_draft
    spec = spec_by_id(d["id"])
    problems = review_draft(d["subject"], d["body"], d.get("video_url"), d["org"], d["track"],
                            built_for=spec.get("built_for"), deadline=spec_deadline(spec))
    if banned_words(d.get("signature", "")):
        problems.append("Banned words in the signature")
    return problems


def _rule_name(problem: str) -> str:
    """"Body has 131 words (target 70-110)" -> "Body has N words"."""
    import re
    return re.sub(r"\d+", "N", problem.split(":")[0].split("(")[0]).strip()


def frozen_checks(root: Path) -> dict | None:
    """The rule results saved with a snapshot (the rules as they were then)."""
    p = root / "rule_checks.json"
    return json.loads(p.read_text(encoding="utf-8"))["problems"] if p.exists() else None


def summarize(drafts: list[dict], labels: list[dict], checks: dict | None = None) -> dict:
    """`checks` = saved rule results (a snapshot); None = run the current rules."""
    checks = checks if checks is not None else {d["id"]: rule_check(d) for d in drafts}
    failing = Counter(_rule_name(p) for ps in checks.values() for p in ps)
    by_track: dict[str, list[int]] = {}
    for d in drafts:
        by_track.setdefault(d["track"], [0, 0])
        by_track[d["track"]][0] += not checks[d["id"]]
        by_track[d["track"]][1] += 1
    rated = [r for r in labels if r.get("verdict") in VERDICTS]
    scores = [float(r["score"]) for r in rated if (r.get("score") or "").strip()]
    raters = Counter((r.get("rated_by") or "").strip() or "unknown" for r in rated)
    verdicts = Counter(r["verdict"] for r in rated)
    bad = [r.get("verdict") for r in labels if r.get("verdict") and r["verdict"] not in VERDICTS]
    return {
        "drafts": len(drafts), "rule_pass": sum(not p for p in checks.values()),
        "rule_pass_rate": ratio(sum(not p for p in checks.values()), len(drafts)),
        "failing_rules": failing.most_common(), "by_track": by_track,
        "problems": checks, "rated": len(rated), "verdicts": dict(verdicts),
        "sendable_rate": ratio(verdicts["send_as_is"] + verdicts["small_edit"], len(rated)),
        "as_is_rate": ratio(verdicts["send_as_is"], len(rated)),
        "invalid_labels": bad,
        "score_mean": round(sum(scores) / len(scores), 1) if scores else None,
        "rated_by": dict(raters),
        "by_track_verdicts": {t: dict(Counter(r["verdict"] for r in rated if r["track"] == t))
                              for t in by_track},
    }


def compare(root: Path = ROOT, before: Path = BEFORE) -> dict:
    """Both measurements. "before" uses the rules saved with it, and also the current
    rules, to show whether the new checks catch what the human review found."""
    b_drafts, a_drafts = load(before), load(root)
    out = {"after": summarize(a_drafts, read_labels(root)) if a_drafts else None,
           "before": None}
    if b_drafts:
        out["before"] = summarize(b_drafts, read_labels(before), frozen_checks(before))
        out["before_current_rules"] = summarize(b_drafts, read_labels(before))
    return out
