"""The Jobs tab in Google Sheets (Stage 7), against the fake spreadsheet. No network."""
import pytest

from osivex import tracker as tr
from tests.test_sheets import FakeSheet, store, table


def job(i, status="New"):
    return {"found_at": "2026-12-15T13:30:00+00:00", "source": "USAJOBS", "company": "X",
            "title": f"Job {i}", "url": f"https://x.example/{i}", "fit_score": "80",
            "fit_reason": "matches: Section 508", "status": status, "notes": ""}


def test_reading_a_sheet_without_the_jobs_tab_creates_nothing():
    fake = FakeSheet({tr.ORGS_TAB: [tr.ORG_COLUMNS], tr.EVENTS_TAB: [tr.EVENT_COLUMNS]})
    assert store(fake).read_jobs() == []
    assert tr.JOBS_TAB not in fake.tabs and "batch_update" not in fake.calls


def test_first_append_creates_the_tab_with_header_and_status_dropdown():
    fake = FakeSheet({tr.ORGS_TAB: [tr.ORG_COLUMNS], tr.EVENTS_TAB: [tr.EVENT_COLUMNS]})
    s = store(fake)
    s.append_jobs([job(1)])
    assert fake.tabs[tr.JOBS_TAB][0] == tr.JOB_COLUMNS
    rows = table(fake, tr.JOBS_TAB)
    assert rows[0]["title"] == "Job 1" and rows[0]["fit_score"] == 80
    dv = [r["setDataValidation"] for r in fake.requests if "setDataValidation" in r]
    assert [v["userEnteredValue"] for v in dv[-1]["rule"]["condition"]["values"]] == \
        tr.JOB_STATUSES
    assert dv[-1]["range"]["startColumnIndex"] == tr.JOB_COLUMNS.index("status")


def test_append_never_changes_existing_rows_and_keeps_arts_columns():
    header = tr.JOB_COLUMNS + ["my column"]
    mine = ["2026-12-01", "USAJOBS", "Y", "Old job", "", "", "", "", "https://y.example/1",
            "", "50", "", "Applied", "called them", "keep"]
    fake = FakeSheet({tr.JOBS_TAB: [header, mine]})
    s = store(fake)
    assert s.read_jobs()[0]["status"] == "Applied"
    fake.requests.clear()
    s.append_jobs([job(2)])
    assert fake.tabs[tr.JOBS_TAB][1] == mine
    assert fake.tabs[tr.JOBS_TAB][2][header.index("my column")] == ""
    assert not fake.requests  # header complete: no formatting requests again


def test_read_only_never_writes_jobs():
    fake = FakeSheet({tr.ORGS_TAB: [tr.ORG_COLUMNS], tr.EVENTS_TAB: [tr.EVENT_COLUMNS]})
    with pytest.raises(Exception, match="read-only"):
        store(fake, read_only=True).append_jobs([job(1)])
    assert tr.JOBS_TAB not in fake.tabs
