"""Checker vs manual testing: precision and recall of the axe findings.

Labelling unit: one (page, axe rule) pair, the way a finding reaches an email ("this
page has this problem"), with the node count and up to three example selectors. The
checker's own filter (decorative images) is applied first, so the rows are what the
checker reports, not raw axe output.

Files:
- cities (real sites): everything with a URL, selector or page text stays in out/
  (git-ignored): out/evals/checker/<id>/labels.csv, raw.json, and ids.csv (id -> real
  name). After labelling, `summarize` writes evals/checker/<id>/summary.json with counts
  and rule ids only; that file is the only one in git.
- W3C BAD (public demo): evals/checker/w3c-bad/labels.csv in git, and
  evals/checker/w3c-bad/barriers.csv: W3C's published barriers for the four "before"
  pages, in our own words, as ground truth for recall.

labels.csv has one `section` column: `axe_finding` rows are filled by the run (Art sets
`confirmed` = yes / no / unsure and `notes`); `missed_by_axe` rows are added by Art
(page, issue, issue_type, how_found = ANDI / keyboard / screen reader, severity).

Metrics: precision = yes / (yes + no), unsure left out; recall = axe-found real issues
/ (axe-found real issues + missed_by_axe). For W3C BAD a barrier counts as found when a
confirmed row on its page has one of the barrier's axe rules.
"""
from __future__ import annotations

import csv
import re
import json
from collections import Counter, defaultdict
from pathlib import Path

from osivex.evals.issue_types import ISSUE_TYPES, rule_type
from osivex.evals.metrics import precision, recall

REPO = Path(__file__).resolve().parents[2]
GIT_ROOT = REPO / "evals" / "checker"
OUT_ROOT = REPO / "out" / "evals" / "checker"
BAD_ID = "w3c-bad"
BAD_BASE = "https://www.w3.org/WAI/demos/bad/before/"
BAD_PAGES = {"home": BAD_BASE + "home.html", "news": BAD_BASE + "news.html",
             "tickets": BAD_BASE + "tickets.html", "survey": BAD_BASE + "survey.html"}
CITY_IDS = ["city-a", "city-b", "city-c"]

FIELDS = ["section", "page", "page_url", "rule", "issue_type", "impact", "count",
          "selectors", "help", "confirmed", "issue", "how_found", "severity", "notes"]
CONFIRMED = ("yes", "no", "unsure")
HOW_FOUND = ("ANDI", "keyboard", "screen reader")
SEVERITY = ("critical", "serious", "moderate", "minor")


# ---- running the checker ----------------------------------------------------------

def rows_from_loads(loads: list[tuple[str, str, list[dict]]]) -> list[dict]:
    """(page label, page url, raw axe violations) -> axe_finding rows, after the
    checker's decorative-image filter. Pure: tested without a browser."""
    from osivex.checker import _meaningful_nodes
    rows = []
    for label, url, violations in loads:
        for v in violations:
            nodes, _ = _meaningful_nodes(v)
            if not nodes:
                continue
            rows.append({
                "section": "axe_finding", "page": label, "page_url": url, "rule": v["id"],
                "issue_type": rule_type(v["id"]), "impact": v.get("impact") or "",
                "count": len(nodes),
                "selectors": " | ".join(" ".join(map(str, n.get("target", [])))
                                        for n in nodes[:3]),
                "help": v.get("help", ""), "confirmed": "", "issue": "", "how_found": "",
                "severity": "", "notes": ""})
    return rows


def missed_template(pages: list[str]) -> list[dict]:
    """One empty missed_by_axe row per page, to show Art the format."""
    return [{**{k: "" for k in FIELDS}, "section": "missed_by_axe", "page": p}
            for p in pages]


def write_labels(path: Path, rows: list[dict], keep_existing: bool = True,
                 pages: list[str] | None = None) -> None:
    """Write labels.csv; labels Art already typed for the same (page, rule) are kept,
    and so are his missed_by_axe rows."""
    old = read_labels(path) if keep_existing and path.exists() else []
    typed = {(r["page"], r["rule"]): r for r in old if r["section"] == "axe_finding"}
    for r in rows:
        prev = typed.get((r["page"], r["rule"]))
        if prev:
            r["confirmed"], r["notes"] = prev.get("confirmed", ""), prev.get("notes", "")
    missed = [r for r in old if r["section"] == "missed_by_axe"]
    if not missed and pages != []:
        missed = missed_template(pages or list(dict.fromkeys(r["page"] for r in rows)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows + missed)


def read_labels(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def _check(url: str, max_pages: int) -> tuple[dict, list[tuple[str, list[dict]]]]:
    from osivex.checker import check_site
    seen: list[tuple[str, list[dict]]] = []
    res = check_site(url, max_pages=max_pages,
                     on_load=lambda ld: seen.append((ld.final_url, ld.violations)))
    res = res.to_dict()
    return res, loads_checked(res, seen)


def loads_checked(res: dict, seen: list[tuple[str, list[dict]]]
                  ) -> list[tuple[str, list[dict]]]:
    """The loads the checker counted: status ok, each final URL once (a duplicate after
    a redirect is loaded again, but not counted)."""
    checked = {p["final_url"] for p in res["pages"] if p["status"] == "ok"}
    out, used = [], set()
    for u, v in seen:
        if u in checked and u not in used:
            used.add(u)
            out.append((u, v))
    return out


def run_cities(targets_csv: Path, manual_queue: Path | None = None, log=print) -> None:
    """Check the first three targets that are not blocked; real names stay in out/."""
    blocked = set()
    if manual_queue and manual_queue.exists():
        with manual_queue.open(newline="", encoding="utf-8") as f:
            blocked = {r["url"] for r in csv.DictReader(f) if "blocked" in r.get("reason", "")}
    with targets_csv.open(newline="", encoding="utf-8") as f:
        targets = [r for r in csv.DictReader(f) if r.get("url") and r["url"] not in blocked]
    ids = []
    for sid, t in zip(CITY_IDS, targets):
        log(f"{sid}: checking (home + up to 2 key pages) ...")
        res, loads = _check(t["url"], 3)
        if res.get("blocked") or res.get("error"):
            log(f"{sid}: not checked ({res.get('blocked') or res.get('error')}); skipped")
            continue
        labelled = [(f"p{i + 1}", u, v) for i, (u, v) in enumerate(loads)]
        d = OUT_ROOT / sid
        d.mkdir(parents=True, exist_ok=True)
        (d / "raw.json").write_text(json.dumps({"org": t["org"], "url": t["url"],
                                                "check": res}, indent=1), encoding="utf-8")
        rows = rows_from_loads(labelled)
        write_labels(d / "labels.csv", rows, pages=[p for p, _, _ in labelled])
        ids.append({"id": sid, "org": t["org"], "url": t["url"],
                    "pages": " ".join(f"p{i + 1}={u}" for i, (u, _) in enumerate(loads))})
        log(f"{sid}: {len(loads)} page(s), {len(rows)} (page, rule) rows -> {d / 'labels.csv'}")
    with (OUT_ROOT / "ids.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["id", "org", "url", "pages"])
        w.writeheader()
        w.writerows(ids)


def run_bad(log=print) -> None:
    """The four W3C BAD "before" pages, each checked on its own."""
    loads, raw = [], {}
    for name, url in BAD_PAGES.items():
        log(f"{BAD_ID}: checking {name} ...")
        res, seen = _check(url, 1)
        raw[name] = res
        loads += [(name, u, v) for u, v in seen]
    (OUT_ROOT / BAD_ID).mkdir(parents=True, exist_ok=True)
    (OUT_ROOT / BAD_ID / "raw.json").write_text(json.dumps(raw, indent=1), encoding="utf-8")
    rows = rows_from_loads(loads)
    # No missed_by_axe rows: W3C's barriers.csv is the ground truth for recall here.
    write_labels(GIT_ROOT / BAD_ID / "labels.csv", rows, pages=[])
    log(f"{BAD_ID}: {len(rows)} (page, rule) rows -> {GIT_ROOT / BAD_ID / 'labels.csv'}")


# ---- labels -> metrics --------------------------------------------------------------

def how_found_ok(value: str) -> bool:
    """One method or several: "keyboard + screen reader"."""
    parts = [p.strip() for p in re.split(r"[+,]", value)]
    return all(p in HOW_FOUND for p in parts)


def label_problems(rows: list[dict]) -> list[str]:
    """Values outside the allowed lists, so a typo does not silently drop a row."""
    out = []
    for i, r in enumerate(rows, start=2):
        if r["section"] == "axe_finding" and r["confirmed"] and \
                r["confirmed"].lower() not in CONFIRMED:
            out.append(f"line {i}: confirmed {r['confirmed']!r} (use {'/'.join(CONFIRMED)})")
        if r["section"] == "missed_by_axe" and r.get("issue"):
            if r["issue_type"] not in ISSUE_TYPES:
                out.append(f"line {i}: issue_type {r['issue_type']!r} "
                           f"(use one of {', '.join(ISSUE_TYPES)})")
            if r["how_found"] and not how_found_ok(r["how_found"]):
                out.append(f"line {i}: how_found {r['how_found']!r} (use {'/'.join(HOW_FOUND)}, "
                           f"or several joined with +)")
        if r["section"] not in ("axe_finding", "missed_by_axe"):
            out.append(f"line {i}: section {r['section']!r}")
    return out


def site_summary(sid: str, rows: list[dict]) -> dict:
    """Counts only: rule ids, issue types, labels. No URL, selector or page text, so a
    city's summary may go into git."""
    axe = [r for r in rows if r["section"] == "axe_finding"]
    missed = [r for r in rows if r["section"] == "missed_by_axe" and r.get("issue")]
    rules: dict[str, Counter] = defaultdict(Counter)
    for r in axe:
        rules[r["rule"]][(r["confirmed"] or "unlabelled").lower()] += 1
    return {
        "id": sid, "pages": len({r["page"] for r in rows}),
        "axe_rows": len(axe), "labelled": sum(bool(r["confirmed"]) for r in axe),
        "rules": {k: dict(v) for k, v in sorted(rules.items())},
        "found_real_by_type": dict(Counter(rule_type(r["rule"]) for r in axe
                                           if r["confirmed"].lower() == "yes")),
        "missed_by_type": dict(Counter(r["issue_type"] for r in missed)),
        "missed_how_found": dict(Counter(r["how_found"] or "not given" for r in missed)),
    }


def read_barriers(path: Path = GIT_ROOT / BAD_ID / "barriers.csv") -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if not r["page"].startswith("#")]


def bad_summary(rows: list[dict], barriers: list[dict]) -> dict:
    """W3C BAD: precision from Art's labels, recall against W3C's barriers (A/AA)."""
    s = site_summary(BAD_ID, rows)
    yes_rules = defaultdict(set)
    for r in rows:
        if r["section"] == "axe_finding" and r["confirmed"].lower() == "yes":
            yes_rules[r["page"]].add(r["rule"])
    found, missed = Counter(), Counter()
    detail = []
    for b in barriers:
        rules = set(b["axe_rules"].split())
        hit = bool(rules & yes_rules[b["page"]])
        (found if hit else missed)[b["issue_type"]] += 1
        detail.append({"page": b["page"], "barrier_id": b["barrier_id"], "found": hit})
    s["barriers"] = len(barriers)
    s["barriers_found"] = sum(found.values())
    s["found_real_by_type"] = dict(found)
    s["missed_by_type"] = dict(missed)
    s["barrier_detail"] = detail
    return s


def metrics(summaries: list[dict]) -> dict:
    """Per site and overall precision / recall, and recall by issue type."""
    per_site, tot = {}, Counter()
    types_found, types_missed = Counter(), Counter()
    for s in summaries:
        yes = sum(v.get("yes", 0) for v in s["rules"].values())
        no = sum(v.get("no", 0) for v in s["rules"].values())
        unsure = sum(v.get("unsure", 0) for v in s["rules"].values())
        f_real = sum(s["found_real_by_type"].values())
        miss = sum(s["missed_by_type"].values())
        per_site[s["id"]] = {"yes": yes, "no": no, "unsure": unsure,
                             "precision": precision(yes, no), "found_real": f_real,
                             "missed": miss, "recall": recall(f_real, miss),
                             "labelled": s["labelled"], "axe_rows": s["axe_rows"]}
        tot.update(yes=yes, no=no, unsure=unsure, found_real=f_real, missed=miss)
        types_found.update(s["found_real_by_type"])
        types_missed.update(s["missed_by_type"])
    by_type = {t: {"found": types_found[t], "missed": types_missed[t],
                   "recall": recall(types_found[t], types_missed[t])}
               for t in ISSUE_TYPES if types_found[t] or types_missed[t]}
    return {"per_site": per_site,
            "overall": {**tot, "precision": precision(tot["yes"], tot["no"]),
                        "recall": recall(tot["found_real"], tot["missed"])},
            "by_type": by_type,
            "most_missed": sorted(((t, v["missed"]) for t, v in by_type.items() if v["missed"]),
                                  key=lambda x: -x[1])}


def labelling_done(rows: list[dict]) -> bool:
    axe = [r for r in rows if r["section"] == "axe_finding"]
    return all(r["confirmed"] for r in axe)   # a page set with no axe rows is done


def summarize_cities(log=print) -> list[str]:
    """Labelled city files in out/ -> evals/checker/<id>/summary.json (counts only)."""
    done = []
    for sid in CITY_IDS:
        p = OUT_ROOT / sid / "labels.csv"
        if not p.exists():
            continue
        rows = read_labels(p)
        bad = label_problems(rows)
        if bad:
            log(f"{sid}: fix labels first: " + "; ".join(bad[:5]))
            continue
        if not labelling_done(rows):
            log(f"{sid}: not fully labelled yet")
            continue
        (GIT_ROOT / sid).mkdir(parents=True, exist_ok=True)
        (GIT_ROOT / sid / "summary.json").write_text(
            json.dumps(site_summary(sid, rows), indent=1) + "\n", encoding="utf-8")
        done.append(sid)
    return done


def collect() -> dict:
    """What the report needs: summaries of fully labelled sites, and progress."""
    summaries, progress = [], {}
    for sid in CITY_IDS:
        p = GIT_ROOT / sid / "summary.json"
        if p.exists():
            s = json.loads(p.read_text(encoding="utf-8"))
            summaries.append(s)
            progress[sid] = f"{s['labelled']}/{s['axe_rows']} labelled"
        elif (OUT_ROOT / sid / "labels.csv").exists():
            rows = read_labels(OUT_ROOT / sid / "labels.csv")
            axe = [r for r in rows if r["section"] == "axe_finding"]
            progress[sid] = f"{sum(bool(r['confirmed']) for r in axe)}/{len(axe)} labelled"
        else:
            progress[sid] = "not run"
    bad_labels = GIT_ROOT / BAD_ID / "labels.csv"
    if bad_labels.exists():
        rows = read_labels(bad_labels)
        axe = [r for r in rows if r["section"] == "axe_finding"]
        progress[BAD_ID] = f"{sum(bool(r['confirmed']) for r in axe)}/{len(axe)} labelled"
        if labelling_done(rows) and not label_problems(rows):
            summaries.append(bad_summary(rows, read_barriers()))
    else:
        progress[BAD_ID] = "not run"
    cities = [s for s in summaries if s["id"] != BAD_ID]
    bad = [s for s in summaries if s["id"] == BAD_ID]
    # Recall has a different ground truth on the cities (the tester's manual pass) and
    # on W3C BAD (W3C's list), so the two are also reported apart.
    return {"summaries": summaries, "progress": progress,
            "metrics": metrics(summaries) if summaries else None,
            "cities": metrics(cities) if cities else None,
            "bad": metrics(bad) if bad else None}
