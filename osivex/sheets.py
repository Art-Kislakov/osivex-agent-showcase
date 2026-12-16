"""Google Sheets backend for the tracker (TrackerStore). The only module that
imports gspread.

Tabs `Organizations` and `Events` are created (with a frozen header row) if
missing; missing columns are added at the end of the header. Columns are found by
header name, so Art may reorder them or add his own.

API calls per run: load = open + header check + formatting (3-5), flush = one read of both tabs,
one batch update of changed cells, one append for new rows, one append for events.
Values are written RAW so text from websites is never run as a formula.

The `Jobs` tab (Stage 7) is separate: it is created only when the first job is written
(`append_jobs`), never by `load`, so a dry run and the other steps work on a sheet
without it. It is append-only: the agent never changes a Jobs row.
Errors go through osivex/retry.py (SHEETS policy). Error messages never contain
the sheet id.
"""
from __future__ import annotations

import re
from typing import Callable

import gspread
import requests
from gspread.exceptions import APIError

from osivex.retry import RetryPolicy, call_with_retry
from osivex.tracker import (ALL_STATUSES, EVENT_COLUMNS, EVENTS_TAB, JOB_COLUMNS,
                            JOB_STATUSES, JOBS_TAB, ORG_COLUMNS, ORGS_TAB, BufferedStore,
                            event_key, now_iso)

NUMBER_COLUMNS = {"pages_checked", "blocked_pages", "follow_up_count", "fit_score"}
TABS = {ORGS_TAB: ORG_COLUMNS, EVENTS_TAB: EVENT_COLUMNS}

SHEETS_HINTS = {
    400: "the request was rejected (a tab or range may have been renamed)",
    401: "Google sign-in expired or was revoked (delete secrets/token.json and run again)",
    403: "no access: open the sheet with the account you signed in with, share it with "
         "that account as Editor, or enable the Google Sheets API in the Cloud project",
    404: "spreadsheet not found (check OSIVEX_SHEET_ID)",
}


def _status(e: BaseException) -> int | None:
    resp = getattr(e, "response", None)
    return getattr(resp, "status_code", None)


def sheets_retryable(e: BaseException) -> bool:
    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
        return True
    s = _status(e)
    return s is not None and (s == 429 or s >= 500)


SHEETS = RetryPolicy("Sheets API", (APIError, requests.ConnectionError, requests.Timeout),
                     _status, sheets_retryable, SHEETS_HINTS)


def col_letter(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def a1(tab: str, col: int, row: int) -> str:
    return f"'{tab}'!{col_letter(col)}{row}"


def records(values: list[list[str]], header: list[str]) -> list[dict]:
    """Rows under the header as dicts keyed by header name (blank rows kept as {})."""
    out = []
    for raw in values:
        rec = {h: (raw[i] if i < len(raw) else "") for i, h in enumerate(header) if h}
        out.append(rec if any(str(v).strip() for v in rec.values()) else {})
    return out


def cell(col: str, value: str):
    if col in NUMBER_COLUMNS and re.fullmatch(r"\d+", str(value)):
        return int(value)
    return value


def format_requests(sheet_ids: dict[str, int], status_col: int) -> list[dict]:
    """Freeze row 1 on both tabs; status dropdown on Organizations (rows 2+).

    The dropdown is not strict: a value outside the list gets a warning mark in the
    sheet but is accepted, so neither Art nor the agent is ever blocked.
    """
    reqs: list[dict] = [{"updateSheetProperties": {
        "properties": {"sheetId": sheet_ids[t], "gridProperties": {"frozenRowCount": 1}},
        "fields": "gridProperties.frozenRowCount"}} for t in TABS]
    reqs.append({"setDataValidation": {
        "range": {"sheetId": sheet_ids[ORGS_TAB], "startRowIndex": 1,
                  "startColumnIndex": status_col, "endColumnIndex": status_col + 1},
        "rule": {"condition": {"type": "ONE_OF_LIST",
                               "values": [{"userEnteredValue": v} for v in ALL_STATUSES]},
                 "strict": False, "showCustomUi": True}}})
    return reqs


class TrackerError(RuntimeError):
    """A tracker failure, with the sheet id removed from the message."""


class SheetsStore(BufferedStore):
    def __init__(self, sheet_id: str, credentials: Callable[[], object],
                 sleep: Callable[[float], None] | None = None,
                 log: Callable[[str], None] = print, now: Callable[[], str] = now_iso,
                 read_only: bool = False):
        super().__init__(now=now)
        # read_only (`--find-orgs --dry-run`): read the rows, never write anything, not
        # even missing header columns or the formatting.
        self.read_only = read_only
        self._id = sheet_id
        self._credentials = credentials
        self._sleep = sleep
        self._log = log
        self._sh = None
        self._headers: dict[str, list[str]] = {}

    # -- plumbing --------------------------------------------------------------
    def _call(self, fn):
        kw = {"policy": SHEETS, "log": self._log}
        if self._sleep is not None:
            kw["sleep"] = self._sleep
        try:
            return call_with_retry(fn, **kw)
        except Exception as e:  # noqa: BLE001 - re-raised without the sheet id
            raise TrackerError(str(e).replace(self._id, "<sheet>")) from None

    @property
    def sh(self):
        if self._sh is None:
            gc = gspread.authorize(self._credentials())
            self._sh = self._call(lambda: gc.open_by_key(self._id))
        return self._sh

    # -- TrackerStore ----------------------------------------------------------
    def load(self) -> None:
        """Sign in, open the sheet, create missing tabs and header columns, freeze the
        header rows and put the status dropdown in place. Never deletes a tab (the
        default Sheet1 stays until Art removes it). Read-only: only reads the headers."""
        if self.read_only:
            got = self._call(lambda: self.sh.values_batch_get([f"'{t}'!1:1" for t in TABS]))
            for tab, vr in zip(TABS, got.get("valueRanges", [])):
                self._headers[tab] = [str(h).strip() for h in (vr.get("values") or [[]])[0]]
            return
        meta = self._call(lambda: self.sh.fetch_sheet_metadata())
        ids = {s["properties"]["title"]: s["properties"].get("sheetId")
               for s in meta.get("sheets", [])}
        # The grid has a fixed width (26 columns for a new tab); a header written past
        # it is rejected with a 400, so the grid is widened first.
        width = {s["properties"]["title"]:
                 (s["properties"].get("gridProperties") or {}).get("columnCount", 26)
                 for s in meta.get("sheets", [])}
        missing = [t for t in TABS if t not in ids]
        if missing:
            reqs = [{"addSheet": {"properties": {
                "title": t, "gridProperties": {"frozenRowCount": 1}}}} for t in missing]
            res = self._call(lambda: self.sh.batch_update({"requests": reqs})) or {}
            for reply in res.get("replies", []):
                props = (reply.get("addSheet") or {}).get("properties") or {}
                ids[props.get("title")] = props.get("sheetId")
                width[props.get("title")] = (
                    props.get("gridProperties") or {}).get("columnCount", 26)
            self._log(f"Tracker: created tab(s) {', '.join(missing)}")
        got = self._call(lambda: self.sh.values_batch_get([f"'{t}'!1:1" for t in TABS]))
        data = []
        for (tab, cols), vr in zip(TABS.items(), got.get("valueRanges", [])):
            header = [str(h).strip() for h in (vr.get("values") or [[]])[0]]
            add = [c for c in cols if c not in header]
            if add:
                data.append({"range": a1(tab, len(header), 1), "values": [add]})
                header += add
            self._headers[tab] = header
        widen = [{"appendDimension": {"sheetId": ids[tab], "dimension": "COLUMNS",
                                      "length": len(h) - width.get(tab, 26)}}
                 for tab, h in self._headers.items() if len(h) > width.get(tab, 26)]
        if widen:
            self._call(lambda: self.sh.batch_update({"requests": widen}))
        if data:
            self._call(lambda: self.sh.values_batch_update(
                {"valueInputOption": "RAW", "data": data}))
        fmt = format_requests(ids, self._headers[ORGS_TAB].index("status"))
        self._call(lambda: self.sh.batch_update({"requests": fmt}))

    def _read(self):
        if not self._headers:
            self.load()
        got = self._call(lambda: self.sh.values_batch_get(
            [f"'{t}'!A1:ZZ" for t in TABS]))
        vrs = got.get("valueRanges", [])
        tables = {}
        for tab, vr in zip(TABS, vrs):
            values = vr.get("values") or [[]]
            header = [str(h).strip() for h in values[0]]
            if any(c not in header for c in TABS[tab]) and not self.read_only:
                self.load()  # a column was deleted during the run: put it back
                header = self._headers[tab]
            self._headers[tab] = header
            tables[tab] = records(values[1:], header)
        self._last_event_rows = [e for e in tables[EVENTS_TAB] if e]
        return tables[ORGS_TAB], {event_key(e) for e in tables[EVENTS_TAB] if e}

    def _write(self, updates, new_rows, events):
        if self.read_only:
            raise TrackerError("the tracker was opened read-only (dry run); nothing written")
        oh, eh = self._headers[ORGS_TAB], self._headers[EVENTS_TAB]
        data = [{"range": a1(ORGS_TAB, oh.index(col), i + 2), "values": [[cell(col, v)]]}
                for i, ch in sorted(updates.items()) for col, v in ch.items()]
        if data:
            self._call(lambda: self.sh.values_batch_update(
                {"valueInputOption": "RAW", "data": data}))
        params = {"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}
        if new_rows:
            body = {"values": [[cell(h, r.get(h, "")) if h in ORG_COLUMNS else ""
                                for h in oh] for r in new_rows]}
            self._call(lambda: self.sh.values_append(f"'{ORGS_TAB}'!A1", params, body))
        if events:
            body = {"values": [[e.get(h, "") if h in EVENT_COLUMNS else "" for h in eh]
                               for e in events]}
            self._call(lambda: self.sh.values_append(f"'{EVENTS_TAB}'!A1", params, body))

    # -- Jobs tab (Stage 7) ----------------------------------------------------------
    def _tab_ids(self) -> tuple[dict[str, int], dict[str, int]]:
        meta = self._call(lambda: self.sh.fetch_sheet_metadata())
        props = [s["properties"] for s in meta.get("sheets", [])]
        return ({p["title"]: p.get("sheetId") for p in props},
                {p["title"]: (p.get("gridProperties") or {}).get("columnCount", 26)
                 for p in props})

    def read_jobs(self) -> list[dict]:
        """Every row of the Jobs tab ([] when the tab does not exist yet)."""
        ids, _ = self._tab_ids()
        if JOBS_TAB not in ids:
            return []
        got = self._call(lambda: self.sh.values_batch_get([f"'{JOBS_TAB}'!A1:ZZ"]))
        values = (got.get("valueRanges") or [{}])[0].get("values") or [[]]
        header = [str(h).strip() for h in values[0]]
        self._headers[JOBS_TAB] = header
        return [r for r in records(values[1:], header) if r]

    def append_jobs(self, rows: list[dict]) -> None:
        """Append new job rows; create the tab, its header, frozen row and status dropdown
        first when needed. Never changes a row that is already there."""
        if self.read_only:
            raise TrackerError("the tracker was opened read-only (dry run); nothing written")
        if not rows:
            return
        ids, width = self._tab_ids()
        if JOBS_TAB not in ids:
            res = self._call(lambda: self.sh.batch_update({"requests": [{"addSheet": {
                "properties": {"title": JOBS_TAB, "gridProperties": {"frozenRowCount": 1}}}}]}))
            props = (((res or {}).get("replies") or [{}])[0].get("addSheet") or {}).get(
                "properties") or {}
            ids[JOBS_TAB] = props.get("sheetId")
            width[JOBS_TAB] = (props.get("gridProperties") or {}).get("columnCount", 26)
            self._log(f"Tracker: created tab {JOBS_TAB}")
        got = self._call(lambda: self.sh.values_batch_get([f"'{JOBS_TAB}'!1:1"]))
        header = [str(h).strip() for h in
                  ((got.get("valueRanges") or [{}])[0].get("values") or [[]])[0]]
        add = [c for c in JOB_COLUMNS if c not in header]
        if add:
            if len(header) + len(add) > width.get(JOBS_TAB, 26):
                need = len(header) + len(add) - width.get(JOBS_TAB, 26)
                self._call(lambda: self.sh.batch_update({"requests": [{"appendDimension": {
                    "sheetId": ids[JOBS_TAB], "dimension": "COLUMNS", "length": need}}]}))
            self._call(lambda: self.sh.values_batch_update({"valueInputOption": "RAW", "data": [
                {"range": a1(JOBS_TAB, len(header), 1), "values": [add]}]}))
            header += add
            status_col = header.index("status")
            self._call(lambda: self.sh.batch_update({"requests": [
                {"updateSheetProperties": {
                    "properties": {"sheetId": ids[JOBS_TAB],
                                   "gridProperties": {"frozenRowCount": 1}},
                    "fields": "gridProperties.frozenRowCount"}},
                {"setDataValidation": {
                    "range": {"sheetId": ids[JOBS_TAB], "startRowIndex": 1,
                              "startColumnIndex": status_col, "endColumnIndex": status_col + 1},
                    "rule": {"condition": {"type": "ONE_OF_LIST", "values": [
                        {"userEnteredValue": v} for v in JOB_STATUSES]},
                        "strict": False, "showCustomUi": True}}}]}))
        self._headers[JOBS_TAB] = header
        body = {"values": [[cell(h, r.get(h, "")) if h in JOB_COLUMNS else "" for h in header]
                           for r in rows]}
        params = {"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}
        self._call(lambda: self.sh.values_append(f"'{JOBS_TAB}'!A1", params, body))
