"""Output tests: files in out/<org-slug>/. tmp_path only, stubbed check and writer."""
import csv
import json
from datetime import date

from osivex import output
from osivex.pipeline import Target, process

HOME, PAY = "https://x.gov/", "https://x.gov/pay"


def finding(rule, page, selector="#a"):
    return {"rule_id": rule, "impact": "serious", "help": f"{rule} help", "wcag": ["4.1.2"],
            "count": 3, "page": page,
            "examples": [{"selector": selector, "html": "<a>", "page": page}]}


def result(worth=True, error=None):
    return {"url": HOME, "final_url": HOME, "title": "X", "total_violations": 2,
            "error": error, "pages": [{"url": HOME, "violations": 2, "error": None}],
            "findings": [] if error else [finding("link-name", HOME), finding("label", PAY, "#q")],
            "verdict": {"worth_contacting": worth, "reason": "test"}}


def run(tmp_path, res, **kw):
    drafts = []
    summary = process(Target(org="City of X", url=HOME), out_root=tmp_path,
                      check_fn=lambda url, n: res,
                      write_fn=lambda t, r: drafts.append(r) or "SUBJECT: s\n\nbody",
                      log=lambda *_: None, **kw)
    return summary, tmp_path / "city-of-x", drafts


def read_csv(path):
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def test_worth_target_gets_all_three_files(tmp_path):
    summary, d, drafts = run(tmp_path, result())
    assert summary["status"] == "ok" and len(drafts) == 1
    assert sorted(p.name for p in d.iterdir()) == ["draft.txt", "findings.json", "verify.csv"]
    data = json.loads((d / "findings.json").read_text())
    assert data["org"] == "City of X" and data["check"]["verdict"]["worth_contacting"]


def test_verify_csv_columns_and_rows(tmp_path):
    _, d, _ = run(tmp_path, result())
    with (d / "verify.csv").open(newline="") as fh:
        assert next(csv.reader(fh)) == output.VERIFY_COLUMNS
    rows = read_csv(d / "verify.csv")
    assert [(r["page"], r["axe_rule"], r["selector"]) for r in rows] == [
        (HOME, "link-name", "#a"), (PAY, "label", "#q")]
    assert all(r["confirmed_in_andi"] == "" and r["notes"] == "" for r in rows)


def test_below_threshold_no_draft(tmp_path):
    summary, d, drafts = run(tmp_path, result(worth=False))
    assert summary["status"] == "skipped" and drafts == []
    assert not (d / "draft.txt").exists()
    assert (d / "findings.json").exists() and (d / "verify.csv").exists()


def test_check_only_no_draft(tmp_path):
    summary, d, drafts = run(tmp_path, result(), check_only=True)
    assert summary["status"] == "ok" and drafts == []
    assert not (d / "draft.txt").exists()


def test_failed_homepage_writes_only_findings(tmp_path):
    summary, d, drafts = run(tmp_path, result(error="timeout"))
    assert summary["status"] == "failed" and drafts == []
    assert [p.name for p in d.iterdir()] == ["findings.json"]


def test_manual_verify_csv_is_never_overwritten(tmp_path):
    d = tmp_path
    rows = output.verify_rows(result())
    first = output.write_verify(d, rows)
    assert first.name == "verify.csv"
    output.write_verify(d, rows)  # still empty: safe to overwrite
    assert not list(d.glob("verify-*.csv"))

    filled = read_csv(first)
    filled[0]["confirmed_in_andi"] = "yes"
    with first.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=output.VERIFY_COLUMNS)
        w.writeheader()
        w.writerows(filled)

    today = date(2026, 12, 5)
    second = output.write_verify(d, rows, today)
    assert second.name == "verify-2026-12-05.csv"
    assert read_csv(first)[0]["confirmed_in_andi"] == "yes"


def test_hire_track_writes_draft_only(tmp_path):
    summary = process(Target(org="Acme 508", track="Hire-1099", segment="508 contractor"),
                      out_root=tmp_path, check_fn=None, write_fn=lambda t, r: "draft",
                      log=lambda *_: None)
    assert summary["status"] == "ok"
    assert [p.name for p in (tmp_path / "acme-508").iterdir()] == ["draft.txt"]


def test_slug():
    assert output.slug("City of Boca Raton, FL") == "city-of-boca-raton-fl"
    assert output.slug("!!!") == "target"
