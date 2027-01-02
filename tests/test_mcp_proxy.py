"""MCP proxy, config, policy, and approval-gate tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from urllib.parse import parse_qs, urlparse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from diffsheet.mcp_config import fail_reason, load_config, tool_to_verb  # noqa: E402
from diffsheet.mcp_stdio import StdioEndpoint  # noqa: E402


def free_port() -> int:
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def write_config(**overrides) -> str:
    src = os.path.join(ROOT, "examples", "purchase.json")
    with open(src, encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["upstreams"][0]["command"] = sys.executable
    cfg["upstreams"][0]["args"] = [os.path.join(ROOT, "examples", "mock_suppliers.py")]
    cfg["approval"]["port"] = overrides.pop("port", 0)
    cfg["approval"]["mode"] = overrides.pop("mode", "web")
    cfg["session_dir"] = overrides.pop("session_dir", tempfile.mkdtemp(prefix="diffsheet-session-"))
    cfg.update(overrides)
    fd, path = tempfile.mkstemp(prefix="diffsheet-test-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh)
    return path


def approval_api(base: str, path: str) -> str:
    parsed = urlparse(base)
    token = (parse_qs(parsed.query).get("t") or [""])[0]
    return f"{parsed.scheme}://{parsed.netloc}{path}?t={token}"


def http_json(url, payload=None):
    parsed = urlparse(url)
    token = (parse_qs(parsed.query).get("t") or [""])[0]
    if payload is not None and "code" not in payload:
        # Tests learn the confirmation code from the private control file
        # beside the approval URL, never from MCP stderr.
        control_dir = getattr(http_json, "control_dir", None)
        if control_dir:
            payload = dict(payload)
            payload["code"] = open(os.path.join(control_dir, "approval.code"), encoding="utf-8").read().strip()
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {}
    if data:
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-Diffsheet-Token"] = token
    req = urllib.request.Request(
        url, data=data, headers=headers,
        method="GET" if payload is None else "POST")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


class ProxyHarness:
    def __init__(self, config_path: str):
        self.config_path = config_path
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "diffsheet.mcp_proxy", "--config", config_path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=ROOT)
        self.url = self._wait_ready()
        self.rpc = StdioEndpoint(self.proc.stdout, self.proc.stdin)
        self.rpc.call("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        })
        self.rpc.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _wait_ready(self) -> str:
        deadline = time.time() + 8
        buf = ""
        while time.time() < deadline:
            line = self.proc.stderr.readline()
            if not line:
                if self.proc.poll() is not None:
                    raise RuntimeError("proxy died: " + buf)
                continue
            text = line.decode("utf-8", "replace")
            buf += text
            if "Approval screen ready, see " in text:
                control = text.split("Approval screen ready, see ", 1)[1].strip()
                url = open(control, encoding="utf-8").read().strip()
                self.control = control
                http_json.control_dir = os.path.dirname(control)
                threading.Thread(target=self._drain, daemon=True).start()
                return url
        raise TimeoutError(buf)

    def _drain(self):
        for _ in self.proc.stderr:
            pass

    def call(self, name, arguments=None):
        return self.rpc.call("tools/call",
                             {"name": name, "arguments": arguments or {}})

    def close(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()
        for stream in (self.proc.stdout, self.proc.stderr):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass
        try:
            os.unlink(self.config_path)
        except OSError:
            pass


class TestConfig(unittest.TestCase):
    def test_tool_to_verb(self):
        self.assertEqual(tool_to_verb("list_suppliers"), "list-suppliers")
        self.assertEqual(tool_to_verb("request.quote"), "request-quote")

    def test_fail_reason_ident(self):
        self.assertEqual(fail_reason("timeout"), "timeout")
        self.assertEqual(fail_reason("Bank declined!"), "bank-declined")

    def test_load_purchase_config(self):
        cfg = load_config(os.path.join(ROOT, "examples", "purchase.json"))
        self.assertEqual(cfg.mandate.budget, 50000)
        self.assertIn("pay", cfg.mandate.gate_verbs)
        self.assertEqual(cfg.tools["pay"].amount_arg, "amount")
        self.assertEqual(cfg.mandate.verbs["pay"].cls, 2)


class TestProxyPolicy(unittest.TestCase):
    def setUp(self):
        self.harness = ProxyHarness(write_config())

    def tearDown(self):
        self.harness.close()

    def test_lists_upstream_tools(self):
        listed = self.harness.rpc.call("tools/list", {})
        names = {t["name"] for t in listed["tools"]}
        self.assertIn("list_suppliers", names)
        self.assertIn("pay", names)

    def test_routine_call_passes_without_gate(self):
        result = self.harness.call("list_suppliers")
        self.assertFalse(result.get("isError"))
        state = http_json(approval_api(self.harness.url, "/api/state"))
        self.assertIsNone(state["pending"])
        self.assertEqual(len(state["log"]), 1)
        self.assertIn("listed suppliers", state["log"][0]["sentence"].lower())

    def test_forbidden_and_over_budget_never_reach_upstream_as_success(self):
        forbidden = self.harness.call("send_email",
                                      {"to": "a", "body": "b"})
        self.assertTrue(forbidden.get("isError"))
        self.assertIn("forbidden", forbidden["content"][0]["text"].lower())
        over = self.harness.call("pay", {"supplier": "fabrikam", "amount": 52000})
        self.assertTrue(over.get("isError"))
        self.assertIn("budget", over["content"][0]["text"].lower())
        state = http_json(approval_api(self.harness.url, "/api/state"))
        sentences = " ".join(item["sentence"] for item in state["log"])
        self.assertIn("Blocked: not allowed by the rules", sentences)
        self.assertIn("Blocked: over the remaining budget", sentences)
        self.assertEqual(state["spent"], 0)

    def test_payment_blocks_until_http_decision(self):
        self.harness.call("hold_slot",
                          {"supplier": "northwind", "slot": "friday"})
        outcome = {}

        def pay():
            outcome["result"] = self.harness.call(
                "pay", {"supplier": "northwind", "amount": 46000})

        worker = threading.Thread(target=pay)
        worker.start()
        pending = None
        deadline = time.time() + 5
        while time.time() < deadline:
            state = http_json(approval_api(self.harness.url, "/api/state"))
            if state.get("pending"):
                pending = state["pending"]
                break
            time.sleep(0.05)
        self.assertIsNotNone(pending, "gate never appeared")
        self.assertTrue(worker.is_alive(), "pay returned before a human decided")
        self.assertIn("pay", pending["sentence"].lower() + pending["verb"])
        decided = http_json(approval_api(self.harness.url, "/api/decide"),
                            {"decision": "ok"})
        self.assertTrue(decided.get("ok"))
        worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        self.assertFalse(outcome["result"].get("isError"))
        state = http_json(approval_api(self.harness.url, "/api/state"))
        self.assertEqual(state["spent"], 46000)
        self.assertIsNone(state["pending"])

    def test_reject_does_not_pay(self):
        self.harness.call("hold_slot",
                          {"supplier": "northwind", "slot": "friday"})
        outcome = {}

        def pay():
            outcome["result"] = self.harness.call(
                "pay", {"supplier": "northwind", "amount": 46000})

        worker = threading.Thread(target=pay)
        worker.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            state = http_json(approval_api(self.harness.url, "/api/state"))
            if state.get("pending"):
                break
            time.sleep(0.05)
        http_json(approval_api(self.harness.url, "/api/decide"),
                  {"decision": "no"})
        worker.join(timeout=5)
        self.assertTrue(outcome["result"].get("isError"))
        self.assertIn("not approved", outcome["result"]["content"][0]["text"].lower())
        self.assertNotIn("revoke", outcome["result"]["content"][0]["text"].lower())
        state = http_json(approval_api(self.harness.url, "/api/state"))
        self.assertEqual(state["spent"], 0)

    def test_failed_upstream_recorded_as_fail(self):
        self.harness.call("hold_slot",
                          {"supplier": "northwind", "slot": "friday"})

        def approve_when_pending():
            deadline = time.time() + 5
            while time.time() < deadline:
                state = http_json(approval_api(self.harness.url, "/api/state"))
                if state.get("pending"):
                    http_json(approval_api(self.harness.url, "/api/decide"),
                              {"decision": "ok"})
                    return
                time.sleep(0.05)

        threading.Thread(target=approve_when_pending, daemon=True).start()
        paid = self.harness.call("pay", {"supplier": "northwind", "amount": 46000})
        self.assertFalse(paid.get("isError"))
        failed = self.harness.call("confirm_delivery", {"supplier": "northwind"})
        self.assertTrue(failed.get("isError"))
        state = http_json(approval_api(self.harness.url, "/api/state"))
        sentences = " ".join(item["sentence"] for item in state["log"])
        self.assertIn("failed to confirm delivery", sentences.lower())
        # Failed confirm does not keep a reserved payment; spend stays 46000.
        self.assertEqual(state["spent"], 46000)


class TestApprovalPage(unittest.TestCase):
    def test_page_and_state_are_served(self):
        harness = ProxyHarness(write_config())
        try:
            with urllib.request.urlopen(harness.url, timeout=5) as resp:
                html = resp.read().decode("utf-8")
            self.assertIn("Approve", html)
            self.assertIn("Reject", html)
            self.assertIn("Waiting for your decision", html)
            state = http_json(approval_api(harness.url, "/api/state"))
            self.assertIn("budget_label", state)
            self.assertIn("₹50,000", state["budget_label"])
        finally:
            harness.close()


if __name__ == "__main__":
    unittest.main()
