"""osivex.evals: metrics, label files, summaries, report. No network, no API."""
import csv
import json

import pytest

from osivex.evals import checker as ce
from osivex.evals import drafts as de
from osivex.evals import finder as fm
from osivex.evals import report
from osivex.evals.issue_types import ISSUE_TYPES, RULE_TYPE, rule_type
from osivex.evals.metrics import frac, pct, precision, recall


def test_metrics_never_invent_a_number_from_nothing():
    assert precision(0, 0) is None and recall(0, 0) is None
    assert pct(None) == "n/a" and frac(0, 0) == "n/a (0 items)"
    assert precision(3, 1) == 0.75 and recall(1, 3) == 0.25 and frac(7, 9) == "7/9 (78%)"


def test_issue_types_cover_every_mapped_rule():
    assert set(RULE_TYPE.values()) <= set(ISSUE_TYPES)
    assert rule_type("aria-required-attr") == "aria" and rule_type("made-up") == "other"


# ---- checker labels ----------------------------------------------------------------

def v(rule, n=2, html='<a href="/x"></a>'):
    return {"id": rule, "impact": "serious", "help": f"{rule} help",
            "nodes": [{"target": [f"#e{i}"], "html": html} for i in range(n)]}


def test_rows_from_loads_one_row_per_page_and_rule_decorative_filtered():
    spacer = v("image-alt", 3, '<img src="spacer.gif" width="1" height="1">')
    rows = ce.rows_from_loads([("p1", "https://x/", [v("link-name", 5), spacer]),
                               ("p2", "https://x/pay", [v("label", 1)])])
    assert [(r["page"], r["rule"], r["count"]) for r in rows] == \
        [("p1", "link-name", 5), ("p2", "label", 1)]
    assert rows[0]["selectors"] == "#e0 | #e1 | #e2" and rows[0]["issue_type"] == "links"


def test_write_labels_keeps_what_art_typed(tmp_path):
    p = tmp_path / "labels.csv"
    rows = ce.rows_from_loads([("p1", "https://x/", [v("link-name")])])
    ce.write_labels(p, rows)
    typed = ce.read_labels(p)
    assert [r["section"] for r in typed] == ["axe_finding", "missed_by_axe"]
    typed[0]["confirmed"], typed[0]["notes"] = "yes", "heard 'link'"
    typed[1].update(issue="focus hidden", issue_type="keyboard", how_found="keyboard")
    with p.open("w", newline="") as f:
        w = csv.DictWriter(f, ce.FIELDS)
        w.writeheader()
        w.writerows(typed)
    ce.write_labels(p, ce.rows_from_loads([("p1", "https://x/", [v("link-name")])]))
    again = ce.read_labels(p)
    assert again[0]["confirmed"] == "yes" and again[1]["issue"] == "focus hidden"


def labelled(rows):
    return [{**{k: "" for k in ce.FIELDS}, **r} for r in rows]


CITY = labelled([
    {"section": "axe_finding", "page": "p1", "page_url": "https://real.example/",
     "rule": "link-name", "selectors": "#real", "confirmed": "yes"},
    {"section": "axe_finding", "page": "p1", "page_url": "https://real.example/",
     "rule": "color-contrast", "confirmed": "no"},
    {"section": "axe_finding", "page": "p2", "page_url": "https://real.example/pay",
     "rule": "label", "confirmed": "unsure"},
    {"section": "missed_by_axe", "page": "p1", "issue": "focus not visible",
     "issue_type": "keyboard", "how_found": "keyboard"},
    {"section": "missed_by_axe", "page": "p2", "issue": "", "issue_type": ""},  # template
])


def test_site_summary_has_counts_only_no_urls_or_selectors():
    s = ce.site_summary("city-a", CITY)
    text = json.dumps(s)
    assert "real.example" not in text and "#real" not in text and "focus" not in text
    assert s["rules"]["link-name"] == {"yes": 1} and s["missed_by_type"] == {"keyboard": 1}
    assert s["labelled"] == 3 and s["axe_rows"] == 3


def test_metrics_per_site_overall_and_by_type():
    m = ce.metrics([ce.site_summary("city-a", CITY)])
    a = m["per_site"]["city-a"]
    assert (a["yes"], a["no"], a["unsure"], a["precision"]) == (1, 1, 1, 0.5)
    assert (a["found_real"], a["missed"], a["recall"]) == (1, 1, 0.5)
    assert m["by_type"]["keyboard"] == {"found": 0, "missed": 1, "recall": 0.0}
    assert m["most_missed"] == [("keyboard", 1)]


def test_label_problems_catch_typos():
    rows = labelled([{"section": "axe_finding", "page": "p1", "rule": "x", "confirmed": "Y"},
                     {"section": "missed_by_axe", "page": "p1", "issue": "i",
                      "issue_type": "focus", "how_found": "NVDA"}])
    probs = ce.label_problems(rows)
    assert len(probs) == 3 and "confirmed 'Y'" in probs[0]


def test_bad_recall_uses_w3c_barriers_and_confirmed_rows_only():
    barriers = [{"page": "home", "barrier_id": "lang", "issue_type": "language",
                 "axe_rules": "html-has-lang"},
                {"page": "home", "barrier_id": "focus", "issue_type": "keyboard",
                 "axe_rules": ""},
                {"page": "news", "barrier_id": "contrast", "issue_type": "contrast",
                 "axe_rules": "color-contrast"}]
    rows = labelled([{"section": "axe_finding", "page": "home", "rule": "html-has-lang",
                      "confirmed": "yes"},
                     {"section": "axe_finding", "page": "news", "rule": "color-contrast",
                      "confirmed": "no"}])
    s = ce.bad_summary(rows, barriers)
    assert s["barriers_found"] == 1 and s["missed_by_type"] == {"keyboard": 1, "contrast": 1}


def test_w3c_bad_barriers_file_is_well_formed():
    bs = ce.read_barriers()
    assert {b["page"] for b in bs} == set(ce.BAD_PAGES)
    assert all(b["issue_type"] in ISSUE_TYPES for b in bs)
    assert len({(b["page"], b["barrier_id"]) for b in bs}) == len(bs)
    assert all(b["level"] == "A/AA" for b in bs)


# ---- finder metrics ------------------------------------------------------------------

def test_finder_summary_counts_hits_roles_precision_and_wrong_found():
    from osivex.contacts import CANDIDATE, FOUND, ContactResult, not_found
    cases = [
        {"id": "a", "expected": {"status": "found", "email": "a@x.gov", "role": "it_webmaster"}},
        {"id": "b", "expected": {"status": "candidate", "email": "b@y.us"}},
        {"id": "c", "expected": {"status": "not_found"}},
        {"id": "d", "expected": {"status": "found", "email": "d@x.gov", "role": "ada_coordinator"}},
    ]
    res = [ContactResult(FOUND, "a@x.gov", role="general_info", input_tokens=100),
           ContactResult(CANDIDATE, "b@y.us", role="clerk_practice_manager", input_tokens=300),
           ContactResult(FOUND, "bad@x.gov", role="general_info"),
           not_found("nothing")]
    s = fm.summarize([fm.outcome(c, r) for c, r in zip(cases, res)])
    assert (s["address_cases"], s["hits"], s["role_hits"]) == (3, 2, 1)
    assert (s["produced"], s["correct_produced"], s["wrong_found"]) == (3, 2, 1)
    assert (s["not_found_cases"], s["not_found_correct"]) == (1, 0)
    assert s["tokens_mean"] == 100 and s["tokens_max"] == 300


# ---- drafts ----------------------------------------------------------------------------

def test_specs_are_four_per_track_and_hire_has_no_video():
    from collections import Counter
    assert Counter(s["track"] for s in de.SPECS) == {"Direct": 4, "Partner": 4, "Hire-1099": 4}
    for t in ("Direct", "Partner"):
        assert sum(s["video"] for s in de.SPECS if s["track"] == t) == 2
    assert not any(s["video"] for s in de.SPECS if s["track"] == "Hire-1099")
    assert all(de.spec_check(s)["findings"] for s in de.SPECS if s["track"] != "Hire-1099")


GOOD_BODY = ("Hi Dana,\n\nI looked at the City of Harlow Springs website and noticed that "
             "some links are announced only as \"link\", so a screen reader user can't tell "
             "where they lead. A few form fields on the payments page have no label either.\n\n"
             "These are quick fixes for a web team. I'd be glad to check 3 key pages for "
             "free and send you a short report like this one: https://osivex.com/sample\n\n"
             "If it is useful, just reply to this email and I will start this week. Thank "
             "you for your time and for keeping the site easy to use for every resident.")


def test_drafts_summary_rule_pass_and_human_labels(tmp_path):
    good = {"id": "direct-1", "track": "Direct", "org": "City of Harlow Springs",
            "video_url": None, "subject": "City of Harlow Springs: two quick website fixes",
            "body": GOOD_BODY, "signature": "Art"}
    bad = {**good, "id": "direct-2", "body": GOOD_BODY + " We guarantee results."}
    de.save([good, bad], tmp_path)
    labels = de.read_labels(tmp_path)
    assert [r["verdict"] for r in labels] == ["", ""]
    s = de.summarize(de.load(tmp_path), labels)
    assert de.rule_check(good) == [] and (s["rule_pass"], s["drafts"]) == (1, 2)
    assert s["rated"] == 0 and s["sendable_rate"] is None
    labels[0]["verdict"], labels[1]["verdict"] = "send_as_is", "would_not_send"
    s = de.summarize(de.load(tmp_path), labels)
    assert s["sendable_rate"] == 0.5 and s["as_is_rate"] == 0.5
    assert ("Banned words", 1) in s["failing_rules"]
    assert "## direct-1" in (tmp_path / "drafts.md").read_text()


# ---- report ----------------------------------------------------------------------------

def test_report_says_awaiting_until_labelled_and_readme_block_is_idempotent(tmp_path):
    g = report.gather()
    text = report.render(g)
    assert "# Evaluations" in text and "Limits of this evaluation" in text
    assert "Small n" in text and "One tester" in text and "nondeterminism" in text
    readme = tmp_path / "README.md"
    readme.write_text("# X\n\nintro\n")
    report.update_readme(["| a |"], readme)
    report.update_readme(["| b |"], readme)
    out = readme.read_text()
    assert out.count(report.START) == 1 and "| b |" in out and "| a |" not in out


def test_offline_cli_passes(capsys):
    from osivex.evals.__main__ import main
    assert main(["--offline"]) == 0
    assert "finder replays:" in capsys.readouterr().out


def test_finder_and_drafts_refuse_without_live():
    from osivex.evals.__main__ import main
    with pytest.raises(SystemExit):
        main(["drafts"])


def test_loads_checked_counts_a_redirect_duplicate_once():
    res = {"pages": [{"final_url": "https://x/", "status": "ok"},
                     {"final_url": "https://x/a", "status": "ok"},
                     {"final_url": "https://x/a", "status": "duplicate"},
                     {"final_url": "https://x/b", "status": "failed"}]}
    seen = [("https://x/", [1]), ("https://x/a", [2]), ("https://x/a", [3]), ("https://x/b", [])]
    assert ce.loads_checked(res, seen) == [("https://x/", [1]), ("https://x/a", [2])]


def test_how_found_may_combine_methods():
    assert ce.how_found_ok("keyboard + screen reader")
    assert ce.how_found_ok("ANDI")
    assert not ce.how_found_ok("keyboard + NVDA")


def test_compare_uses_the_frozen_rules_for_before_and_reports_raters(tmp_path):
    import json
    from osivex.evals import drafts as de
    from osivex.evals.report import pending_note
    after, before = tmp_path, tmp_path / "before"
    d = {"id": "hire-1", "track": "Hire-1099", "org": "Meridian Access Partners",
         "video_url": None, "subject": "1099 tester for Meridian Access Partners",
         "body": "I run OSIVEX, a small accessibility testing firm.", "signature": ""}
    de.save([d], after, keep_labels=False)
    de.save([d], before, keep_labels=False)
    (before / "rule_checks.json").write_text(json.dumps({"problems": {"hire-1": []}}))
    for root, who in ((before, "AI reviewer, confirmed by Art"),
                      (after, "AI reviewer (Claude); pending confirmation by Art")):
        rows = de.read_labels(root)
        rows[0].update(verdict="small_edit", score="6", rated_by=who)
        import csv
        with (root / "labels.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, de.LABEL_FIELDS); w.writeheader(); w.writerows(rows)
    c = de.compare(after, before)
    assert c["before"]["rule_pass"] == 1                 # the rules of that time
    assert c["before_current_rules"]["rule_pass"] == 0   # "small" is flagged now
    assert c["before"]["rated_by"] == {"AI reviewer, confirmed by Art": 1}
    assert pending_note(c["after"]) and not pending_note(c["before"])
    assert c["after"]["score_mean"] == 6.0


def test_generate_starts_with_empty_labels(tmp_path):
    from osivex.evals import drafts as de
    d = {"id": "hire-1", "track": "Hire-1099", "org": "X", "video_url": None,
         "subject": "s", "body": "b", "signature": ""}
    de.save([d], tmp_path)
    p = tmp_path / "labels.csv"
    p.write_text(p.read_text().replace(",s,,,,", ",s,send_as_is,ok,9,Art"))
    de.save([d], tmp_path)                       # re-save keeps labels
    assert de.read_labels(tmp_path)[0]["verdict"] == "send_as_is"
    de.save([d], tmp_path, keep_labels=False)    # new generation: labels cleared
    assert de.read_labels(tmp_path)[0]["verdict"] == ""


@pytest.mark.parametrize("root", [de.ROOT, de.BEFORE])
def test_saved_draft_labels_parse_cleanly(root):
    """An unquoted comma in rated_by once split a row into an extra column."""
    rows = de.read_labels(root)
    assert len(rows) == 12
    for r in rows:
        assert None not in r, r["id"]
        assert r["verdict"] in de.VERDICTS and r["rated_by"].strip()
