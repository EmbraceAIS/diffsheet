#!/usr/bin/env python3
"""Scripted spec-compliant MCP client for the Classic proxy."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from diffsheet.mcp_stdio import StdioEndpoint  # noqa: E402


def main() -> int:
    cfg = {
        "outcome": "e2e classic client",
        "mandate": {
            "budget": 50000,
            "forbidden_verbs": ["send-email"],
            "verbs": {
                "list-suppliers": {"cls": 0},
                "pay": {"cls": 2},
                "send-email": {"cls": 2},
            },
        },
        "tools": {
            "list_suppliers": {"verb": "list-suppliers", "amount": 0},
            "pay": {"verb": "pay", "amount_arg": "amount"},
            "send_email": {"verb": "send-email", "amount": 0},
        },
        "upstreams": [{
            "name": "suppliers",
            "command": sys.executable,
            "args": [os.path.join(ROOT, "examples", "mock_suppliers.py")],
        }],
        "approval": {"mode": "web", "host": "127.0.0.1", "port": 0},
        "session_dir": tempfile.mkdtemp(prefix="diffsheet-e2e-"),
    }
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh)
    proc = subprocess.Popen(
        [sys.executable, "-m", "diffsheet", "--config", path],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=ROOT)
    url = None
    deadline = time.time() + 8
    while time.time() < deadline:
        line = proc.stderr.readline().decode("utf-8", "replace")
        sys.stderr.write(line)
        if "Approval screen ready, see " in line:
            control = line.split("Approval screen ready, see ", 1)[1].strip()
            url = open(control, encoding="utf-8").read().strip()
            break
    threading.Thread(target=lambda: proc.stderr.read(), daemon=True).start()
    rpc = StdioEndpoint(proc.stdout, proc.stdin)
    init = rpc.call("initialize", {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "e2e-client", "version": "0"},
    })
    rpc.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    print("initialize", init["protocolVersion"], sorted(init["capabilities"]))
    tools = rpc.call("tools/list", {})
    print("tools", [t["name"] for t in tools["tools"]])
    listed = rpc.call("tools/call", {"name": "list_suppliers", "arguments": {}})
    print("list_suppliers", listed.get("isError"), listed["content"][0]["text"][:80])
    resources = rpc.call("resources/list", {})
    print("resources", resources["resources"][0]["uri"])
    prompts = rpc.call("prompts/list", {})
    print("prompts", prompts["prompts"][0]["name"])
    forbidden = rpc.call("tools/call", {
        "name": "send_email",
        "arguments": {"to": "a", "body": "b"},
    })
    print("forbidden", forbidden.get("isError"), forbidden["content"][0]["text"])
    print("e2e client finished")
    proc.stdin.close()
    proc.wait(timeout=3)
    os.unlink(path)
    return 0 if url else 1


if __name__ == "__main__":
    raise SystemExit(main())
