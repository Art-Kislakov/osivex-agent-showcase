"""SheetsStore against a fake spreadsheet object. No network, no Google sign-in."""
import re

import pytest
import requests

from osivex import sheets as sx
from osivex import tracker as tr
from osivex.retry import FatalAPIError, call_with_retry

NOW = "2026-12-08T10:00:00+00:00"
SHEET_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"


def parse(rng):
    m = re.fullmatch(r"'([^']+)'!(?:([A-Z]+)(\d+)|(\d+):\d+|A1(?::ZZ)?)", rng)
    tab, col, row = m.group(1), m.group(2), m.group(3) or m.group(4)
    c = 0
    for ch in col or "A":
        c = c * 26 + ord(ch) - 64
    return tab, c - 1, int(row or 1) - 1


class FakeSheet:
    """Just enough of gspread.Spreadsheet: a dict of tab -> grid (list of rows)."""

    def __init__(self, tabs=None):
        self.tabs = {k: [list(r) for r in v] for k, v in (tabs or {}).items()}
        self.ids = {k: 100 + i for i, k in enumerate(self.tabs)}
        # Grid width per tab, like the real API: writing past it is a 400.
        self.width = {k: max([26] + [len(r) for r in v]) for k, v in self.tabs.items()}
        self.calls = []
        self.requests = []  # every batch_update request, in order

    def fetch_sheet_metadata(self):
        self.calls.append("meta")
        return {"sheets": [{"properties": {"title": t, "sheetId": self.ids[t],
                                           "gridProperties": {"columnCount": self.width[t]}}}
                           for t in self.tabs]}

    def batch_update(self, body):
        self.calls.append("batch_update")
        replies = []
        for r in body["requests"]:
            self.requests.append(r)
            if "addSheet" in r:
                title = r["addSheet"]["properties"]["title"]
                self.tabs[title] = []
                self.ids[title] = 100 + len(self.ids)
                self.width[title] = 26
                replies.append({"addSheet": {"properties": {"title": title,
                                                            "sheetId": self.ids[title]}}})
            else:
                if "appendDimension" in r:
                    d = r["appendDimension"]
                    assert d["dimension"] == "COLUMNS"
                    tab = next(t for t, i in self.ids.items() if i == d["sheetId"])
                    self.width[tab] += d["length"]
                replies.append({})
        return {"replies": replies}

    def values_batch_get(self, ranges):
        self.calls.append("get")
        out = []
        for rng in ranges:
            grid = self.tabs[parse(rng)[0]]
            vals = grid[:1] if rng.endswith("1:1") else grid
            out.append({"values": [list(r) for r in vals]} if vals else {})
        return {"valueRanges": out}

    def _set(self, tab, r, c, v):
        if c >= self.width.get(tab, 26):
            raise http_error(400)  # past the grid, as the real API answers
        grid = self.tabs[tab]
        while len(grid) <= r:
            grid.append([])
        while len(grid[r]) <= c:
            grid[r].append("")
        grid[r][c] = v

    def values_batch_update(self, body):
        self.calls.append("update")
        assert body["valueInputOption"] == "RAW"
        for d in body["data"]:
            tab, c, r = parse(d["range"])
            for j, v in enumerate(d["values"][0]):
                self._set(tab, r, c + j, v)

    def values_append(self, rng, params, body):
        self.calls.append("append")
        assert params["valueInputOption"] == "RAW"
        self.tabs[parse(rng)[0]].extend(list(r) for r in body["values"])


def store(fake, **kw):
    s = sx.SheetsStore(SHEET_ID, credentials=lambda: None, sleep=lambda _: None,
                       log=lambda *_: None, now=lambda: NOW, **kw)
    s._sh = fake
    return s


def table(fake, tab=tr.ORGS_TAB):
    header, *rows = fake.tabs[tab]
    return [dict(zip(header, r)) for r in rows]


def test_load_creates_tabs_and_headers():
    fake = FakeSheet({"Sheet1": []})
    store(fake).load()
    assert fake.tabs[tr.ORGS_TAB][0] == tr.ORG_COLUMNS
    assert fake.tabs[tr.EVENTS_TAB][0] == tr.EVENT_COLUMNS


def test_flush_is_one_read_and_few_writes():
    fake = FakeSheet()
    s = store(fake)
    s.load()
    fake.calls.clear()
    s.upsert_org({"org": "City of X", "url": "https://x.gov", "track": "Direct",
                  "status": "Drafted", "pages_checked": "3"})
    s.add_event({"timestamp": NOW, "org": "City of X", "url": "https://x.gov",
                 "event": "drafted", "details": "ok"})
    s.flush()
    assert fake.calls == ["get", "append", "append"]
    row = table(fake)[0]
    assert (row["status"], row["pages_checked"], row["updated_at"]) == ("Drafted", 3, NOW)
    assert table(fake, tr.EVENTS_TAB)[0]["event"] == "drafted"


def test_columns_found_by_name_and_custom_columns_kept():
    header = ["notes", "url", "org", "status", "my column"]
    fake = FakeSheet({tr.ORGS_TAB: [header, ["call Tue", "https://x.gov", "City of X",
                                             "Sent", "keep me"]],
                      tr.EVENTS_TAB: [tr.EVENT_COLUMNS]})
    s = store(fake)
    s.load()
    s.upsert_org({"org": "City of X", "url": "https://x.gov", "status": "Drafted",
                  "contact": "Maria", "last_checked": NOW})
    s.flush()
    row = table(fake)[0]
    assert (row["notes"], row["status"], row["my column"]) == ("call Tue", "Sent", "keep me")
    assert (row["contact"], row["last_checked"]) == ("Maria", NOW)
    assert fake.tabs[tr.ORGS_TAB][0][:5] == header  # missing columns appended at the end


def test_existing_events_are_not_repeated():
    ev = [NOW, "City of X", "https://x.gov", "drafted", "ok"]
    fake = FakeSheet({tr.ORGS_TAB: [tr.ORG_COLUMNS], tr.EVENTS_TAB: [tr.EVENT_COLUMNS, ev]})
    s = store(fake)
    s.load()
    s.add_event(dict(zip(tr.EVENT_COLUMNS, ev)))
    assert s.flush().events == 0 and len(fake.tabs[tr.EVENTS_TAB]) == 2


def test_formula_like_text_is_written_raw():
    fake = FakeSheet()
    s = store(fake)
    s.load()
    s.upsert_org({"org": "=HYPERLINK(\"x\")", "url": "https://x.gov"})
    s.flush()
    assert table(fake)[0]["org"] == "=HYPERLINK(\"x\")"  # RAW asserted by the fake


def http_error(status):
    resp = requests.Response()
    resp.status_code = status
    resp._content = (b'{"error": {"code": %d, "message": "Requested entity '
                     b'%s was not found."}}' % (status, SHEET_ID.encode()))
    return sx.APIError(resp)


def test_errors_never_show_the_sheet_id():
    class Broken(FakeSheet):
        def fetch_sheet_metadata(self):
            raise http_error(404)
    with pytest.raises(sx.TrackerError) as ei:
        store(Broken()).load()
    assert SHEET_ID not in str(ei.value) and "OSIVEX_SHEET_ID" in str(ei.value)


@pytest.mark.parametrize("err,retry", [
    (http_error(429), True), (http_error(503), True), (requests.ConnectionError("x"), True),
    (http_error(400), False), (http_error(401), False), (http_error(403), False),
])
def test_sheets_retry_classification(err, retry):
    assert sx.sheets_retryable(err) is retry


def test_sheets_retry_then_fatal():
    errs, sleeps = [http_error(503), http_error(403)], []

    def fn():
        raise errs.pop(0)
    with pytest.raises(FatalAPIError, match="Sheets API error 403: no access"):
        call_with_retry(fn, policy=sx.SHEETS, sleep=sleeps.append, log=lambda *_: None)
    assert sleeps == [2.0]


def test_load_freezes_headers_and_adds_the_status_dropdown():
    header = ["notes", "org", "url", "status"]  # status is column D here
    fake = FakeSheet({"Sheet1": [], tr.ORGS_TAB: [header], tr.EVENTS_TAB: [tr.EVENT_COLUMNS]})
    store(fake).load()
    frozen = {r["updateSheetProperties"]["properties"]["sheetId"]
              for r in fake.requests if "updateSheetProperties" in r}
    assert frozen == {fake.ids[tr.ORGS_TAB], fake.ids[tr.EVENTS_TAB]}
    [dv] = [r["setDataValidation"] for r in fake.requests if "setDataValidation" in r]
    assert dv["range"] == {"sheetId": fake.ids[tr.ORGS_TAB], "startRowIndex": 1,
                           "startColumnIndex": 3, "endColumnIndex": 4}
    values = [v["userEnteredValue"] for v in dv["rule"]["condition"]["values"]]
    assert values == tr.ALL_STATUSES and dv["rule"]["showCustomUi"]
    assert set(tr.HUMAN_STATUSES) | set(tr.AGENT_ORDER) == set(values)


def test_new_tabs_get_the_dropdown_too():
    fake = FakeSheet({"Sheet1": []})
    store(fake).load()
    dv = [r for r in fake.requests if "setDataValidation" in r][0]["setDataValidation"]
    assert dv["range"]["sheetId"] == fake.ids[tr.ORGS_TAB]


def test_sheet1_is_never_deleted():
    fake = FakeSheet({"Sheet1": [["something"]]})
    s = store(fake)
    s.load()
    s.upsert_org({"org": "City of X", "url": "https://x.gov"})
    s.flush()
    assert "Sheet1" in fake.tabs and fake.tabs["Sheet1"] == [["something"]]
    assert not [r for r in fake.requests if "deleteSheet" in r]


def test_col_letter():
    assert [sx.col_letter(i) for i in (0, 25, 26, 51, 52)] == ["A", "Z", "AA", "AZ", "BA"]


def test_stage6_columns_are_appended_to_an_existing_sheet():
    old = [c for c in tr.ORG_COLUMNS if c not in ("cms", "overlay", "source", "verified")]
    fake = FakeSheet({tr.ORGS_TAB: [old + ["Art's column"], ["City of X", "https://x.gov"]],
                      tr.EVENTS_TAB: [tr.EVENT_COLUMNS]})
    store(fake).load()
    assert fake.tabs[tr.ORGS_TAB][0] == old + ["Art's column", "cms", "overlay", "source",
                                               "verified"]
    assert fake.tabs[tr.ORGS_TAB][1][:2] == ["City of X", "https://x.gov"]


def test_a_full_width_grid_is_widened_before_new_columns_are_written():
    # The real tracker: 30 headers in a 30-column grid. Writing column 31 without
    # widening the grid first is a 400 from the Sheets API.
    old = [c for c in tr.ORG_COLUMNS if c not in ("cms", "overlay", "source", "verified")]
    fake = FakeSheet({tr.ORGS_TAB: [old, ["City of X"]], tr.EVENTS_TAB: [tr.EVENT_COLUMNS]})
    fake.width[tr.ORGS_TAB] = len(old)
    s = store(fake)
    s.load()
    widen = [r["appendDimension"] for r in fake.requests if "appendDimension" in r]
    assert widen == [{"sheetId": fake.ids[tr.ORGS_TAB], "dimension": "COLUMNS",
                      "length": 4}]
    assert fake.tabs[tr.ORGS_TAB][0] == tr.ORG_COLUMNS
    s.upsert_org({"org": "City of Y", "url": "https://y.gov", "verified": "2026-12-15"})
    s.flush()
    assert table(fake)[-1]["verified"] == "2026-12-15"


def test_read_only_store_reads_rows_and_writes_nothing():
    old = ["org", "url", "status"]
    fake = FakeSheet({tr.ORGS_TAB: [old, ["City of X", "https://x.gov", "Sent"]],
                      tr.EVENTS_TAB: [tr.EVENT_COLUMNS]})
    s = store(fake, read_only=True)
    s.load()
    assert s.all_rows()[0]["org"] == "City of X"
    s.upsert_org({"org": "City of Y", "url": "https://y.gov"})
    with pytest.raises(sx.TrackerError, match="read-only"):
        s.flush()
    assert set(fake.calls) == {"get"}  # no header columns added, no formatting
    assert fake.tabs[tr.ORGS_TAB][0] == old
