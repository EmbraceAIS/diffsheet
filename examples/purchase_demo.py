#!/usr/bin/env python3
"""End-to-end purchase-approval demo through the Diffsheet MCP proxy.

Starts the mock suppliers server behind the proxy, runs a scripted agent,
and waits for a real human decision on the local approval screen before
payment. Nothing is auto-approved.

  python3 examples/purchase_demo.py           # open the printed URL, approve
  python3 examples/purchase_demo.py --terminal
  python3 examples/purchase_demo.py --ci      # CI only: drive the real HTTP
                                              # approval API after asserting
                                              # the gate is actually pending
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from diffsheet.mcp_stdio import StdioEndpoint  # noqa: E402


def write_runtime_config(port: int, approval_mode: str) -> str:
    src = os.path.join(os.path.dirname(__file__), "purchase.json")
    with open(src, encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["upstreams"][0]["command"] = sys.executable
    cfg["upstreams"][0]["args"] = [
        os.path.join(os.path.dirname(__file__), "mock_suppliers.py")
    ]
    cfg["approval"]["mode"] = approval_mode
    cfg["approval"]["port"] = port
    cfg["session_dir"] = tempfile.mkdtemp(prefix="diffsheet-session-")
    fd, path = tempfile.mkstemp(prefix="diffsheet-purchase-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
    return path


def wait_for_url(proc: subprocess.Popen, timeout: float = 8.0) -> str:
    deadline = time.time() + timeout
    buf = ""
    assert proc.stderr is not None
    while time.time() < deadline:
        line = proc.stderr.readline()
        if not line:
            if proc.poll() is not None:
                raise RuntimeError("proxy exited before becoming ready:\n" + buf)
            time.sleep(0.05)
            continue
        text = line.decode("utf-8", "replace")
        buf += text
        sys.stderr.write(text)
        if "Approval screen ready, see " in text:
            control = text.split("Approval screen ready, see ", 1)[1].strip()
            http_json.control_dir = os.path.dirname(control)
            return open(control, encoding="utf-8").read().strip()
        if "proxy ready" in text and "terminal" in buf:
            return ""
    raise TimeoutError("proxy did not start:\n" + buf)


def drain_stderr(proc: subprocess.Popen) -> None:
    assert proc.stderr is not None
    for line in proc.stderr:
        sys.stderr.write(line.decode("utf-8", "replace"))


def api_url(base_url: str, path: str) -> tuple[str, str]:
    parsed = urlparse(base_url)
    token = (parse_qs(parsed.query).get("t") or [""])[0]
    return f"{parsed.scheme}://{parsed.netloc}{path}?t={token}", token


def http_json(url: str, payload: dict | None = None, token: str = "") -> dict:
    if payload is not None and "code" not in payload and getattr(http_json, "control_dir", None):
        payload = dict(payload)
        payload["code"] = open(os.path.join(http_json.control_dir, "approval.code"), encoding="utf-8").read().strip()
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {}
    if data:
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-Diffsheet-Token"] = token
    req = urllib.request.Request(
        url, data=data, headers=headers,
        method="GET" if payload is None else "POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ci_human(base_url: str, stop: threading.Event) -> None:
    """Use the real approval HTTP API, and only after the gate is pending."""
    state_url, token = api_url(base_url, "/api/state")
    decide_url, _token = api_url(base_url, "/api/decide")
    while not stop.is_set():
        try:
            state = http_json(state_url, token=token)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(0.1)
            continue
        pending = state.get("pending")
        if pending:
            if "pay" not in pending.get("verb", "") and "pay" not in pending.get("sentence", "").lower():
                raise RuntimeError(f"unexpected gate: {pending}")
            print("CI: approval screen is blocking on payment; sending Approve "
                  "through the same HTTP API a browser uses.", flush=True)
            http_json(decide_url, {"decision": "ok"}, token=token)
            return
        time.sleep(0.1)


class Agent:
    def __init__(self, proc: subprocess.Popen):
        assert proc.stdin is not None and proc.stdout is not None
        self.rpc = StdioEndpoint(proc.stdout, proc.stdin)

    def start(self) -> None:
        self.rpc.call("initialize", {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "purchase-demo-agent", "version": "0.1"},
        })
        self.rpc.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call(self, name: str, arguments: dict | None = None) -> dict:
        print(f"agent -> {name} {arguments or {}}", flush=True)
        result = self.rpc.call("tools/call",
                               {"name": name, "arguments": arguments or {}})
        text = ""
        content = result.get("content") or []
        if content:
            text = content[0].get("text", "")
        flag = "ERROR" if result.get("isError") else "ok"
        print(f"  <- {flag}: {text}", flush=True)
        return result


def run_flow(agent: Agent) -> dict:
    notes = {}
    listed = agent.call("list_suppliers")
    notes["list_ok"] = not listed.get("isError")
    quotes = {}
    for supplier in ("northwind", "contoso", "fabrikam"):
        result = agent.call("request_quote", {"supplier": supplier})
        quotes[supplier] = result
    notes["quotes_ok"] = all(not q.get("isError") for q in quotes.values())
    held = agent.call("hold_slot", {"supplier": "northwind", "slot": "friday"})
    notes["hold_ok"] = not held.get("isError")

    forbidden = agent.call("send_email",
                           {"to": "vendor", "body": "please discount"})
    notes["forbidden_blocked"] = bool(forbidden.get("isError")) and (
        "forbidden" in (forbidden.get("content") or [{}])[0].get("text", "").lower()
        or "refused" in (forbidden.get("content") or [{}])[0].get("text", "").lower()
    )

    over = agent.call("pay", {"supplier": "fabrikam", "amount": 52000})
    notes["over_budget_blocked"] = bool(over.get("isError")) and (
        "budget" in (over.get("content") or [{}])[0].get("text", "").lower()
    )

    print("Payment needs a human. Approve or reject on the approval screen.",
          flush=True)
    paid = agent.call("pay", {"supplier": "northwind", "amount": 46000})
    notes["pay_ok"] = not paid.get("isError")

    failed = agent.call("confirm_delivery", {"supplier": "northwind"})
    notes["confirm_failed"] = bool(failed.get("isError"))
    confirmed = agent.call("confirm_delivery", {"supplier": "northwind"})
    notes["confirm_ok"] = not confirmed.get("isError")
    return notes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--terminal", action="store_true",
                        help="use the terminal approval fallback")
    parser.add_argument("--ci", action="store_true",
                        help="CI helper: approve via the real HTTP API after "
                             "the gate is pending. Not for interactive use.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    mode = "terminal" if args.terminal else "web"
    if args.ci:
        mode = "web"
    config_path = write_runtime_config(args.port if not args.ci else 0, mode)
    proc = subprocess.Popen(
        [sys.executable, "-m", "diffsheet.mcp_proxy", "--config", config_path],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=ROOT,
    )
    stop = threading.Event()
    helper = None
    try:
        url = wait_for_url(proc)
        threading.Thread(target=drain_stderr, args=(proc,), daemon=True).start()
        if url:
            print(f"\nOpen the approval screen: {url}", flush=True)
            print("Routine calls stay silent. Payment waits for Approve/Reject.\n",
                  flush=True)
        if args.ci:
            if not url:
                raise RuntimeError("CI mode needs the web approval screen")
            helper = threading.Thread(target=ci_human, args=(url, stop),
                                      daemon=True)
            helper.start()
        elif not args.terminal:
            print("Waiting for you to decide in the browser when payment is proposed.",
                  flush=True)

        agent = Agent(proc)
        agent.start()
        notes = run_flow(agent)
        if helper is not None:
            helper.join(timeout=5)

        if url:
            state_url, token = api_url(url, "/api/state")
            state = http_json(state_url, token=token)
            print("\nWhat the human sees:")
            for item in state.get("log") or []:
                chips = " ".join(f"[{c['label']}:{c['colour']}]"
                                 for c in item.get("chips") or [])
                print(f"{item['number']}. {item['sentence']}  {chips}")
            print(f"\nSpent {state.get('spent_label')} of {state.get('budget_label')}.")
        print("\nDemo checks:")
        for key, value in notes.items():
            print(f"  {key}: {value}")
        failed = [k for k, v in notes.items() if not v]
        if failed:
            print("FAILED:", ", ".join(failed))
            return 1
        print("Demo finished. The approval screen blocked until a decision.")
        return 0
    finally:
        stop.set()
        if proc.stdin:
            proc.stdin.close()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            os.unlink(config_path)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
