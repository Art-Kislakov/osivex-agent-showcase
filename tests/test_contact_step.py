"""The contact step inside a run and --find-contacts: when to search, what is kept,
what the tracker and VERIFY list say. Fake finder, stubbed check and writer."""
import json

import run
from osivex import tracker as tr
from osivex.contact_step import ContactStep, contact_outcome, reason_with_contact
from osivex.contacts import CANDIDATE, FOUND, NOT_FOUND, ContactResult, not_found
from osivex.pipeline import Target, process
from osivex.runlog import RunLog
from tests.test_statuses import HOME, draft, result

ADA = ContactResult(status=FOUND, email="ada@x.gov", email_source="https://x.gov/staff",
                    contact="Dr. Jane Doe", role="ada_coordinator", reason="ok",
                    steps=3, pages=2, input_tokens=900, output_tokens=90,
                    trace=[{"step": 1, "tool": "fetch_page", "arg": "https://x.gov/staff",
                            "status": "ok", "note": "1 address(es)", "tokens": 500}])


class FakeFinder:
    def __init__(self, *results):
        self.results, self.calls = list(results), []
        self.attempted = self.found = 0

    def find(self, org, url, segment=""):
        self.calls.append((org, url, segment))
        self.attempted += 1
        res = self.results.pop(0)
        self.found += res.found
        return ContactResult.from_dict(res.to_dict())

    def hit_rate(self):
        return f"Contacts: found {self.found} of {self.attempted} searched"


def mem(rows=()):
    return tr.Tracker(tr.MemoryStore(rows), log=lambda *_: None)


def go(tmp_path, finder, target=None, res=None, tracker=None, written=None):
    t = target or Target(org="City of X", url=HOME, population="50k+")
    step = ContactStep(finder, tracker, log=lambda *_: None)

    def write(t, r):
        if written is not None:
            written.append(t.contact)
        return draft()
    s = process(t, out_root=tmp_path, check_fn=lambda u, n: res or result(),
                write_fn=write, log=lambda *_: None,
                runlog=RunLog(tmp_path, run_id="r1"), contacts=step)
    return s, tmp_path / "city-of-x", t


def lines(tmp_path):
    return [json.loads(x) for x in (tmp_path / "run-log.jsonl").read_text().splitlines()]


def test_found_contact_fills_target_email_json_and_verify(tmp_path):
    f, seen = FakeFinder(ADA), []
    s, d, t = go(tmp_path, f, written=seen)
    assert f.calls == [("City of X", HOME, "City")]
    assert (t.email, t.email_source, t.contact) == ("ada@x.gov", "https://x.gov/staff",
                                                    "Dr. Jane Doe")
    email = json.loads((d / "email.json").read_text())
    assert (email["email"], email["email_source"]) == ("ada@x.gov", "https://x.gov/staff")
    text = (d / "draft.txt").read_text()
    assert "Recipient found by the contact finder: ada@x.gov" in text
    assert "No recipient email" not in text
    assert s["status"] == "ok" and s["contact"]["status"] == FOUND
    saved = json.loads((d / "contact.json").read_text())
    assert saved["email"] == "ada@x.gov" and saved["trace"][0]["tool"] == "fetch_page"
    steps = [(r["step"], r["status"]) for r in lines(tmp_path)]
    assert ("contact_tool", "ok") in steps and ("contact", FOUND) in steps
    assert steps.index(("contact", FOUND)) < steps.index(("write", "ok"))


def test_not_found_keeps_status_and_says_why(tmp_path):
    f = FakeFinder(not_found("step limit (12 tool calls) reached"))
    s, d, t = go(tmp_path, f)
    assert s["status"] == "ok"
    assert s["reason"] == ("draft ready for ANDI verification; no contact found: "
                           "step limit (12 tool calls) reached")
    text = (d / "draft.txt").read_text()
    assert "No recipient email" in text and "look for the address by hand" in text
    assert t.email is None


def test_email_from_targets_is_kept_and_not_searched(tmp_path):
    f = FakeFinder()
    t = Target(org="City of X", url=HOME, email="clerk@x.gov",
               email_source="https://x.gov/clerk")
    s, _, t = go(tmp_path, f, target=t)
    assert f.calls == [] and t.email == "clerk@x.gov" and "contact" not in s


def test_email_typed_in_tracker_is_kept_and_not_searched(tmp_path):
    f = FakeFinder()
    trk = mem([{"org": "City of X", "url": HOME, "email": "mine@x.gov", "status": "Drafted"}])
    go(tmp_path, f, tracker=trk)
    assert f.calls == []


def test_hand_contact_name_kept_writer_gets_first_name(tmp_path):
    seen = []
    go(tmp_path, FakeFinder(ADA), written=seen,
       target=Target(org="City of X", url=HOME, contact="Maria"))
    assert seen == ["Maria"]


def test_writer_gets_first_name_of_found_contact(tmp_path, monkeypatch):
    calls = {}
    import osivex.writer as w
    monkeypatch.setattr(w, "write", lambda *a, **k: calls.setdefault("name", a[4]) or draft())
    from osivex.pipeline import _default_write
    t = Target(org="City of X", url=HOME, contact="Dr. Jane Doe")
    _default_write(t, result())
    assert calls["name"] == "Jane"


def test_skip_and_blocked_targets_are_not_searched(tmp_path):
    f = FakeFinder()
    go(tmp_path, f, res=result(worth=False))
    go(tmp_path, f, res=result(blocked="Cloudflare challenge"))
    assert f.calls == []


def test_saved_contact_reused_not_found_not_retried(tmp_path):
    f = FakeFinder(ADA)
    go(tmp_path, f)
    s, _, t = go(tmp_path, f)
    assert len(f.calls) == 1 and t.email == "ada@x.gov"
    g = FakeFinder(not_found("only a contact form"))
    go(tmp_path / "b", g)
    s, _, _ = go(tmp_path / "b", g)
    assert len(g.calls) == 1
    assert "no contact found: only a contact form (earlier run" in s["reason"]


def test_tracker_fills_only_empty_fields():
    store = tr.MemoryStore([{"org": "City of X", "url": HOME, "contact": "Maria",
                             "status": "Drafted"}])
    t = tr.Tracker(store, log=lambda *_: None)
    t.record(*contact_outcome("City of X", HOME, ADA))
    t.flush()
    row = store.rows[0]
    assert (row["contact"], row["email"], row["email_source"], row["contact_role"]) == \
        ("Maria", "ada@x.gov", "https://x.gov/staff", "ADA / 504 / accessibility coordinator")
    assert store.events[-1]["event"] == "contact_found"
    assert "ada@x.gov on https://x.gov/staff" in store.events[-1]["details"]


def test_reason_with_contact_replaces_old_note():
    miss = not_found("time limit (180 s) reached")
    r = reason_with_contact("draft ready; no contact found: step limit", miss)
    assert r == "draft ready; no contact found: time limit (180 s) reached"
    assert reason_with_contact(r, ADA) == "draft ready"
    assert reason_with_contact("", miss) == "no contact found: time limit (180 s) reached"


# ---- run.py ---------------------------------------------------------------------

HEADER = "org,url,track,segment,population,employees,contact,email,email_source\n"


def test_batch_records_contact_and_prints_hit_rate(tmp_path, capsys):
    p = tmp_path / "targets.csv"
    p.write_text(HEADER + f"City of X,{HOME},Direct,City,50k+,,,,\n")
    trk = mem()
    f = FakeFinder(ADA)

    def proc(t, max_pages, check_only, runlog, contacts):
        return process(t, check_fn=lambda u, n: result(), write_fn=lambda t, r: draft(),
                       log=lambda *_: None, runlog=runlog, contacts=contacts)
    run.run_batch(p, 3, False, process_fn=proc, runlog=RunLog(tmp_path / "out"),
                  tracker=trk, contacts=ContactStep(f, trk, log=lambda *_: None))
    row = trk.store.rows[0]
    assert (row["email"], row["status"]) == ("ada@x.gov", "Needs video")
    assert [e["event"] for e in trk.store.events] == ["drafted", "contact_found"]
    assert "Contacts: found 1 of 1 searched" in capsys.readouterr().out


def test_find_contacts_mode(tmp_path, capsys):
    rows = [{"org": "A", "url": "https://a.gov", "track": "Direct", "segment": "City"},
            {"org": "B", "url": "https://b.gov", "track": "Direct", "segment": "City",
             "email": "b@b.gov", "email_source": "https://b.gov/c"},
            {"org": "C", "url": "https://c.gov", "track": "Direct", "segment": "City"},
            {"org": "D", "url": "https://d.gov", "track": "Direct", "segment": "Clinic"}]
    trk = mem([{"org": "C", "url": "https://c.gov", "status": "needs_manual"},
               {"org": "D", "url": "https://d.gov", "status": "Drafted",
                "reason": "draft ready for ANDI verification"}])
    f = FakeFinder(ADA, not_found("only a contact form"))
    out = run.find_contacts([(r["org"], r) for r in rows],
                            ContactStep(f, trk, log=lambda *_: None), trk,
                            RunLog(tmp_path / "out", mode="find-contacts"))
    assert [c[0] for c in f.calls] == ["A", "D"]
    assert [r["result"] for r in out] == ["found", "skipped", "skipped", "not found"]
    by = {r["org"]: r for r in trk.store.rows}
    assert by["A"]["email"] == "ada@x.gov" and "B" not in by  # skipped: no row written
    assert by["D"]["status"] == "Drafted"
    assert by["D"]["reason"] == ("draft ready for ANDI verification; "
                                 "no contact found: only a contact form")
    printed = capsys.readouterr().out
    assert "FOUND  ada@x.gov" in printed and "source: https://x.gov/staff" in printed
    assert "Contacts: found 1 of 2 searched" in printed


def test_find_contacts_retries_an_earlier_miss(tmp_path):
    f = FakeFinder(not_found("only a contact form"), ADA)
    trk = mem()
    t = [("A", {"org": "A", "url": "https://a.gov", "track": "Direct", "segment": "City"})]
    rl = RunLog(tmp_path / "out", mode="find-contacts")
    run.find_contacts(t, ContactStep(f, trk, log=lambda *_: None), trk, rl)
    run.find_contacts(t, ContactStep(f, trk, log=lambda *_: None), trk, rl)
    assert len(f.calls) == 2 and trk.store.rows[0]["email"] == "ada@x.gov"


def test_human_owned_row_keeps_reason_gets_event(tmp_path):
    trk = mem([{"org": "A", "url": "https://a.gov", "status": "Sent", "reason": "mine"}])
    f = FakeFinder(not_found("blocked"))
    run.find_contacts([("A", {"org": "A", "url": "https://a.gov", "track": "Direct",
                              "segment": "City"})],
                      ContactStep(f, trk, log=lambda *_: None), trk,
                      RunLog(tmp_path / "out", mode="find-contacts"))
    assert trk.store.rows[0]["reason"] == "mine"
    assert trk.store.events[-1]["event"] == NOT_FOUND


def test_sync_rebuilds_contact_from_contact_json(tmp_path):
    from osivex.tracker_sync import sync
    go(tmp_path, FakeFinder(ADA))
    trk = mem()
    sync(trk, root=tmp_path, log=lambda *_: None)
    row = trk.store.rows[0]
    assert row["email"] == "ada@x.gov" and row["contact_role"].startswith("ADA")
    assert "contact_found" in [e["event"] for e in trk.store.events]


# ---- --refind ----------------------------------------------------------------------

INFO = ContactResult(status=FOUND, email="info@a.gov", email_source="https://a.gov/dir",
                     role="general_info", reason="ok")
IT = ContactResult(status=FOUND, email="it@a.gov", email_source="https://a.gov/it",
                   role="it_webmaster", reason="ok")
ROW_A = {"org": "A", "url": "https://a.gov", "track": "Direct", "segment": "City"}


def find(tmp_path, f, rows, refind):
    """One --find-contacts run with a fresh tracker over `rows` (the sheet as it is
    now); returns (summary rows, sheet rows after the run)."""
    trk = mem(rows)
    out = run.find_contacts([("A", dict(ROW_A))], ContactStep(f, trk, log=lambda *_: None),
                            trk, RunLog(tmp_path / "out", mode="find-contacts"), refind=refind)
    return out, trk.store.rows


def test_refind_replaces_the_agents_own_value(tmp_path):
    _, rows = find(tmp_path, FakeFinder(INFO), [], refind=False)
    assert rows[0]["email"] == "info@a.gov"
    f = FakeFinder()
    find(tmp_path, f, rows, refind=False)            # found before: no search
    assert f.calls == []
    _, rows = find(tmp_path, FakeFinder(IT), rows, refind=True)
    assert (rows[0]["email"], rows[0]["email_source"], rows[0]["contact_role"]) == \
        ("it@a.gov", "https://a.gov/it", "IT director / webmaster")


def test_refind_never_touches_an_email_art_changed(tmp_path):
    _, rows = find(tmp_path, FakeFinder(INFO), [], refind=False)
    rows[0]["email"] = "clerk@a.gov"                 # Art corrected it in the sheet
    f = FakeFinder(IT)
    out, rows = find(tmp_path, f, rows, refind=True)
    assert f.calls == [] and out[0]["detail"] == "email set by hand in the tracker"
    assert rows[0]["email"] == "clerk@a.gov"


def test_refind_miss_keeps_the_earlier_contact(tmp_path):
    _, rows = find(tmp_path, FakeFinder(INFO), [], refind=False)
    out, rows = find(tmp_path, FakeFinder(not_found("time limit (180 s) reached")), rows,
                     refind=True)
    assert out[0]["email"] == "info@a.gov" and "earlier result kept" in out[0]["detail"]
    assert rows[0]["email"] == "info@a.gov"
    saved = json.loads((tmp_path / "out" / "a" / "contact.json").read_text())
    assert saved["email"] == "info@a.gov"


def test_merge_replaces_only_an_unchanged_agent_value():
    existing = {"org": "A", "url": "https://a.gov", "email": "Clerk@a.gov",
                "contact_role": "General info address", "status": "Drafted"}
    ch = tr.merge_org(existing, {"org": "A", "url": "https://a.gov", "email": "it@a.gov",
                                 "contact_role": "IT director / webmaster",
                                 "_agent_old": {"email": "info@a.gov",
                                                "contact_role": "General info address"}})
    assert "email" not in ch and ch["contact_role"] == "IT director / webmaster"


CAND = ContactResult(status=CANDIDATE, email="clerk@cxfl.example",
                     email_source="https://x.gov/clerk", role="clerk_practice_manager",
                     reason="candidate, needs review", flags=["third_party_domain"])


def test_candidate_fills_nothing_and_lands_in_verify_and_reason(tmp_path):
    f = FakeFinder(CAND)
    s, d, t = go(tmp_path, f)
    assert t.email is None and t.email_source is None
    email = json.loads((d / "email.json").read_text())
    assert not email.get("email")
    text = (d / "draft.txt").read_text()
    assert "Candidate recipient on ANOTHER domain (third_party_domain): clerk@cxfl.example" in text
    assert "NOT put in To" in text and "No recipient email" in text
    assert "contact candidate, needs review: clerk@cxfl.example" in s["reason"]
    assert s["contact"]["status"] == CANDIDATE
    saved = json.loads((d / "contact.json").read_text())
    assert saved["status"] == CANDIDATE and saved["flags"] == ["third_party_domain"]


def test_candidate_tracker_row_has_no_email_and_a_candidate_event():
    row, event = contact_outcome("City of X", HOME, CAND)
    assert "email" not in row and "email_source" not in row
    assert event["event"] == "contact_candidate" and "needs review" in event["details"]
    assert event["event"] in tr.EVENTS


def test_reason_with_contact_replaces_a_candidate_note():
    r1 = reason_with_contact("draft ready", CAND)
    assert r1.startswith("draft ready; contact candidate, needs review: clerk@cxfl.example")
    assert reason_with_contact(r1, not_found("nothing")) == \
        "draft ready; no contact found: nothing"
    assert reason_with_contact(r1, None) == "draft ready"
