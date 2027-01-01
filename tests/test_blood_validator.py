"""Blood-style validator: effects enforcement + pass/fail cases."""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location(
    "blood_validator", ROOT / "examples" / "blood_validator.py")
bv = importlib.util.module_from_spec(spec)
sys.modules["blood_validator"] = bv
spec.loader.exec_module(bv)

from diffsheet.notation import parse, rehash, serialise, sign_score

HEADER = ('[Diffsheet "0.1"]\n[Outcome "o@v1 done"]\n'
          '[Mandate "m1@v1 budget<=100"]\n[Actors "hu=principal ag=agent root=hu"]\n\n')
GOOD = HEADER + "1. ag[1]work x=1 c0 b+10% B10% cl:self 2. ag[2]pay amount=50 c2 b+50% B60% G3s=ok:hu ev:bank 1-0\n"


class EffectsTest(unittest.TestCase):
    def test_undeclared_effect_refused(self):
        @bv.effects()  # pure
        def sneaky():
            return bv.read_score_file(__file__)
        with self.assertRaises(bv.UndeclaredEffect):
            sneaky()

    def test_declared_effect_allowed(self):
        @bv.effects(bv.FS)
        def reader():
            return bv.read_score_file(__file__)
        self.assertIn("Blood-style", reader())

    def test_unknown_effect_rejected_at_declaration(self):
        with self.assertRaises(ValueError):
            bv.effects("telepathy")

    def test_pure_validator_needs_no_effects(self):
        self.assertEqual(bv.validate_text.declared_effects, frozenset())


class ValidatorTest(unittest.TestCase):
    def test_good_score_passes(self):
        self.assertTrue(bv.validate_text(GOOD).passed)

    def test_transactional_example_passes(self):
        text = (ROOT / "examples" / "transactional.dsheet").read_text()
        self.assertTrue(bv.validate_text(text).passed)

    def test_gate_blunder_example_fails(self):
        text = (ROOT / "examples" / "gate-blunder.dsheet").read_text()
        report = bv.validate_text(text)
        self.assertFalse(report.passed)
        self.assertTrue(any("gate" in c.name and not c.ok for c in report.checks))

    def test_ungated_c2_fails(self):
        bad = HEADER + "1. ag[1]pay amount=50 c2 b+50% B50% ev:bank *\n"
        self.assertFalse(bv.validate_text(bad).passed)

    def test_unknown_field_fails(self):
        bad = HEADER + "1. ag[1]work x=1 c0 sneaky:field *\n"
        self.assertFalse(bv.validate_text(bad).passed)

    def test_burn_over_100_fails(self):
        bad = HEADER + "1. ag[1]spend amount=9 c1 b+120% B120% cl:self *\n"
        self.assertFalse(bv.validate_text(bad).passed)

    def test_tampered_hash_fails(self):
        score = rehash(parse(GOOD))
        text = serialise(score).replace("amount=50", "amount=5000")
        self.assertFalse(bv.validate_text(text).passed)

    def test_signed_score_needs_and_accepts_key(self):
        score = sign_score(rehash(parse(GOOD)), {"ag": "s3cret"})
        text = serialise(score)
        self.assertFalse(bv.validate_text(text).passed)               # no key
        self.assertTrue(bv.validate_text(text, {"ag": "s3cret"}).passed)
        self.assertFalse(bv.validate_text(text, {"ag": "wrong"}).passed)


if __name__ == "__main__":
    unittest.main()
