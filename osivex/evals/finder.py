"""Finder eval metrics on top of osivex.finder_eval (cases in evals/finder/).

- replay (offline, CI): every recorded answer through the real Finder code; the
  metric is the pass rate of those code-side rules.
- live (`python -m osivex.evals finder --live`, costs tokens): the real model on the
  saved pages; per-case results go to evals/finder/results/live-<date>.json, which
  --report reads. Synthetic pages only, so the results may live in git.

Live metrics, per case scored against `expected`:
- hit rate: cases that expect an address (found or candidate) where the run returned
  that address with the expected status;
- role hit rate: of those hits, the role matches;
- precision: of all addresses the run returned (found or candidate), the share that
  are the expected address of the expected kind; a wrong `found` is the costly error
  (it would go into To), so it is also counted on its own;
- not-found accuracy: cases that expect no address and got none;
- tokens per case (input + output).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from statistics import mean

from osivex import finder_eval as fe
from osivex.contacts import CANDIDATE, FOUND, ContactResult
from osivex.evals.metrics import ratio

RESULTS = fe.ROOT / "results"


def outcome(case: dict, res: ContactResult) -> dict:
    exp = case["expected"]
    want = fe.STATUSES[exp["status"]]
    produced = res.status in (FOUND, CANDIDATE)
    right_addr = produced and res.status == want and \
        (res.email or "") == exp.get("email", "").lower()
    return {
        "id": case["id"], "expected": exp["status"], "status": res.status,
        "email": res.email or "", "role": res.role or "", "reason": res.reason[:200],
        "flags": list(res.flags), "wrong": fe.score(res, exp),
        "produced": produced, "right_address": right_addr,
        "role_ok": right_addr and (not exp.get("role") or res.role == exp["role"]),
        "wrong_found": res.status == FOUND and not right_addr,
        "tokens": res.input_tokens + res.output_tokens, "steps": res.steps,
    }


def summarize(outcomes: list[dict]) -> dict:
    addr = [o for o in outcomes if o["expected"] in ("found", "candidate")]
    none = [o for o in outcomes if o["expected"] == "not_found"]
    hits = [o for o in addr if o["right_address"]]
    produced = [o for o in outcomes if o["produced"]]
    tokens = [o["tokens"] for o in outcomes]
    return {
        "cases": len(outcomes), "passed": sum(not o["wrong"] for o in outcomes),
        "address_cases": len(addr), "hits": len(hits),
        "hit_rate": ratio(len(hits), len(addr)),
        "role_hits": sum(o["role_ok"] for o in hits),
        "role_hit_rate": ratio(sum(o["role_ok"] for o in hits), len(hits)),
        "produced": len(produced),
        "correct_produced": sum(o["right_address"] for o in produced),
        "precision": ratio(sum(o["right_address"] for o in produced), len(produced)),
        "wrong_found": sum(o["wrong_found"] for o in outcomes),
        "not_found_cases": len(none),
        "not_found_correct": sum(not o["produced"] for o in none),
        "tokens_mean": round(mean(tokens)) if tokens else 0,
        "tokens_max": max(tokens) if tokens else 0,
    }


def replay_summary(root: Path = fe.ROOT) -> dict:
    rep = fe.replay_all(root)
    return {"replays": rep.total, "passed": rep.total - rep.failed, "lines": rep.lines}


def run_live(root: Path = fe.ROOT, out: Path = RESULTS, log=print) -> Path:
    from osivex.finder import Limits
    limits = Limits.from_env()
    outcomes = []
    for case in fe.load_cases(root):
        res = fe.run_case(case, None, root, limits)
        o = outcome(case, res)
        outcomes.append(o)
        log(f"{'ok  ' if not o['wrong'] else 'FAIL'} {case['id']}: {o['email'] or o['reason'][:70]}"
            f" [{o['steps']} steps, {o['tokens']} tokens]")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"live-{date.today().isoformat()}.json"
    path.write_text(json.dumps({"date": date.today().isoformat(), "model": limits.model,
                                "effort": limits.effort, "outcomes": outcomes,
                                "summary": summarize(outcomes)}, indent=1) + "\n",
                    encoding="utf-8")
    log(f"\nwritten {path}")
    return path


def latest_live(out: Path = RESULTS) -> dict | None:
    files = sorted(out.glob("live-*.json"))
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else None
