"""Token-compare formulas stay reproducible and documented."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "examples"))
sys.path.insert(0, ROOT)

import token_compare as tc  # noqa: E402


class TestVisionFormulas(unittest.TestCase):
    def test_gpt4o_1920x1080(self):
        got = tc.gpt4o_high_tokens(1920, 1080)
        # shortest 1080 -> 768; width floor(1920*768/1080)=1365; tiles 3x2=6
        self.assertEqual(got["resized"], (1365, 768))
        self.assertEqual(got["tiles"], 6)
        self.assertEqual(got["tokens"], 85 + 170 * 6)

    def test_claude_1920x1080_matches_published_example(self):
        got = tc.claude_standard_tokens(1920, 1080)
        # Anthropic docs: 1920x1080 standard tier -> 1456x819, 1560 tokens.
        self.assertEqual(got["tokens"], 1560)

    def test_compact_score_shorter_than_verbose_json(self):
        records = tc.build_records()
        self.assertLess(len(records["score"]), len(records["verbose_json"]))
        self.assertIn("pay", records["score"])
        self.assertIn("1=ok", records["score"] or records["score"])


if __name__ == "__main__":
    unittest.main()
