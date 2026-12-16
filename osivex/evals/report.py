"""docs/evals.md and the README metrics table, from what is in the repository:
finder cases and live results, saved drafts and labels, checker summaries and labels.
A metric whose labels are not done yet says so; nothing is filled in by guess."""
from __future__ import annotations

import re
from pathlib import Path

from osivex.evals import checker as ce
from osivex.evals import drafts as de
from osivex.evals import finder as fe_m
from osivex.evals.issue_types import ISSUE_TYPES
from osivex.evals.metrics import frac, pct

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "evals.md"
README = REPO / "README.md"
START, END = "<!-- evals:start -->", "<!-- evals:end -->"
AWAIT = "awaiting labels"


def gather() -> dict:
    from osivex import finder_eval as fev
    return {"cases": fev.load_cases(), "replay": fe_m.replay_summary(),
            "live": fe_m.latest_live(), "drafts": de.compare(),
            "checker": ce.collect()}


def table(g: dict) -> list[str]:
    """The short table for README.md."""
    rows = ["| Eval | Dataset | Result |", "|---|---|---|"]
    c = g["checker"]
    if c["cities"] and c["bad"]:
        o, cb = c["metrics"]["overall"], c["cities"]["overall"]
        b = c["bad"]["overall"]
        rows.append(f"| Checker (axe) vs manual testing | 3 city sites + W3C BAD (4 pages), "
                    f"labelled by hand | precision {frac(o['yes'], o['yes'] + o['no'])} "
                    f"({o['unsure']} unsure); recall on cities "
                    f"{frac(cb['found_real'], cb['found_real'] + cb['missed'])}, on W3C BAD "
                    f"{frac(b['found_real'], b['found_real'] + b['missed'])} barriers |")
    else:
        rows.append(f"| Checker (axe) vs manual testing | 3 city sites + W3C BAD | {AWAIT} |")
    live = g["live"]
    if live:
        s = live["summary"]
        rows.append(f"| Contact finder (live, {live['model']}) | {s['cases']} synthetic cases | "
                    f"hit {pct(s['hit_rate'])}, role hit {pct(s['role_hit_rate'])}, "
                    f"precision {pct(s['precision'])}, wrong auto-filled {s['wrong_found']}, "
                    f"~{s['tokens_mean']} tokens/case |")
    rp = g["replay"]
    rows.append(f"| Contact finder rules (offline replay) | {rp['replays']} recorded answers | "
                f"{rp['passed']}/{rp['replays']} pass |")
    b, a = g["drafts"]["before"], g["drafts"]["after"]
    if b and a:
        def human(d):
            if d["rated"] < d["drafts"]:
                return AWAIT
            return f"{d['verdicts'].get('send_as_is', 0)}/{d['drafts']} send as is"
        rows.append(f"| Email drafts, before → after Writer fixes | 12 synthetic, 3 tracks | "
                    f"rule checks {frac(b['rule_pass'], b['drafts'])} → "
                    f"{frac(a['rule_pass'], a['drafts'])}; human: {human(b)} → {human(a)}"
                    f"{pending_note(a)} |")
    return rows


def pending_note(d: dict) -> str:
    """Honest about who rated: the AI reviewer's labels before Art confirms them."""
    pending = sum(n for who, n in d["rated_by"].items() if "pending" in who)
    return f" (AI reviewer, {pending} pending Art's confirmation)" if pending else ""


def _checker_section(c: dict) -> list[str]:
    out = ["## A. Checker vs manual testing", "",
           "**Question:** how many axe findings are real (precision), and how many real "
           "barriers axe finds at all (recall)?", "",
           "**Data:** three city websites from the target list that do not block automated "
           "access (homepage plus up to two key pages; ids city-a, city-b, city-c, real names "
           "kept out of git), and the four inaccessible pages of the W3C BAD demo.", "",
           "**Method:** the checker (axe-core 4.10, WCAG 2.0/2.1 A and AA rules, with its "
           "decorative-image filter) runs on each page. One labelling row is one (page, axe "
           "rule) pair, with up to three example selectors. The tester checks each pair in "
           "ANDI, with the keyboard and a screen reader, and marks it yes / no / unsure. The "
           "tester also writes down every barrier axe did not report (`missed_by_axe`). For "
           "W3C BAD, recall is measured against W3C's own published list of the demo's "
           "barriers (A/AA, one barrier type per page; see "
           "`evals/checker/w3c-bad/README.md`).", "",
           "- precision = yes / (yes + no); unsure answers are reported but left out",
           "- recall = real issues axe found / (real issues axe found + issues axe missed)", "",
           "Labelling progress: " + ", ".join(f"{k} {v}" for k, v in c["progress"].items()),
           ""]
    m = c["metrics"]
    if not m:
        return out + [f"Results: {AWAIT}.", ""]

    def row(name, s):
        return (f"| {name} | {frac(s['yes'], s['yes'] + s['no'])} | {s['unsure']} | "
                f"{frac(s['found_real'], s['found_real'] + s['missed'])} |")
    out += ["Recall counts different things: on a city site, one real issue (an axe "
            "finding marked yes, or one `missed_by_axe` row); on W3C BAD, one barrier type "
            "per page from W3C's list. So the two recalls are shown apart and never added "
            "up.", "",
            "| Site | Precision (yes / yes+no) | Unsure | Recall |", "|---|---|---|---|"]
    for sid, s in m["per_site"].items():
        if sid != ce.BAD_ID:
            out.append(row(sid if s["axe_rows"] else f"{sid} (axe found nothing)", s))
    if c["cities"]:
        out.append(row("**cities**", c["cities"]["overall"]))
    if ce.BAD_ID in m["per_site"]:
        out.append(row("**W3C BAD**", m["per_site"][ce.BAD_ID]))
    o = m["overall"]
    out += ["", f"Precision over everything: {frac(o['yes'], o['yes'] + o['no'])} "
            f"(plus {o['unsure']} unsure). The unsure rows are markup errors in lists "
            "(`list`, `dlitem`, `definition-list`) with no effect the tester could hear or "
            "see in ANDI or VoiceOver.", ""]
    for title, mm in (("City sites", c["cities"]), ("W3C BAD", c["bad"])):
        if not mm:
            continue
        out += [f"Recall by issue type, {title}:", "",
                "| Issue type | Found by axe | Missed | Recall |", "|---|---|---|---|"]
        for t, v in sorted(mm["by_type"].items(), key=lambda kv: (-kv[1]["missed"], kv[0])):
            out.append(f"| {ISSUE_TYPES[t]} | {v['found']} | {v['missed']} | "
                       f"{frac(v['found'], v['found'] + v['missed'])} |")
        if mm["most_missed"]:
            out += ["", "Missed most: " + ", ".join(
                f"{ISSUE_TYPES[t].lower()} ({n})" for t, n in mm["most_missed"][:3]) + "."]
        out.append("")
    return out + [CHECKER_FINDINGS, ""]


CHECKER_FINDINGS = """**What the manual pass found that axe did not** (city sites, in plain words):

- **Keyboard traps and focus.** On two of three city sites the main mega menu sends Tab
  out of the page to the browser after the last submenu item; on the third a pop-up
  does not keep focus inside it. axe does not press keys, so it cannot see this. These
  were the most serious issues found.
- **Link purpose.** Many links with the same text ("View All", "Email") that go to
  different places. axe checks that a link has a name, not that the name is useful.
- **Headings.** No h1, or headings that skip levels. These are best-practice rules in
  axe and are not in the WCAG A/AA tag set the checker uses.
- **Image text that exists but is wrong.** An alt text that is a file name, and a
  template bug that renders "undefined". axe only checks that alt text exists.

On the city sites, every axe finding the tester could judge was real (no false
alarms), but axe found only a small part of what a manual pass finds. On one city site
axe found nothing at all, while the manual pass found eight issues, two of them
serious. This is the reason the agent treats axe findings as hints and every email
needs a manual check (CLAUDE.md, rule 4)."""


def _finder_section(g: dict) -> list[str]:
    cases, rp, live = g["cases"], g["replay"], g["live"]
    out = ["## B. Contact finder", "",
           f"**Data:** {len(cases)} cases on saved pages (`evals/finder/`): the W3C BAD demo, "
           "three synthetic copies of Stage 4 cities, and synthetic cases for each rule: a "
           "second-domain address with a clear label (a candidate for review, never filled "
           "in), a bare third-party address, a web vendor's \"Website by\" address, a site "
           "with only info@, an ADA coordinator on a separate page, an obfuscated address, "
           "contacts only in a PDF, and a prompt injection on the page.", "",
           "**Offline (CI):** recorded model answers go through the real finder code "
           f"(address on a fetched page, ownership, candidate, injection). {rp['passed']} of "
           f"{rp['replays']} replays pass.", "",
           "**Live (on demand):** `python -m osivex.evals finder --live` runs the real model "
           "on the same saved pages, with no real site opened.", ""]
    if not live:
        return out + ["Live results: not run yet.", ""]
    s = live["summary"]
    out += [f"Last live run: {live['date']}, model {live['model']} (effort {live['effort']}).",
            "", "| Metric | Result |", "|---|---|",
            f"| Hit rate (expected address returned, right kind) | {frac(s['hits'], s['address_cases'])} |",
            f"| Role hit rate (of hits) | {frac(s['role_hits'], s['hits'])} |",
            f"| Precision (returned addresses that are right) | {frac(s['correct_produced'], s['produced'])} |",
            f"| Wrong address auto-filled (would go into To) | {s['wrong_found']} |",
            f"| Correct not-found | {frac(s['not_found_correct'], s['not_found_cases'])} |",
            f"| Tokens per case | mean {s['tokens_mean']}, max {s['tokens_max']} |", "",
            "| Case | Expected | Got | Tokens |", "|---|---|---|---|"]
    for o in live["outcomes"]:
        got = o["status"].replace("contact_", "") + (f" {o['email']}" if o["email"] else "")
        out.append(f"| {o['id']} | {o['expected']} | {got}{' ✗' if o['wrong'] else ''} | "
                   f"{o['tokens']} |")
    return out + [""]


def _drafts_block(title: str, d: dict, checks_note: str) -> list[str]:
    out = [f"### {title}", "",
           f"Rule checks ({checks_note}): {frac(d['rule_pass'], d['drafts'])} drafts pass "
           "every rule. By track: " + ", ".join(f"{t} {frac(*v)}"
                                                for t, v in d["by_track"].items()) + "."]
    if d["failing_rules"]:
        out.append("Failing rules: " + ", ".join(f"{r} ({n})" for r, n in d["failing_rules"])
                   + ".")
    out.append("")
    if d["rated"] < d["drafts"]:
        return out + [f"Human rating: {AWAIT} ({d['rated']}/{d['drafts']} rated).", ""]
    v = d["verdicts"]
    raters = "; ".join(f"{who} ({n})" for who, n in d["rated_by"].items())
    out += [f"Human rating: send as is {v.get('send_as_is', 0)}, small edit "
            f"{v.get('small_edit', 0)}, would not send {v.get('would_not_send', 0)}; "
            f"mean score {d['score_mean']}/10. Rated by: {raters}.", "",
            "| Track | Send as is | Small edit | Would not send |", "|---|---|---|---|"]
    for t, tv in d["by_track_verdicts"].items():
        out.append(f"| {t} | {tv.get('send_as_is', 0)} | {tv.get('small_edit', 0)} | "
                   f"{tv.get('would_not_send', 0)} |")
    return out + [""]


def _drafts_section(g: dict) -> list[str]:
    b, a, bc = g["before"], g["after"], g.get("before_current_rules")
    out = ["## C. Email drafts", "",
           "**Data:** 12 drafts from synthetic findings: 4 Direct and 4 Partner (two with a "
           "video link, two without), and 4 Hire-1099 (no video, by rule). The same 12 "
           "inputs were used for both measurements. Before: `evals/drafts/before/`, after: "
           "`evals/drafts/`.", "",
           "**Automatic:** the Writer's rule checks run again on the saved drafts: offer, "
           "sample link, link count, banned words, exact counts, WCAG numbers, prices, "
           "length, blank lines, and (added after the first measurement) the Partner site "
           "wording, NVDA, \"small\", and legal claims without known facts.", "",
           "**Human:** each draft is rated send as is / small edit / would not send, with a "
           "note and a score out of 10. The first pass is an AI reviewer (Claude); the tester "
           "then confirms or changes it. `rated_by` in each labels.csv says which.", ""]
    if not (b or a):
        return out + ["Drafts: not generated yet.", ""]
    if b:
        out += _drafts_block("Before (first Writer version, 2026-12-11)", b,
                             "the rules of that time")
        out += ["What the review found: Partner emails called the client's site the "
                "agency's own (\"your homepage\"), three of them badly enough not to send; "
                "Hire emails named NVDA, which the tester does not use; two findings made "
                "Direct and Partner emails run past 110 words; the Direct offer paragraph "
                "was dense.", ""]
    if bc:
        out += [f"The current rules on the *before* drafts: {frac(bc['rule_pass'], bc['drafts'])} "
                "pass. Failing: " + ", ".join(f"{r} ({n})" for r, n in bc["failing_rules"])
                + ". The new checks flag the wrong site wording, NVDA, \"small\" and the "
                "length, so those problems cannot come back unnoticed. A dense paragraph "
                "or an awkward subject is still for the human review.", ""]
    out += ["**Writer changes between the two measurements** (2026-12-14): one finding per "
            "email; Partner names the client site (\"the <client> site you built\") and "
            "never says \"your homepage\"; Hire lists only JAWS, VoiceOver and ANDI and may "
            "say WCAG (criterion numbers still banned); \"small\" dropped from the intro; "
            "the Direct compliance date gets its own paragraph; the closing call to action "
            "varies; a compliance date only when the facts are known (public entity with a "
            "population, clinic with 15+ employees), otherwise a neutral line with no date "
            "or legal claim. The word limit stays at 110.", ""]
    if a:
        out += _drafts_block("After (2026-12-14)", a, "current rules")
    return out


LIMITS = """## Limits of this evaluation

- **Small n.** Three city sites, four demo pages, about ten finder cases and twelve
  drafts. One more mistake moves a percentage by ten points or more, so read the
  fractions, not only the percentages.
- **One tester.** Every manual label comes from one person (a DHS Trusted Tester), with
  no second rater and no agreement measure. "Missed by axe" lists only what that person
  found in the time spent.
- **Recall is bounded by the manual pass.** An issue neither axe nor the tester found
  does not count, so recall on the city sites is an upper bound. On W3C BAD the
  ground truth is W3C's published list, counted as barrier types per page, not
  instances.
- **Synthetic data.** Finder cases and email findings are made up (real organizations
  stay out of git). They were written by the same people who wrote the rules, so a
  perfect live score mainly shows that the known cases work. It says little about
  the variety of real sites.
- **Live sites change.** A city site can return different pages or content between two
  runs (one city went from 3 findings to 0 between runs on the same day). The labels
  belong to the run saved in out/evals/checker/<id>/raw.json.
- **Model nondeterminism.** Live finder runs and drafts change from run to run and from
  model version to model version. The date and model of the run are recorded. The
  offline replays and rule checks are deterministic, but they test the code, not the
  model.
- **Unit of labelling.** A checker row is a (page, rule) pair judged from up to three
  example elements, not every element axe flagged.
"""


def render(g: dict) -> str:
    parts = ["# Evaluations", "",
             "How well the agent's parts work, measured on small labelled datasets. "
             "Regenerate with `python -m osivex.evals --report`.", "",
             "## Summary", "", *table(g), "", *_checker_section(g["checker"]),
             *_finder_section(g), *_drafts_section(g["drafts"]), LIMITS,
             "## How to run", "",
             "```",
             "python -m osivex.evals --offline           # CI: finder replays + rule checks on saved drafts",
             "python -m osivex.evals checker-run         # network: checker on 3 cities + W3C BAD, writes label files",
             "python -m osivex.evals checker-summarize   # after labelling: counts-only summaries for git",
             "python -m osivex.evals finder --live       # Claude API: finder on saved pages",
             "python -m osivex.evals drafts --live       # Claude API: 12 drafts",
             "python -m osivex.evals --report            # this file and the README table",
             "```", ""]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(parts))


def update_readme(rows: list[str], path: Path = README) -> None:
    text = path.read_text(encoding="utf-8")
    block = f"{START}\n" + "\n".join(rows) + f"\n\nMethod and limits: [docs/evals.md](docs/evals.md).\n{END}"
    if START in text:
        text = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, text, flags=re.S)
    else:
        text = text.rstrip() + "\n\n## Evaluations\n\n" + block + "\n"
    path.write_text(text, encoding="utf-8")


def write(doc: Path = DOC, readme: Path = README) -> dict:
    g = gather()
    doc.write_text(render(g), encoding="utf-8")
    update_readme(table(g), readme)
    return g
