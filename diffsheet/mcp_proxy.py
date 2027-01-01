"""Diffsheet MCP proxy: put a mandate in front of existing MCP tools.

The process is an MCP server to the agent (Claude Desktop, Cursor, or a
script) and an MCP client to one or more upstream stdio servers. Tool
calls are mapped onto Diffsheet verbs, checked against the mandate, gated
when the host registry says so, forwarded only if legal, and recorded as
proposed then done/fail from the upstream result.

No MCP SDK is required: the wire protocol used here is newline-delimited
JSON-RPC, which the standard library can speak.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
from typing import Any

from .approval import ApprovalGate, make_approval
from .mcp_config import (ProxyConfig, ToolPolicy, fail_reason, load_config,
                         tool_to_verb)
from .mcp_stdio import (INTERNAL_ERROR, INVALID_PARAMS, METHOD_NOT_FOUND,
                        StdioEndpoint, error, log, negotiate_protocol, result,
                        tool_text)
from .notation import DIFF_RE, IDENT_RE
from .runtime import (GateRejected, MandateViolation, ProposedMove, Revoked,
                      Runtime)


class UpstreamClient:
    def __init__(self, spec, protocol_version: str):
        env = os.environ.copy()
        env.update(spec.env)
        self.spec = spec
        self.proc = subprocess.Popen(
            [spec.command, *spec.args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            cwd=spec.cwd,
            env=env,
        )
        if self.proc.stdin is None or self.proc.stdout is None:
            raise RuntimeError(f"failed to open pipes for upstream {spec.name}")
        self.rpc = StdioEndpoint(self.proc.stdout, self.proc.stdin)
        info = self.rpc.call("initialize", {
            "protocolVersion": protocol_version,
            "capabilities": {},
            "clientInfo": {"name": "diffsheet-proxy", "version": "0.3.0"},
        })
        self.rpc.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.server_info = info.get("serverInfo") or {}
        listed = self.rpc.call("tools/list", {})
        self.tools = list(listed.get("tools") or [])

    def call_tool(self, name: str, arguments: dict) -> dict:
        return self.rpc.call("tools/call",
                             {"name": name, "arguments": arguments or {}})

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=2)


def _diff_token(key: str, value: Any) -> str | None:
    key = key.strip().lower().replace("_", "-")
    if not IDENT_RE.match(key):
        return None
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        token = f"{key}={value:g}" if isinstance(value, float) else f"{key}={value}"
        return token if DIFF_RE.match(token) else None
    if isinstance(value, str):
        cleaned = value.strip().lower().replace(" ", "-")
        cleaned = "".join(ch for ch in cleaned if ch.isalnum() or ch in "-_.")
        if not cleaned:
            return None
        token = f"{key}={cleaned}"
        return token if DIFF_RE.match(token) else None
    return None


class DiffsheetProxy:
    def __init__(self, config: ProxyConfig, approval: ApprovalGate | None = None,
                 protocol_version: str = "2025-11-25"):
        self.config = config
        self.protocol_version = protocol_version
        self.runtime_holder: dict = {}
        self.approval = approval
        self.lock = threading.Lock()
        self.upstreams: list[UpstreamClient] = []
        self.routes: dict[str, tuple[UpstreamClient, str, dict]] = {}
        self.runtime: Runtime | None = None

    def start(self) -> None:
        for spec in self.config.upstreams:
            client = UpstreamClient(spec, self.protocol_version)
            self.upstreams.append(client)
            for tool in client.tools:
                original = tool.get("name")
                if not original:
                    continue
                exposed = (f"{spec.name}.{original}"
                           if self.config.prefix_tools else original)
                if exposed in self.routes:
                    raise RuntimeError(
                        f"tool name collision: {exposed!r}; set prefix_tools")
                self.routes[exposed] = (client, original, tool)
        approval_cb = self.approval
        self.runtime = Runtime(
            self.config.outcome, self.config.mandate,
            approval=approval_cb,
            signing_keys=self.config.signing_keys,
        )
        self.runtime_holder["rt"] = self.runtime

    def close(self) -> None:
        if self.runtime is not None and self.runtime.result is None:
            try:
                pending = getattr(self.runtime, "_pending", None)
                self.runtime.finish("*" if pending is None else "*")
            except Exception:
                pass
        for client in self.upstreams:
            client.close()
        self.upstreams.clear()

    def list_tools(self) -> list[dict]:
        tools = []
        for exposed, (_client, original, tool) in self.routes.items():
            item = dict(tool)
            item["name"] = exposed
            desc = item.get("description") or original
            item["description"] = (
                f"{desc} (Diffsheet-supervised; irreversible or over-limit "
                f"calls pause or refuse.)"
            )
            tools.append(item)
        return tools

    def policy_for(self, exposed: str, original: str) -> ToolPolicy:
        if exposed in self.config.tools:
            return self.config.tools[exposed]
        if original in self.config.tools:
            return self.config.tools[original]
        return ToolPolicy(verb=tool_to_verb(original))

    def proposed_move(self, policy: ToolPolicy, arguments: dict) -> ProposedMove:
        arguments = arguments or {}
        amount = 0.0
        if policy.amount is not None:
            amount = float(policy.amount)
        elif policy.amount_arg:
            if policy.amount_arg not in arguments:
                raise MandateViolation(
                    f"tool requires argument {policy.amount_arg!r} to check the budget")
            try:
                amount = float(arguments[policy.amount_arg])
            except (TypeError, ValueError) as exc:
                raise MandateViolation(
                    f"argument {policy.amount_arg!r} must be a number") from exc
        diffs = []
        for key in policy.diffs_from:
            if key in arguments:
                token = _diff_token(key, arguments[key])
                if token:
                    diffs.append(token)
        # MCP tools do not carry a Diffsheet class claim. Use the host
        # registry class so the record does not invent a claim:c0 mismatch.
        cls = 0
        verbs = self.config.mandate.verbs
        if verbs and policy.verb in verbs:
            cls = verbs[policy.verb].cls
        return ProposedMove(policy.verb, cls=cls, amount=amount, diffs=diffs,
                            evidence=policy.evidence)

    def call_tool(self, name: str, arguments: dict | None) -> dict:
        if name not in self.routes:
            return tool_text(f"Diffsheet refused: unknown tool {name!r}.",
                             is_error=True)
        client, original, _tool = self.routes[name]
        policy = self.policy_for(name, original)
        arguments = arguments or {}
        with self.lock:
            assert self.runtime is not None
            try:
                move = self.proposed_move(policy, arguments)
                recorded = self.runtime.execute(move)
            except Revoked as exc:
                return tool_text(f"Diffsheet refused: {exc}", is_error=True)
            except GateRejected as exc:
                return tool_text(
                    f"Diffsheet refused: a human rejected this move ({exc}). "
                    "The upstream tool was not called.",
                    is_error=True)
            except MandateViolation as exc:
                return tool_text(
                    f"Diffsheet refused: {exc}. The upstream tool was not called.",
                    is_error=True)
            except ValueError as exc:
                return tool_text(f"Diffsheet refused: {exc}", is_error=True)

            try:
                upstream = client.call_tool(original, arguments)
            except Exception as exc:
                self.runtime.fail(recorded, fail_reason(str(exc)))
                return tool_text(
                    f"Diffsheet recorded a failure calling {original}: {exc}",
                    is_error=True)

            is_error = bool(upstream.get("isError"))
            if is_error:
                reason = "upstream-error"
                content = upstream.get("content") or []
                if content and isinstance(content[0], dict):
                    reason = fail_reason(str(content[0].get("text") or ""),
                                         default="upstream-error")
                self.runtime.fail(recorded, reason)
            else:
                self.runtime.done(recorded)
            return upstream

    def handle(self, msg: dict) -> dict | None:
        if "method" not in msg:
            if "id" in msg:
                return error(msg.get("id"), INVALID_PARAMS, "expected a request")
            return None
        method = msg["method"]
        msg_id = msg.get("id")
        params = msg.get("params") or {}
        is_notification = "id" not in msg

        if method == "notifications/initialized":
            return None
        if method == "notifications/cancelled":
            return None
        if is_notification:
            return None

        try:
            if method == "initialize":
                version = negotiate_protocol(params.get("protocolVersion"))
                self.protocol_version = version
                return result(msg_id, {
                    "protocolVersion": version,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "diffsheet", "version": "0.3.0"},
                    "instructions": (
                        "Tools are supervised by Diffsheet. Routine calls run "
                        "silently. Forbidden or over-budget calls are refused. "
                        "Irreversible calls wait for a human on the local "
                        "approval screen."
                    ),
                })
            if method == "ping":
                return result(msg_id, {})
            if method == "tools/list":
                return result(msg_id, {"tools": self.list_tools()})
            if method == "tools/call":
                name = params.get("name")
                if not isinstance(name, str) or not name:
                    return error(msg_id, INVALID_PARAMS, "tools/call needs name")
                arguments = params.get("arguments") or {}
                if not isinstance(arguments, dict):
                    return error(msg_id, INVALID_PARAMS,
                                 "tools/call arguments must be an object")
                return result(msg_id, self.call_tool(name, arguments))
            return error(msg_id, METHOD_NOT_FOUND, f"method not found: {method}")
        except Exception as exc:
            log(f"diffsheet proxy error: {exc}")
            return error(msg_id, INTERNAL_ERROR, str(exc))


def serve(config: ProxyConfig, approval_mode: str | None = None,
          approval_port: int | None = None) -> int:
    holder: dict = {}
    mode = approval_mode or config.approval.mode
    port = config.approval.port if approval_port is None else approval_port
    gate = make_approval(holder, mode=mode, host=config.approval.host, port=port)
    proxy = DiffsheetProxy(config, approval=gate)
    try:
        proxy.start()
        holder["rt"] = proxy.runtime
        if gate.url:
            log(f"Diffsheet approval screen: {gate.url}")
        log("Diffsheet MCP proxy ready on stdio.")
        stdin = sys.stdin.buffer
        stdout = sys.stdout.buffer
        endpoint = StdioEndpoint(stdin, stdout)
        while True:
            try:
                msg = endpoint.recv()
            except ValueError as exc:
                log(f"bad message: {exc}")
                continue
            if msg is None:
                break
            reply = proxy.handle(msg)
            if reply is not None:
                endpoint.send(reply)
    finally:
        proxy.close()
        gate.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Diffsheet MCP proxy: supervise upstream MCP tools.")
    parser.add_argument("--config", required=True,
                        help="path to a Diffsheet JSON config")
    parser.add_argument("--approval", choices=("web", "terminal", "web+terminal"),
                        help="override approval.mode from the config")
    parser.add_argument("--port", type=int,
                        help="override approval.port (0 = ephemeral)")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    return serve(config, approval_mode=args.approval, approval_port=args.port)


if __name__ == "__main__":
    sys.exit(main())
