"""Batch mode tests: targets.csv parsing and error handling. No browser, no API."""
import pytest

import run
from osivex.pipeline import read_targets, target_from_row
from osivex.retry import FatalAPIError
from osivex.runlog import RunLog

HEADER = "org,url,track,segment,population,employees,contact\n"


def write(tmp_path, body):
    p = tmp_path / "targets.csv"
    p.write_text(HEADER + body)
    return p


def test_row_to_target_blanks_become_none():
    t = target_from_row({"org": "City of X", "url": "https://x.gov", "track": "Direct",
                         "segment": "City", "population": "50k+", "employees": "",
                         "contact": " "})
    assert (t.population, t.employees, t.contact) == ("50k+", None, None)


@pytest.mark.parametrize("row,msg", [
    ({"org": "X", "url": "", "track": "Direct", "segment": "City"}, "url is required"),
    ({"org": "X", "url": "https://x", "track": "Direct", "segment": "Town"}, "segment"),
    ({"org": "X", "url": "", "track": "Hire-C2C", "segment": "508 contractor"}, "disabled"),
])
def test_bad_rows_rejected(row, msg):
    with pytest.raises(ValueError, match=msg):
        target_from_row(row)


def test_missing_columns_rejected(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("org,url\nX,https://x\n")
    with pytest.raises(ValueError, match="track, segment"):
        read_targets(p)


def test_batch_skips_errors_and_keeps_going(tmp_path, capsys):
    p = write(tmp_path,
              "City of A,https://a.gov,Direct,City,50k+,,\n"
              "Broken,,Direct,City,,,\n"
              "City of C,https://c.gov,Direct,City,,,\n"
              "Crash Clinic,https://crash.com,Direct,Clinic,,15+,\n")
    seen = []

    def fake_process(t, max_pages, check_only, runlog=None):
        seen.append((t.org, max_pages, check_only))
        if t.org == "Crash Clinic":
            raise RuntimeError("browser crashed")
        return {"org": t.org, "status": "checked", "verdict": "WORTH CONTACTING"}

    out = run.run_batch(p, max_pages=2, check_only=True, process_fn=fake_process)
    assert seen == [("City of A", 2, True), ("City of C", 2, True), ("Crash Clinic", 2, True)]
    assert [s["status"] for s in out] == ["checked", "failed", "checked", "failed"]
    text = capsys.readouterr().out
    assert "==== Summary ====" in text and "checked: 2, failed: 2" in text
    assert "browser crashed" in text and "url is required" in text


# ---- --resume and fatal API errors ----------------------------------------------

def fake_ok(statuses):
    """process() stand-in: logs a final status per org from `statuses`."""
    seen = []

    def proc(t, max_pages, check_only, runlog):
        seen.append(t.org)
        st = statuses[t.org]
        if isinstance(st, Exception):
            raise st
        runlog.step(t.org, t.url, "target", st, "")
        return {"org": t.org, "url": t.url, "status": st, "reason": "", "pages": "1 checked",
                "draft": st == "ok"}
    return proc, seen


THREE = ("City of A,https://a.gov,Direct,City,,,\n"
         "City of B,https://b.gov,Direct,City,,,\n"
         "City of C,https://c.gov,Direct,City,,,\n")


def test_resume_skips_ok_and_skipped(tmp_path, capsys):
    p = write(tmp_path, THREE)
    rl = RunLog(tmp_path)
    proc, seen = fake_ok({"City of A": "ok", "City of B": "skipped", "City of C": "needs_draft"})
    run.run_batch(p, 3, False, process_fn=proc, runlog=rl)
    proc2, seen2 = fake_ok({"City of C": "ok"})
    out = run.run_batch(p, 3, False, process_fn=proc2, resume=True, runlog=rl)
    assert seen2 == ["City of C"] and [s["org"] for s in out] == ["City of C"]
    assert "already ok, skipped (--resume)" in capsys.readouterr().out


def test_resume_does_not_treat_check_only_ok_as_done(tmp_path):
    p = write(tmp_path, "City of A,https://a.gov,Direct,City,,,\n")
    proc, _ = fake_ok({"City of A": "ok"})
    run.run_batch(p, 3, True, process_fn=proc, runlog=RunLog(tmp_path, mode="check-only"))
    proc2, seen2 = fake_ok({"City of A": "ok"})
    run.run_batch(p, 3, False, process_fn=proc2, resume=True, runlog=RunLog(tmp_path))
    assert seen2 == ["City of A"]  # the draft still has to be written


def test_without_resume_everything_runs_again(tmp_path):
    p = write(tmp_path, THREE)
    rl = RunLog(tmp_path)
    proc, _ = fake_ok({"City of A": "ok", "City of B": "ok", "City of C": "ok"})
    run.run_batch(p, 3, False, process_fn=proc, runlog=rl)
    proc2, seen2 = fake_ok({"City of A": "ok", "City of B": "ok", "City of C": "ok"})
    run.run_batch(p, 3, False, process_fn=proc2, runlog=rl)
    assert seen2 == ["City of A", "City of B", "City of C"]


def test_api_401_stops_the_batch_with_a_clear_message(tmp_path, capsys):
    p = write(tmp_path, THREE)
    proc, seen = fake_ok({"City of A": "ok",
                          "City of B": FatalAPIError(401, "Claude API error 401: the API "
                                                          "key is missing or invalid"),
                          "City of C": "ok"})
    out = run.run_batch(p, 3, False, process_fn=proc, runlog=RunLog(tmp_path))
    assert seen == ["City of A", "City of B"]  # City of C never started
    assert [s["status"] for s in out] == ["ok", "needs_draft"]
    text = capsys.readouterr().out
    assert "STOPPED: Claude API error 401" in text and "--resume" in text
