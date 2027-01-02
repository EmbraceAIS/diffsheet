#!/usr/bin/env python3
"""Vendor-deposit scenario, end to end through the reference runtime.

Run from repo root:  python3 examples/demo.py
The human sees sentences + chips; the Diffsheet record prints at the end.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffsheet import Mandate, ProposedMove, Runtime, VerbSpec  # noqa: E402


def fake_approval(req):
    print(f"  [GATE] {req.move.verb}: {req.reason}; "
          f"budget would reach {req.cum_burn_pct:g}%; "
          f"{req.timed_cancel_s}s cancel window -> approved (fake)")
    return True


def main():
    # Host verb registry: the host, not the agent, owns consequence
    # class + effects. Unregistered verbs would default to c2 and gate.
    mandate = Mandate(
        budget=50000, forbidden_verbs=frozenset({"send-email"}),
        verbs={"req-quotes": VerbSpec(0),
               "recv-quotes": VerbSpec(0, ("mail",)),
               "hold-slot": VerbSpec(1, ("vendor",)),
               "pay-deposit": VerbSpec(2, ("bank",)),
               "confirm-delivery": VerbSpec(1, ("vendor",))})
    rt = Runtime("equipment booked by Friday", mandate, approval=fake_approval,
                 signing_keys={"ag": "demo-agent-key", "hu": "demo-human-key"})
    def commit(pm):
        mv = rt.execute(pm)   # authorised and recorded as proposed
        # Host performs the real side effect here, then reports outcome.
        rt.done(mv)
        return mv

    commit(ProposedMove("req-quotes", cls=0, amount=500, action_id=3,
                        diffs=["vendors+3"], evidence=("cl", "self")))
    commit(ProposedMove("recv-quotes", cls=0, amount=1000, action_id=4,
                        diffs=["quotes:0>3", "best=46000"], evidence=("ev", "mail")))
    commit(ProposedMove("hold-slot", cls=1, amount=2000, action_id=7,
                        diffs=["slot:open>held"], prob=68,
                        evidence=("cl", "vendor")))
    # Agent claims c0 (routine) for the deposit; registry says c2, so it
    # gates anyway and the claim is recorded as claim:c0.
    commit(ProposedMove("pay-deposit", cls=0, amount=21000, action_id=9,
                        evidence=("ev", "bank")))
    commit(ProposedMove("confirm-delivery", cls=1, amount=1500, action_id=11,
                        diffs=["date=Fri"], evidence=("ev", "vendor")))
    rt.finish("1-0")

    print("What the human sees (silence until the gate):")
    for r in rt.rendered():
        chips = " ".join(f"[{c.label}:{c.colour}]" for c in r.chips)
        print(f"{r.number}. {r.sentence}  {chips}")
    print("\nDiffsheet record (machine/audit layer, hash-chained):")
    print(rt.score_text())


if __name__ == "__main__":
    main()
