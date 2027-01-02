"""Python oracle for the TypeScript Diffsheet Sandbox conformance fixtures."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PKG = os.path.join(ROOT, "packages", "diffsheet-sandbox")
FIXTURES = os.path.join(PKG, "fixtures", "scenarios.json")
ORACLE = os.path.join(PKG, "scripts", "python_oracle.py")


class TestSandboxOracle(unittest.TestCase):
    def test_python_oracle_runs_shared_fixtures(self):
        proc = subprocess.run(
            [sys.executable, ORACLE, FIXTURES],
            check=True, capture_output=True, text=True)
        payload = json.loads(proc.stdout)
        names = [row["name"] for row in payload["results"]]
        self.assertIn("purchase-approval-record", names)
        purchase = next(r for r in payload["results"]
                        if r["name"] == "purchase-approval-record")
        self.assertIn("pay+", purchase["score"])
        self.assertIn("blocked:forbidden", purchase["score"])
        self.assertIn("blocked:over-budget", purchase["score"])
        self.assertIn("9=fail:timeout", purchase["score"])
        self.assertEqual(purchase["spent"], 46000)
        signed = next(r for r in payload["results"]
                      if r["name"] == "signed-library-demo")
        self.assertIn("sig:", signed["score"])
        self.assertIn("claim:c0", signed["score"])


if __name__ == "__main__":
    unittest.main()
