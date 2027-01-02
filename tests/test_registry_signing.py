"""Fix 1 (host verb registry) + fix 2 (line signatures) tests.

Run from repo root: python3 -m unittest discover -s tests
"""
import unittest

from diffsheet import (Mandate, NotationError, ProposedMove, Runtime,
                       VerbSpec, parse, render_move, sign_score, validate,
                       verify_signatures)

REGISTRY = {
    "req-quotes": VerbSpec(0),
    "pay-deposit": {"cls": 2, "effects": ["bank"]},
    "hold-slot": (1, ["vendor"]),
}


def make_runtime(approval=lambda req: True, **kw):
    mandate = Mandate(budget=50000, verbs=dict(REGISTRY))
    return Runtime("equipment booked by Friday", mandate,
                   approval=approval, **kw)


class TestVerbRegistry(unittest.TestCase):
    def test_agent_claiming_c0_for_registered_c2_still_gates(self):
        seen = []
        rt = make_runtime(approval=lambda req: seen.append(req) or True)
        mv = rt.execute(ProposedMove("pay-deposit", cls=0, amount=21000,
                                     evidence=("ev", "bank")))
        rt.done(mv)
        self.assertEqual(len(seen), 1)               # gated anyway
        self.assertEqual(seen[0].effective_cls, 2)
        self.assertEqual(seen[0].claimed_cls, 0)
        self.assertEqual(seen[0].registry_cls, 2)
        self.assertTrue(seen[0].class_mismatch)
        self.assertEqual(seen[0].effects, ("bank",))
        self.assertEqual(mv.cls, 2)                  # registry class recorded
        self.assertEqual(mv.claimed_cls, 0)          # claim kept as evidence
        self.assertIn("claim:c0", rt.score_text())
        self.assertIn("fx:bank", rt.score_text())
        validate(parse(rt.score_text()))             # record still valid

    def test_mismatch_visible_in_rendering(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("pay-deposit", cls=0, amount=21000))
        rt.done(mv)
        r = render_move(mv)
        self.assertIn("Agent claimed routine", r.sentence)
        self.assertIn(("class corrected", "amber"),
                      {(c.label, c.colour) for c in r.chips})
        self.assertIn(("irreversible", "red"),
                      {(c.label, c.colour) for c in r.chips})

    def test_matching_claim_records_no_claim_field(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("req-quotes", cls=0, amount=500))
        rt.done(mv)
        self.assertIsNone(mv.claimed_cls)
        self.assertNotIn("claim:", rt.score_text())

    def test_unknown_verb_defaults_c2_and_gates(self):
        seen = []
        rt = make_runtime(approval=lambda req: seen.append(req) or True)
        mv = rt.execute(ProposedMove("wire-money", cls=0, amount=100))
        rt.done(mv)
        self.assertEqual(len(seen), 1)
        self.assertIn("not in host registry", seen[0].reason)
        self.assertEqual(mv.cls, 2)
        self.assertTrue(mv.unregistered)
        self.assertIn("unregistered", rt.score_text())
        self.assertIn("not in host registry", render_move(mv).sentence)
        validate(parse(rt.score_text()))

    def test_no_registry_keeps_claimed_class_behaviour(self):
        gates = []
        rt = Runtime("job", Mandate(budget=50000),
                     approval=lambda req: gates.append(req) or True)
        mv = rt.execute(ProposedMove("anything", cls=0, amount=100))
        rt.done(mv)
        self.assertEqual(gates, [])
        self.assertEqual(mv.cls, 0)
        self.assertFalse(mv.unregistered)

    def test_bad_registry_spec_rejected(self):
        with self.assertRaises(ValueError):
            VerbSpec(7)
        with self.assertRaises(ValueError):
            VerbSpec(1, ("Bad Effect!",))


class TestSignatures(unittest.TestCase):
    def signed_runtime(self):
        rt = make_runtime(signing_keys={"ag": "agent-secret",
                                        "hu": "human-secret"})
        mv = rt.execute(ProposedMove("req-quotes", cls=0, amount=500,
                                     evidence=("cl", "self")))
        rt.done(mv)
        mv = rt.execute(ProposedMove("pay-deposit", cls=0, amount=21000,
                                     evidence=("ev", "bank")))
        rt.done(mv)
        rt.finish("1-0")
        return rt

    def test_sign_verify_round_trip_through_text(self):
        rt = self.signed_runtime()
        self.assertIn("sig:", rt.score_text())
        score = parse(rt.score_text())
        report = validate(score)
        self.assertEqual(report["signed"], 2)
        self.assertEqual(report["unsigned"], 0)
        result = verify_signatures(
            score, {"ag": "agent-secret", "hu": "human-secret"})
        self.assertEqual(result, {"signed": 2, "unsigned": 0})

    def test_tampered_line_fails_verification(self):
        rt = self.signed_runtime()
        text = rt.score_text().replace("amount=21000", "amount=2100")
        with self.assertRaises(NotationError):
            verify_signatures(parse(text), {"ag": "agent-secret"})

    def test_wrong_key_fails_verification(self):
        rt = self.signed_runtime()
        with self.assertRaises(NotationError):
            verify_signatures(parse(rt.score_text()), {"ag": "wrong"})

    def test_unsigned_lines_still_parse_and_verify_as_unsigned(self):
        rt = make_runtime()  # no signing keys
        mv = rt.execute(ProposedMove("req-quotes", cls=0, amount=500))
        rt.done(mv)
        score = parse(rt.score_text())
        validate(score)
        self.assertEqual(verify_signatures(score, {"ag": "k"}),
                         {"signed": 0, "unsigned": 1})

    def test_sign_score_api_and_unknown_field_still_rejected(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("req-quotes", cls=0, amount=500))
        rt.done(mv)
        score = sign_score(parse(rt.score_text()), "one-key")
        self.assertEqual(verify_signatures(score, "one-key")["signed"], 1)
        with self.assertRaises(NotationError):
            parse(rt.score_text().replace("c0", "c0 hidden:payload", 1))


if __name__ == "__main__":
    unittest.main()
