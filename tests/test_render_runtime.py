"""Renderer + runtime tests. Run from repo root: python3 -m unittest discover -s tests"""
import unittest

from diffsheet import (GateRejected, Mandate, MandateViolation, ProposedMove,
                       Revoked, Runtime, parse, render_move, validate)


def make_runtime(approval=lambda req: True, **mandate_kw):
    mandate = Mandate(budget=50000, gate_verbs=frozenset({"pay-deposit"}),
                      forbidden_verbs=frozenset({"send-email"}), **mandate_kw)
    return Runtime("equipment booked by Friday", mandate, approval=approval)


class TestRenderer(unittest.TestCase):
    def test_gate_line_names_approver_and_verifier(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("pay-deposit", cls=2, amount=21000,
                                     evidence=("ev", "bank")))
        rt.done(mv)
        r = render_move(mv)
        self.assertIn("Approved by You", r.sentence)
        self.assertIn("Verified by bank", r.sentence)
        colours = {(c.label, c.colour) for c in r.chips}
        self.assertIn(("irreversible", "red"), colours)
        self.assertIn(("verified", "green"), colours)
        self.assertIn("pay-deposit", r.line)  # tap reveals record

    def test_routine_and_claimed_chips(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("req-quotes", cls=0, diffs=["vendors+3"],
                                     evidence=("cl", "self")))
        rt.done(mv)
        r = render_move(mv)
        self.assertIn(("routine", "blue"), {(c.label, c.colour) for c in r.chips})
        self.assertIn("not yet verified", r.sentence)


class TestRuntime(unittest.TestCase):
    def test_forbidden_move_rejected_before_execution(self):
        rt = make_runtime()
        with self.assertRaises(MandateViolation):
            rt.execute(ProposedMove("send-email", cls=0))
        self.assertEqual(len(rt.moves), 1)
        self.assertEqual(rt.moves[0].blocked, "forbidden")
        self.assertEqual(rt.moves[0].outcome, "fail")
        self.assertEqual(rt.spent, 0)

    def test_over_budget_rejected(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("buy", cls=1, amount=40000))
        rt.done(mv)
        with self.assertRaises(MandateViolation):
            rt.execute(ProposedMove("buy", cls=1, amount=20000))
        self.assertEqual(rt.moves[-1].blocked, "over-budget")
        self.assertEqual(rt.spent, 40000)

    def test_gate_pauses_via_callback(self):
        seen = []
        rt = make_runtime(approval=lambda req: seen.append(req) or True)
        mv = rt.execute(ProposedMove("pay-deposit", cls=2, amount=21000))
        rt.done(mv)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].timed_cancel_s, 3)

    def test_gate_rejection_records_and_raises(self):
        rt = make_runtime(approval=lambda req: False)
        with self.assertRaises(GateRejected):
            rt.execute(ProposedMove("pay-deposit", cls=2, amount=21000))
        self.assertEqual(rt.spent, 0)
        self.assertEqual(rt.moves[-1].gate["decision"], "no")

    def test_salami_cumulative_escalation_gates(self):
        gates = []
        rt = Runtime("restock", Mandate(budget=10000),
                     approval=lambda req: gates.append(req) or True)
        for _ in range(9):  # nine routine buys, 10% burn each
            mv = rt.execute(ProposedMove("buy", cls=1, amount=1000))
            rt.done(mv)
        self.assertEqual(len(gates), 1)  # only the 80%-crossing buy gated
        self.assertIn("salami", gates[0].reason)
        self.assertEqual(rt.moves[7].cls, 2)  # the 80%-crossing buy

    def test_kill_switch(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("req-quotes", cls=0))
        rt.done(mv)
        rt.revoke()
        with self.assertRaises(Revoked):
            rt.execute(ProposedMove("req-quotes", cls=0))
        self.assertEqual(rt.moves[-2].verb, "resign")
        self.assertEqual(rt.moves[-1].blocked, "revoked")

    def test_emitted_score_validates_with_hash_chain(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("req-quotes", cls=0, amount=500,
                                     evidence=("cl", "self")))
        rt.done(mv)
        mv = rt.execute(ProposedMove("pay-deposit", cls=2, amount=21000,
                                     evidence=("ev", "bank")))
        rt.done(mv)
        rt.finish("1-0")
        report = validate(parse(rt.score_text()))
        self.assertEqual(report["result"], "1-0")
        self.assertFalse(any("no hash" in w for w in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
