"""Log honesty: blocked attempts, rejected payments, amounts, verification."""
import unittest

from diffsheet import (GateRejected, Mandate, MandateViolation, ProposedMove,
                       Runtime, parse, render_move, validate)


def runtime(approval=lambda req: True, currency="INR"):
    mandate = Mandate(
        budget=50000, currency=currency,
        forbidden_verbs=frozenset({"send-email"}),
        gate_verbs=frozenset({"pay"}),
        verbs={"pay": 2, "send-email": 2, "list-suppliers": 0},
    )
    return Runtime("purchase", mandate, approval=approval)


class TestHonesty(unittest.TestCase):
    def test_forbidden_attempt_is_recorded_and_rendered(self):
        rt = runtime()
        with self.assertRaises(MandateViolation):
            rt.execute(ProposedMove("send-email", cls=2))
        sentence = render_move(rt.moves[0], currency="INR").sentence
        self.assertIn("tried to send email", sentence)
        self.assertIn("Blocked: not allowed by the rules", sentence)
        self.assertNotIn("Verified", sentence)
        report = validate(parse(rt.score_text()))
        self.assertEqual(report["moves"], 1)
        self.assertIn("blocked:forbidden", rt.score_text())

    def test_over_budget_records_remaining(self):
        rt = runtime()
        mv = rt.execute(ProposedMove("pay", cls=2, amount=46000,
                                     diffs=["supplier=northwind"]))
        rt.done(mv)
        with self.assertRaises(MandateViolation):
            rt.execute(ProposedMove("pay", cls=2, amount=5000,
                                    diffs=["supplier=northwind"]))
        sentence = render_move(rt.moves[-1], currency="INR").sentence
        self.assertIn("₹5,000", sentence)
        self.assertIn("remaining budget of ₹4,000", sentence)
        self.assertEqual(rt.spent, 46000)

    def test_rejected_payment_does_not_claim_it_happened(self):
        rt = runtime(approval=lambda req: False)
        with self.assertRaises(GateRejected):
            rt.execute(ProposedMove("pay", cls=2, amount=46000,
                                    diffs=["supplier=northwind"],
                                    evidence=("ev", "bank")))
        sentence = render_move(rt.moves[-1], currency="INR").sentence
        self.assertIn("asked to pay ₹46,000", sentence)
        self.assertIn("supplier: “northwind”", sentence)
        self.assertIn("Rejected by You", sentence)
        self.assertIn("Nothing was paid", sentence)
        self.assertNotIn("Agent paid", sentence)
        self.assertNotIn("Verified by bank", sentence)
        self.assertEqual(rt.spent, 0)

    def test_amount_visible_before_restart(self):
        rt = runtime()
        mv = rt.execute(ProposedMove("pay", cls=2, amount=46000,
                                     diffs=["supplier=northwind"],
                                     evidence=("ev", "bank")))
        rt.done(mv)
        live = render_move(mv, currency="INR").sentence
        parsed = render_move(parse(rt.score_text()).moves[0], currency="INR").sentence
        self.assertIn("₹46,000", live)
        self.assertEqual(live, parsed)

    def test_failed_move_is_not_verified(self):
        rt = runtime()
        mv = rt.execute(ProposedMove("confirm-delivery", cls=1,
                                     evidence=("ev", "vendor")))
        rt.fail(mv, "timeout")
        sentence = render_move(mv, currency="INR").sentence
        self.assertIn("failed to confirm delivery", sentence)
        self.assertNotIn("Verified by vendor", sentence)
        self.assertNotIn("Claimed by", sentence)
        self.assertIn("Nothing was done", sentence)


if __name__ == "__main__":
    unittest.main()
