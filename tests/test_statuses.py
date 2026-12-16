"""Target statuses, run log and manual queue. Stubbed check and writer: no browser, no API."""
import csv
import json

import pytest

from osivex.pipeline import Target, normalize_size, process, target_from_row
from osivex.retry import FatalAPIError
from osivex.runlog import RunLog
from osivex.writer import Draft

HOME, PAY = "https://x.gov/", "https://x.gov/pay"


def finding(rule, page):
    return {"rule_id": rule, "impact": "serious", "help": f"{rule} help", "wcag": ["4.1.2"],
            "count": 3, "page": page, "decorative_skipped": 0,
            "examples": [{"selector": "#a", "html": "<a>", "page": page}]}


def page(url, status="ok", reason=""):
    return {"url": url, "final_url": url, "title": "T", "violations": 0 if status != "ok" else 2,
            "error": None, "status": status, "reason": reason}


def result(worth=True, blocked=None, error=None, key_pages=()):
    pages = [page(HOME, "blocked" if blocked else "ok", blocked or "")] + list(key_pages)
    return {"url": HOME, "final_url": HOME, "title": "X", "total_violations": 2,
            "error": error, "blocked": blocked, "pages": pages,
            "findings": [] if (blocked or error) else [finding("link-name", HOME)],
            "verdict": None if (blocked or error) else
            {"worth_contacting": worth, "reason": "test reason"}}


def draft(problems=()):
    return Draft("City of X: a note", "body", ["item"], "sig", list(problems))


def run(tmp_path, res=None, write=None, target=None, **kw):
    t = target or Target(org="City of X", url=HOME, population="50k+")
    rl = RunLog(tmp_path, run_id="r1")
    s = process(t, out_root=tmp_path, check_fn=lambda u, n: res,
                write_fn=write or (lambda t, r: draft()), log=lambda *_: None,
                runlog=rl, **kw)
    return s, tmp_path / "city-of-x"


def log_lines(tmp_path):
    return [json.loads(x) for x in (tmp_path / "run-log.jsonl").read_text().splitlines()]


def queue(tmp_path):
    p = tmp_path / "manual-queue.csv"
    return list(csv.DictReader(p.open())) if p.exists() else []


# ---- statuses ----------------------------------------------------------------

def test_ok_logs_every_step(tmp_path):
    s, d = run(tmp_path, result())
    assert s["status"] == "ok" and s["draft"] and (d / "draft.txt").exists()
    recs = log_lines(tmp_path)
    assert [r["step"] for r in recs] == ["validate", "check", "threshold", "write", "review",
                                         "target"]
    assert all(set(r) >= {"org", "step", "status", "reason", "duration_s", "timestamp"}
               for r in recs)
    assert recs[-1]["status"] == "ok" and recs[-1]["mode"] == "full"


def test_below_threshold_is_skipped(tmp_path):
    s, _ = run(tmp_path, result(worth=False))
    assert s["status"] == "skipped" and s["reason"] == "test reason"
    assert queue(tmp_path) == []


def test_blocked_homepage_needs_manual_and_is_queued(tmp_path):
    called = []
    s, d = run(tmp_path, result(blocked="Access Denied page (title: 'Access Denied')"),
               write=lambda t, r: called.append(1))
    assert s["status"] == "needs_manual" and "Access Denied" in s["reason"]
    assert called == [] and not (d / "draft.txt").exists()
    q = queue(tmp_path)
    assert [(r["org"], r["url"]) for r in q] == [("City of X", HOME)]
    assert "homepage blocked" in q[0]["reason"] and q[0]["date"]


def test_blocked_key_page_makes_a_skip_unreliable(tmp_path):
    res = result(worth=False, key_pages=[page(PAY, "blocked", "Cloudflare challenge")])
    s, _ = run(tmp_path, res)
    assert s["status"] == "needs_manual" and PAY in s["reason"]
    assert "Cloudflare" in queue(tmp_path)[0]["reason"]
    assert s["pages"] == "1 checked, 1 blocked"


def test_blocked_key_page_on_a_worth_target_goes_to_checklist(tmp_path):
    res = result(worth=True, key_pages=[page(PAY, "blocked", "Cloudflare challenge")])
    s, d = run(tmp_path, res)
    assert s["status"] == "ok"
    assert f"blocked by bot protection and NOT checked: {PAY}" in (d / "draft.txt").read_text()


def test_manual_queue_has_one_row_per_target_per_day(tmp_path):
    for _ in range(2):
        run(tmp_path, result(blocked="HTTP 403"))
    assert len(queue(tmp_path)) == 1


def test_failed_homepage(tmp_path):
    s, _ = run(tmp_path, result(error="Timeout 45000ms exceeded"))
    assert s["status"] == "failed" and "Timeout" in s["reason"]


def test_crashed_check_fails_only_this_target(tmp_path):
    def boom(u, n):
        raise RuntimeError("browser crashed")
    s = process(Target(org="City of X", url=HOME), out_root=tmp_path, check_fn=boom,
                log=lambda *_: None, runlog=RunLog(tmp_path))
    assert s["status"] == "failed" and "browser crashed" in s["reason"]


def test_writer_failure_needs_draft_and_keeps_findings(tmp_path):
    def bad(t, r):
        raise ValueError("Model did not return JSON: ...")
    s, d = run(tmp_path, result(), write=bad)
    assert s["status"] == "needs_draft" and "JSON" in s["reason"]
    assert (d / "findings.json").exists() and (d / "verify.csv").exists()
    assert not (d / "draft.txt").exists()


def test_fatal_api_error_is_logged_and_raised(tmp_path):
    def unauthorized(t, r):
        raise FatalAPIError(401, "Claude API error 401: the API key is missing or invalid")
    with pytest.raises(FatalAPIError):
        run(tmp_path, result(), write=unauthorized)
    assert log_lines(tmp_path)[-1]["status"] == "needs_draft"


def test_draft_failing_rule_checks_needs_human(tmp_path):
    s, d = run(tmp_path, result(), write=lambda t, r: draft(["Banned words: lawsuit"]))
    assert s["status"] == "needs_human" and "Banned words" in s["reason"]
    assert (d / "draft.txt").exists()  # kept for Art to fix by hand


def test_check_only_worth_is_ok_without_draft(tmp_path):
    s, d = run(tmp_path, result(), check_only=True)
    assert s["status"] == "ok" and "check-only" in s["reason"] and not s["draft"]


def test_invalid_target_fails_with_reason(tmp_path):
    s, _ = run(tmp_path, target=Target(org="City of X", url=None))
    assert s["status"] == "failed" and "url is required" in s["reason"]


# ---- population / employees ---------------------------------------------------

@pytest.mark.parametrize("kind,raw,value", [
    ("population", "80380", "50k+"), ("population", "80,380", "50k+"),
    ("population", "50000", "50k+"), ("population", "11504", "under-50k"),
    ("employees", "15", "15+"), ("employees", "7", "under-15"),
    ("population", "50k+", "50k+"), ("employees", "under-15", "under-15"),
])
def test_numbers_become_categories(kind, raw, value):
    v, note, warning = normalize_size(kind, raw)
    assert v == value and warning is None
    assert (note is None) == (raw == value)


def test_invalid_population_warns_and_continues(tmp_path):
    t = target_from_row({"org": "City of X", "url": HOME, "track": "Direct",
                         "segment": "City", "population": "about 80k"})
    assert t.population is None
    assert "'about 80k' not recognized" in t.warnings[0]
    lines = []
    s = process(t, out_root=tmp_path, check_fn=lambda u, n: result(),
                write_fn=lambda t, r: draft(), log=lines.append, runlog=RunLog(tmp_path))
    assert s["status"] == "ok"
    assert any(line.startswith("  WARNING: population value 'about 80k'") for line in lines)
    assert "population value 'about 80k' not recognized" in \
        (tmp_path / "city-of-x" / "draft.txt").read_text()


def test_numeric_population_is_logged(tmp_path):
    t = Target(org="City of X", url=HOME, population="80380")
    run(tmp_path, result(), target=t)
    assert "population 80380 -> 50k+" in log_lines(tmp_path)[0]["reason"]
