#!/usr/bin/env python3
"""Run shared conformance fixtures through the Python Diffsheet runtime."""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)

from diffsheet import (GateRejected, Mandate, MandateViolation, ProposedMove,
                       Revoked, Runtime, VerbSpec)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def verb_spec(raw):
    if isinstance(raw, int):
        return VerbSpec(raw)
    return VerbSpec(raw["cls"], tuple(raw.get("effects") or ()))


def build_runtime(scenario):
    mandate_raw = scenario["mandate"]
    verbs = None
    if mandate_raw.get("verbs") is not None:
        verbs = {k: verb_spec(v) for k, v in mandate_raw["verbs"].items()}
    mandate = Mandate(
        budget=mandate_raw.get("budget", 0),
        deadline_s=mandate_raw.get("deadline_s"),
        forbidden_verbs=frozenset(mandate_raw.get("forbidden_verbs") or []),
        gate_verbs=frozenset(mandate_raw.get("gate_verbs") or []),
        verbs=verbs,
        currency=mandate_raw.get("currency"),
    )
    clock = Clock()
    approvals = list(scenario.get("approvals") or [])

    def approve(req):
        if scenario.get("revoke_during_approval"):
            rt_holder["rt"].revoke()
        if "clock_after_approval" in scenario:
            clock.t = float(scenario["clock_after_approval"])
        if not approvals:
            return True
        return bool(approvals.pop(0))

    rt_holder = {}
    rt = Runtime(
        scenario["outcome"],
        mandate,
        approval=approve,
        clock=clock,
        signing_keys=scenario.get("signing_keys"),
    )
    rt_holder["rt"] = rt
    return rt


def run_scenario(scenario) -> dict:
    rt = build_runtime(scenario)
    errors = []
    for step in scenario["steps"]:
        op = step["op"]
        try:
            if op == "execute":
                pm = ProposedMove(
                    step["verb"],
                    cls=step.get("cls", 0),
                    amount=step.get("amount", 0),
                    diffs=step.get("diffs") or [],
                    evidence=tuple(step["evidence"]) if step.get("evidence") else None,
                    action_id=step.get("action_id"),
                    prob=step.get("prob"),
                )
                mv = rt.execute(pm)
                if step.get("then") == "fail":
                    rt.fail(mv, step.get("reason"))
                elif step.get("then", "done") == "done":
                    rt.done(mv)
            elif op == "revoke":
                rt.revoke()
            elif op == "finish":
                rt.finish(step.get("result", "1-0"))
            else:
                raise ValueError(f"unknown op {op}")
        except (MandateViolation, GateRejected, Revoked, ValueError) as exc:
            errors.append({"op": op, "error": type(exc).__name__, "message": str(exc)})
            if not step.get("expect_error"):
                raise
    if scenario.get("finish") and rt.result is None:
        rt.finish(scenario["finish"])
    return {
        "name": scenario["name"],
        "score": rt.score_text() if rt.moves or rt.result else "",
        "spent": rt.spent,
        "cum_burn": rt.cum_burn,
        "errors": errors,
        "result_hash": rt.result_hash,
    }


def main() -> int:
    path = sys.argv[1]
    with open(path, encoding="utf-8") as fh:
        fixtures = json.load(fh)
    out = [run_scenario(s) for s in fixtures["scenarios"]]
    json.dump({"results": out}, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
