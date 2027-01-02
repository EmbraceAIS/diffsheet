"""Classic edition: HTTP upstreams, policy defaults, persistence, protocol."""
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

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from diffsheet.mcp_config import load_config, match_tool_policy  # noqa: E402
from tests.test_mcp_proxy import approval_api  # noqa: E402
from diffsheet.mcp_stdio import StdioEndpoint  # noqa: E402
from diffsheet.session import restore_runtime, save_runtime  # noqa: E402
from diffsheet.runtime import Mandate, ProposedMove, Runtime, VerbSpec  # noqa: E402
try:
    from tests.test_mcp_proxy import ProxyHarness, approval_api, http_json, write_config  # noqa: E402
except ImportError:
    from test_mcp_proxy import ProxyHarness, approval_api, http_json, write_config  # noqa: E402


def start_http_upstream(token: str | None = None) -> tuple[subprocess.Popen, int]:
    env = os.environ.copy()
    env["MOCK_HTTP_PORT"] = "0"
    if token:
        env["MOCK_HTTP_TOKEN"] = token
    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "examples", "mock_http_upstream.py")],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    deadline = time.time() + 5
    port = None
    while time.time() < deadline:
        line = proc.stderr.readline().decode("utf-8", "replace")
        if "mock-http-upstream" in line:
            port = int(line.strip().split()[-1])
            break
    if port is None:
        proc.kill()
        raise RuntimeError("http upstream did not start")
    threading.Thread(target=lambda: proc.stderr.read(), daemon=True).start()
    return proc, port


def write_http_config(url: str, **extra) -> str:
    cfg = {
        "outcome": "http upstream works",
        "mandate": {
            "budget": 50000,
            "verbs": {"list-suppliers": {"cls": 0}},
        },
        "tools": {
            "list_suppliers": {"verb": "list-suppliers", "amount": 0},
        },
        "upstreams": [{
            "name": "remote",
            "url": url,
            "transport": extra.pop("transport", "streamable-http"),
        }],
        "approval": {"mode": "web", "host": "127.0.0.1", "port": 0},
        "session_dir": tempfile.mkdtemp(prefix="diffsheet-session-"),
    }
    cfg["upstreams"][0].update(extra)
    fd, path = tempfile.mkstemp(prefix="diffsheet-http-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh)
    return path


class TestPolicyDefaults(unittest.TestCase):
    def test_unlisted_tool_is_gated(self):
        policy = match_tool_policy("mystery_tool", {})
        self.assertTrue(policy.force_gate)
        self.assertFalse(policy.listed)

    def test_wildcard_matches(self):
        from diffsheet.mcp_config import ToolPolicy
        tools = {"list_*": ToolPolicy(verb="list-suppliers", listed=True)}
        policy = match_tool_policy("list_suppliers", tools)
        self.assertTrue(policy.listed)
        self.assertEqual(policy.verb, "list-suppliers")

    def test_config_rejects_inline_http_headers(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({
                "outcome": "x",
                "upstreams": [{
                    "name": "r",
                    "url": "https://example.invalid/mcp",
                    "headers": {"Authorization": "Bearer secret"},
                }],
            }, fh)
        with self.assertRaises(ValueError):
            load_config(path)
        os.unlink(path)


class TestUnlistedGate(unittest.TestCase):
    def test_unlisted_tool_waits_for_human(self):
        # confirm_delivery is listed; add an unlisted tool by using a
        # config that omits list_suppliers from tools.
        path = write_config()
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
        cfg["tools"].pop("list_suppliers")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        harness = ProxyHarness(path)
        try:
            outcome = {}

            def call():
                outcome["result"] = harness.call("list_suppliers")

            worker = threading.Thread(target=call)
            worker.start()
            pending = None
            deadline = time.time() + 5
            while time.time() < deadline:
                state = http_json(approval_api(harness.url, "/api/state"))
                if state.get("pending"):
                    pending = state["pending"]
                    break
                time.sleep(0.05)
            self.assertIsNotNone(pending)
            self.assertTrue(worker.is_alive())
            http_json(approval_api(harness.url, "/api/decide"), {"decision": "ok"})
            worker.join(timeout=5)
            self.assertFalse(outcome["result"].get("isError"))
        finally:
            harness.close()


class TestHttpUpstream(unittest.TestCase):
    def test_streamable_http_with_bearer_env(self):
        proc, port = start_http_upstream(token="test-token")
        os.environ["DIFFSHEET_TEST_TOKEN"] = "test-token"
        path = write_http_config(
            f"http://127.0.0.1:{port}/mcp",
            bearer_env="DIFFSHEET_TEST_TOKEN")
        harness = ProxyHarness(path)
        try:
            result = harness.call("list_suppliers")
            self.assertFalse(result.get("isError"))
            listed = harness.rpc.call("resources/list", {})
            self.assertTrue(listed.get("resources"))
            read = harness.rpc.call("resources/read",
                                    {"uri": listed["resources"][0]["uri"]})
            self.assertIn("northwind", read["contents"][0]["text"])
            prompts = harness.rpc.call("prompts/list", {})
            self.assertEqual(prompts["prompts"][0]["name"], "buy-equipment")
            got = harness.rpc.call("prompts/get", {"name": "buy-equipment"})
            self.assertTrue(got.get("messages"))
        finally:
            harness.close()
            proc.kill()

    def test_legacy_sse_upstream(self):
        proc, port = start_http_upstream()
        path = write_http_config(
            f"http://127.0.0.1:{port}/sse", transport="sse")
        harness = ProxyHarness(path)
        try:
            result = harness.call("list_suppliers")
            self.assertFalse(result.get("isError"))
        finally:
            harness.close()
            proc.kill()


class TestPersistence(unittest.TestCase):
    def test_restart_resumes_spend_and_hashes(self):
        session = tempfile.mkdtemp(prefix="diffsheet-session-")
        path = write_config(session_dir=session)
        harness = ProxyHarness(path)
        try:
            harness.call("list_suppliers")
            harness.call("hold_slot",
                         {"supplier": "northwind", "slot": "friday"})

            def approve():
                deadline = time.time() + 5
                while time.time() < deadline:
                    state = http_json(approval_api(harness.url, "/api/state"))
                    if state.get("pending"):
                        http_json(approval_api(harness.url, "/api/decide"),
                                  {"decision": "ok"})
                        return
                    time.sleep(0.05)

            threading.Thread(target=approve, daemon=True).start()
            paid = harness.call("pay", {"supplier": "northwind", "amount": 46000})
            self.assertFalse(paid.get("isError"))
        finally:
            harness.close()
        score_path = os.path.join(session, "score.dsheet")
        self.assertTrue(os.path.exists(score_path))
        with open(score_path, encoding="utf-8") as fh:
            first = fh.read()
        self.assertIn("pay", first)
        # Restart against the same session directory.
        path2 = write_config(session_dir=session)
        harness2 = ProxyHarness(path2)
        try:
            state = http_json(approval_api(harness2.url, "/api/state"))
            self.assertEqual(state["spent"], 46000)
            self.assertGreaterEqual(len(state["log"]), 3)
            # A further over-budget pay is refused using resumed spend.
            over = harness2.call("pay", {"supplier": "fabrikam", "amount": 52000})
            self.assertTrue(over.get("isError"))
            self.assertIn("budget", over["content"][0]["text"].lower())
        finally:
            harness2.close()

    def test_crash_pending_gate_recorded_as_rejected(self):
        session = tempfile.mkdtemp(prefix="diffsheet-session-")
        mandate = Mandate(budget=50000, verbs={"pay": VerbSpec(2)})
        rt = Runtime("job", mandate, approval=lambda req: True)
        save_runtime(rt, session, started_unix=time.time(), pending={
            "verb": "pay", "cls": 2, "amount": 46000,
        })
        restored, _ = restore_runtime("job", mandate, session,
                                      approval=lambda req: True)
        from diffsheet.session import reject_interrupted_gate, load_pending
        pending = load_pending(session)
        self.assertIsNotNone(pending)
        reject_interrupted_gate(restored, pending)
        self.assertTrue(any(mv.gate and mv.gate.get("decision") == "no"
                            for mv in restored.moves))


class TestProtocol(unittest.TestCase):
    def test_initialize_advertises_resources_and_prompts(self):
        harness = ProxyHarness(write_config())
        try:
            # ProxyHarness already initialized; list resources through the
            # same stdio client.
            resources = harness.rpc.call("resources/list", {})
            self.assertTrue(resources.get("resources"))
            prompts = harness.rpc.call("prompts/list", {})
            self.assertTrue(prompts.get("prompts"))
            ping = harness.rpc.call("ping", {})
            self.assertEqual(ping, {})
        finally:
            harness.close()

    def test_collision_namespaces_tool_names(self):
        path = write_config()
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
        second = dict(cfg["upstreams"][0])
        second["name"] = "suppliers-b"
        cfg["upstreams"].append(second)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        harness = ProxyHarness(path)
        try:
            listed = harness.rpc.call("tools/list", {})
            names = {t["name"] for t in listed["tools"]}
            self.assertIn("suppliers.list_suppliers", names)
            self.assertIn("suppliers-b.list_suppliers", names)
        finally:
            harness.close()

    def test_cancel_unblocks_pending_gate(self):
        harness = ProxyHarness(write_config())
        try:
            harness.call("hold_slot",
                         {"supplier": "northwind", "slot": "friday"})
            outcome = {}

            def pay():
                try:
                    outcome["result"] = harness.rpc.call(
                        "tools/call",
                        {"name": "pay",
                         "arguments": {"supplier": "northwind",
                                       "amount": 46000}})
                except Exception as exc:
                    outcome["error"] = str(exc)

            worker = threading.Thread(target=pay)
            worker.start()
            deadline = time.time() + 5
            while time.time() < deadline:
                state = http_json(approval_api(harness.url, "/api/state"))
                if state.get("pending"):
                    break
                time.sleep(0.05)
            # The pay request id is the next client id; send cancel for it.
            harness.rpc.send({
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": harness.rpc._next_id - 1,
                           "reason": "test"},
            })
            worker.join(timeout=5)
            state = http_json(approval_api(harness.url, "/api/state"))
            self.assertEqual(state["spent"], 0)
        finally:
            harness.close()


if __name__ == "__main__":
    unittest.main()
