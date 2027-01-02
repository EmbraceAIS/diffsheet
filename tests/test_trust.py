"""Regression tests for the trustworthiness fixes (approval race, validation,
parser strictness, commit ordering, audit coverage, hash/HMAC length).
"""
import math
import unittest

from diffsheet import (Mandate, MandateViolation, NotationError, ProposedMove,
                       Revoked, Runtime, compact_hash, parse, validate,
                       verify_signatures)
from diffsheet import notation as nz


def make_runtime(approval=lambda req: True, **mandate_kw):
    mandate = Mandate(budget=50000, gate_verbs=frozenset({"pay-deposit"}),
                      forbidden_verbs=frozenset({"send-email"}), **mandate_kw)
    return Runtime("equipment booked by Friday", mandate, approval=approval)


class TestApprovalRace(unittest.TestCase):
    def test_revoke_during_approval_does_not_commit(self):
        holder = {}

        def approve_then_revoke(req):
            holder["rt"].revoke()
            return True

        rt = make_runtime(approval=approve_then_revoke)
        holder["rt"] = rt
        with self.assertRaises(Revoked):
            rt.execute(ProposedMove("pay-deposit", cls=2, amount=21000))
        self.assertEqual(rt.spent, 0)
        self.assertTrue(rt.revoked)
        self.assertEqual([m.verb for m in rt.moves], ["resign", "pay-deposit"])
        self.assertEqual(rt.moves[-1].blocked, "revoked")

    def test_deadline_during_approval_does_not_commit(self):
        class Clock:
            def __init__(self):
                self.t = 0.0

            def __call__(self):
                return self.t

        clock = Clock()

        def approve_late(req):
            clock.t = 100.0
            return True

        rt = Runtime("job", Mandate(budget=50000, deadline_s=10,
                                    gate_verbs=frozenset({"pay-deposit"})),
                     approval=approve_late, clock=clock)
        with self.assertRaises(MandateViolation):
            rt.execute(ProposedMove("pay-deposit", cls=2, amount=21000))
        self.assertEqual(rt.spent, 0)
        self.assertEqual(rt.moves[-1].blocked, "deadline")


class TestInputValidation(unittest.TestCase):
    def test_non_numeric_budget_rejected(self):
        with self.assertRaises(ValueError):
            Mandate(budget="50000")
        with self.assertRaises(ValueError):
            Mandate(budget=float("nan"))
        with self.assertRaises(ValueError):
            Mandate(budget=-1)

    def test_nan_amount_rejected_without_partial_state(self):
        rt = make_runtime()
        with self.assertRaises(ValueError):
            rt.execute(ProposedMove("buy", cls=0, amount=float("nan")))
        self.assertEqual(rt.moves, [])
        self.assertEqual(rt.spent, 0)
        self.assertTrue(math.isfinite(rt.spent))

    def test_unroundtrippable_text_rejected_without_partial_state(self):
        rt = make_runtime()
        bad = [
            ProposedMove("Buy Stuff", cls=0, amount=1),
            ProposedMove("buy", cls=0, amount=1, diffs=["bad field"]),
            ProposedMove("buy", cls=0, amount=1, diffs=["Amount=5"]),
            ProposedMove("buy", cls=0, amount=1, actor="AG"),
            ProposedMove("buy", cls=0, amount=1, evidence=("ev", "The Bank")),
            ProposedMove("buy", cls=0, amount=1, evidence=("xx", "bank")),
        ]
        for pm in bad:
            with self.subTest(pm=pm):
                with self.assertRaises(ValueError):
                    rt.execute(pm)
                self.assertEqual(rt.moves, [])
                self.assertEqual(rt.spent, 0)

    def test_header_quotes_round_trip(self):
        rt = Runtime('say "hello"', Mandate(budget=1))
        mv = rt.execute(ProposedMove("buy", cls=0, amount=0))
        rt.done(mv)
        score = parse(rt.score_text())
        self.assertIn('say "hello"', score.header("Outcome"))
        validate(score)

    def test_emitted_score_round_trips(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("req-quotes", cls=0, amount=500,
                                     diffs=["vendors+3"],
                                     evidence=("cl", "self")))
        rt.done(mv)
        text = rt.score_text()
        once = parse(text)
        twice = parse(nz.serialise(once))
        self.assertEqual(once.moves[0].canonical(), twice.moves[0].canonical())
        self.assertEqual(once.moves[0].outcome, "ok")
        validate(once)


class TestParserStrictness(unittest.TestCase):
    BASE = ('[Diffsheet "0.1"]\n[Outcome "o@v1 x"]\n[Mandate "m@v1 b"]\n'
            '[Actors "hu=p ag=a root=hu"]\n\n')

    def test_trailing_text_after_result_rejected(self):
        for extra in ("1. ag[1]act c0 1-0 leftover",
                      "1. ag[1]act c0 1-0 2. ag[2]act c0",
                      "1. ag[1]act c0 1-0 {comment}",
                      "1. ag[1]act c0 * junk"):
            with self.subTest(extra=extra):
                with self.assertRaises(NotationError) as ctx:
                    parse(self.BASE + extra)
                self.assertIn("after result", str(ctx.exception))


class TestCommitOrdering(unittest.TestCase):
    def test_execute_records_proposed_until_host_reports(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("buy", cls=0, amount=100))
        self.assertEqual(mv.outcome, "proposed")
        self.assertNotIn("1=ok", rt.score_text())
        self.assertIn("asked to buy", rt.rendered()[0].sentence)
        rt.done(mv)
        self.assertEqual(mv.outcome, "ok")
        self.assertIn("1=ok", rt.score_text())
        self.assertIn("Agent buyed", rt.rendered()[0].sentence)
        validate(parse(rt.score_text()))

    def test_fail_releases_budget_and_records_outcome(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("buy", cls=0, amount=1000))
        self.assertEqual(rt.spent, 1000)
        rt.fail(mv, "timeout")
        self.assertEqual(rt.spent, 0)
        self.assertEqual(rt.cum_burn, 0)
        self.assertEqual(mv.outcome, "fail")
        self.assertIn("1=fail:timeout", rt.score_text())
        report = validate(parse(rt.score_text()))
        self.assertEqual(report["cum_burn_pct"], 0)
        # A later move can spend the released budget.
        mv2 = rt.execute(ProposedMove("buy", cls=0, amount=1000))
        rt.done(mv2)

    def test_second_move_blocked_until_outcome(self):
        rt = make_runtime()
        rt.execute(ProposedMove("buy", cls=0, amount=100))
        with self.assertRaises(MandateViolation):
            rt.execute(ProposedMove("buy", cls=0, amount=100))


class TestAuditStrength(unittest.TestCase):
    def test_default_hash_and_sig_lengths(self):
        rt = Runtime("job", Mandate(budget=1000),
                     signing_keys={"ag": "k"})
        mv = rt.execute(ProposedMove("buy", cls=0, amount=10))
        rt.done(mv)
        rt.finish("1-0")
        self.assertEqual(len(mv.hash), 32)
        self.assertEqual(len(mv.sig), 32)
        self.assertEqual(len(mv.outcome_hash), 32)
        self.assertEqual(len(rt.result_hash), 32)
        self.assertEqual(compact_hash(mv.hash), mv.hash[:6])
        score = parse(rt.score_text())
        validate(score)
        verify_signatures(score, {"ag": "k"})

    def test_comment_tamper_breaks_chain(self):
        text = ('[Diffsheet "0.1"]\n[Outcome "o@v1 x"]\n[Mandate "m@v1 b"]\n'
                '[Actors "hu=p ag=a root=hu"]\n\n'
                "1. ag[1]act c0 {original note} *\n")
        score = nz.rehash(parse(text))
        validate(score)
        score.moves[0].comments = ["tampered note"]
        with self.assertRaises(NotationError):
            validate(score)

    def test_variation_tamper_breaks_chain(self):
        text = ('[Diffsheet "0.1"]\n[Outcome "o@v1 x"]\n[Mandate "m@v1 b"]\n'
                '[Actors "hu=p ag=a root=hu"]\n\n'
                "1. ag[1]act c0 (p12% 1. ag[2]alt c0)x12% *\n")
        score = nz.rehash(parse(text))
        validate(score)
        score.moves[0].variations[0].moves[0].extra = ["c1"]
        score.moves[0].variations[0].moves[0].cls = 1
        with self.assertRaises(NotationError):
            validate(score)

    def test_result_tamper_breaks_chain(self):
        rt = make_runtime()
        mv = rt.execute(ProposedMove("buy", cls=0, amount=10))
        rt.done(mv)
        rt.finish("1-0")
        score = parse(rt.score_text())
        validate(score)
        score.result = "0-1"
        with self.assertRaises(NotationError):
            validate(score)

    def test_legacy_short_hash_still_parses(self):
        text = ('[Diffsheet "0.1"]\n[Outcome "o@v1 x"]\n[Mandate "m@v1 b"]\n'
                '[Actors "hu=p ag=a root=hu"]\n\n'
                "1. ag[1]act c0 ^abcdef *\n")
        score = parse(text)
        self.assertEqual(score.moves[0].hash, "abcdef")


if __name__ == "__main__":
    unittest.main()
