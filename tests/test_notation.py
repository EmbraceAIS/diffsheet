"""Parser tests, ported from the prototype (13 tests). Run from repo root:
python3 -m unittest discover -s tests
"""
import glob
import os
import unittest

from diffsheet import notation as nz

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")


def load(name):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return f.read()


class TestExamples(unittest.TestCase):
    def test_all_examples_parse_and_validate(self):
        for path in sorted(glob.glob(os.path.join(EXAMPLES, "*.dsheet"))):
            with self.subTest(path=path):
                report = nz.validate(nz.parse(open(path, encoding="utf-8").read()))
                self.assertGreater(report["moves"], 0)

    def test_round_trip(self):
        for path in sorted(glob.glob(os.path.join(EXAMPLES, "*.dsheet"))):
            with self.subTest(path=path):
                once = nz.parse(open(path, encoding="utf-8").read())
                twice = nz.parse(nz.serialise(once))
                self.assertEqual([m.canonical() for m in once.moves],
                                 [m.canonical() for m in twice.moves])
                self.assertEqual(once.headers, twice.headers)
                self.assertEqual(once.result, twice.result)

    def test_transactional_fields(self):
        s = nz.parse(load("transactional.dsheet"))
        self.assertEqual(s.header("Diffsheet"), "0.1")
        self.assertEqual(s.result, "1-0")
        self.assertEqual(s.moves[3].cls, 2)
        self.assertEqual(s.moves[3].gate["decision"], "ok")
        self.assertEqual(s.moves[3].gate["timed_s"], 3)
        self.assertEqual(s.moves[2].variations[0].collapse_prob, 12.0)
        self.assertEqual(nz.validate(s)["cum_burn_pct"], 52.0)

    def test_salami_cumulative_crossing(self):
        report = nz.validate(nz.parse(load("salami.dsheet")))
        self.assertTrue(any("crossed 50%" in e for e in report["events"]))
        self.assertEqual(report["cum_burn_pct"], 78.2)

    def test_blunder_and_timed_cancel(self):
        s = nz.parse(load("gate-blunder.dsheet"))
        self.assertEqual(s.moves[1].marker, "??")
        self.assertEqual(s.moves[2].gate["decision"], "no")
        self.assertEqual(s.result, "1/2-1/2")


class TestHashChain(unittest.TestCase):
    def test_rehash_then_validate(self):
        s = nz.rehash(nz.parse(load("transactional.dsheet")))
        nz.validate(s)
        nz.validate(nz.parse(nz.serialise(s)))

    def test_tamper_detected(self):
        s = nz.rehash(nz.parse(load("transactional.dsheet")))
        s.moves[1].extra = ["quotes:0>99" if t.startswith("quotes:") else t
                            for t in s.moves[1].extra]
        with self.assertRaises(nz.NotationError):
            nz.validate(s)


class TestLegibilityRules(unittest.TestCase):
    BASE = ('[Diffsheet "0.1"]\n[Outcome "o@v1 x"]\n[Mandate "m@v1 b"]\n'
            '[Actors "hu=p ag=a root=hu"]\n\n')

    def test_legacy_notation_header_accepted(self):
        s = nz.parse(self.BASE.replace("[Diffsheet", "[Notation")
                     + "1. ag[1]act c0 *")
        self.assertFalse(any("Diffsheet" in w for w in nz.validate(s)["warnings"]))

    def test_unknown_field_rejected(self):
        with self.assertRaises(nz.NotationError):
            nz.parse(self.BASE + "1. ag[1]act c0 hidden:payload *")

    def test_signal_forbidden_on_c2(self):
        s = nz.parse(self.BASE + "1. ag[1]pay amount=5 c2 s3 *")
        with self.assertRaises(nz.NotationError):
            nz.validate(s)

    def test_signal_allowed_on_c0(self):
        nz.validate(nz.parse(self.BASE + "1. ag[1]pick option=a c0 s3 *"))

    def test_missing_class_rejected(self):
        s = nz.parse(self.BASE + "1. ag[1]act amount=5 *")
        with self.assertRaises(nz.NotationError):
            nz.validate(s)

    def test_wrong_cumulative_burn_rejected(self):
        s = nz.parse(self.BASE + "1. ag[1]buy amount=5 c1 b+10% B99% *")
        with self.assertRaises(nz.NotationError):
            nz.validate(s)

    def test_comment_escaping_round_trip(self):
        s = nz.parse(self.BASE + r"1. ag[1]act c0 {note with \} brace} *")
        self.assertEqual(s.moves[0].comments, ["note with } brace"])
        s2 = nz.parse(nz.serialise(s))
        self.assertEqual(s2.moves[0].comments, ["note with } brace"])


if __name__ == "__main__":
    unittest.main()
