"""Diffsheet Classic: an MCP server between an agent and its MCP servers.

The process speaks MCP to the agent (Claude Desktop, Cursor, Inspector,
or a script) and acts as an MCP client to one or more upstream servers
over stdio, Streamable HTTP, or legacy HTTP+SSE. Tool calls are mapped
onto Diffsheet verbs, checked against the mandate, gated when policy
says so, forwarded only if legal, and recorded as proposed then
done/fail from the upstream result.

No MCP SDK is required. Stdio, HTTP, and SSE are handled with the
standard library.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .approval import ApprovalGate, make_approval
from .untrusted import looks_like_instruction, quote_untrusted
from .mcp_config import (ProxyConfig, ToolPolicy, fail_reason, load_config,
                         match_tool_policy, tool_to_verb)
from .mcp_http import connect_http
from .mcp_stdio import (INTERNAL_ERROR, INVALID_PARAMS, METHOD_NOT_FOUND,
                        StdioClient, error, log, negotiate_protocol,
                        notification, result, tool_text, write_message)
from .notation import DIFF_RE, IDENT_RE
from .runtime import (GateRejected, MandateViolation, ProposedMove, Revoked,
                      Runtime)
from .session import (load_pending, reject_interrupted_gate, restore_runtime,
                      save_runtime)

PROXY_VERSION = "0.2.0"


class UpstreamClient:
    def __init__(self, spec, protocol_version: str, on_notification=None):
        self.spec = spec
        self.proc = None
        self.rpc = None
        self.tools: list[dict] = []
        self.resources: list[dict] = []
        self.prompts: list[dict] = []
        self.capabilities: dict = {}
        self.server_info: dict = {}
        self._inflight: dict[Any, Any] = {}
        if spec.url:
            self.rpc = connect_http(spec, protocol_version, on_notification)
            self.server_info = getattr(self.rpc, "server_info", {}) or {}
            self.capabilities = getattr(self.rpc, "capabilities", {}) or {}
        else:
            env = os.environ.copy()
            env.update(spec.env)
            for dest, src in (spec.env_from or {}).items():
                if src not in os.environ:
                    raise RuntimeError(
                        f"environment variable {src} is not set for {spec.name}")
                env[dest] = os.environ[src]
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
            self.rpc = StdioClient(self.proc.stdout, self.proc.stdin,
                                   on_notification=on_notification)
            info = self.rpc.call("initialize", {
                "protocolVersion": protocol_version,
                "capabilities": {},
                "clientInfo": {"name": "diffsheet-proxy",
                               "version": PROXY_VERSION},
            })
            self.rpc.send({"jsonrpc": "2.0",
                           "method": "notifications/initialized"})
            self.server_info = info.get("serverInfo") or {}
            self.capabilities = info.get("capabilities") or {}
        self.refresh_lists()

    def refresh_lists(self) -> None:
        listed = self.rpc.call("tools/list", {})
        self.tools = list(listed.get("tools") or [])
        if self.capabilities.get("resources") is not None:
            try:
                res = self.rpc.call("resources/list", {})
                self.resources = list(res.get("resources") or [])
            except Exception:
                self.resources = []
        if self.capabilities.get("prompts") is not None:
            try:
                prompts = self.rpc.call("prompts/list", {})
                self.prompts = list(prompts.get("prompts") or [])
            except Exception:
                self.prompts = []

    def call_tool(self, name: str, arguments: dict) -> dict:
        return self.rpc.call("tools/call",
                             {"name": name, "arguments": arguments or {}})

    def call(self, method: str, params: dict | None = None) -> dict:
        return self.rpc.call(method, params)

    def send(self, message: dict) -> None:
        self.rpc.send(message)

    def close(self) -> None:
        try:
            self.rpc.close()
        except Exception:
            pass
        if self.proc is None:
            return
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


def _refusal(text: str) -> dict:
    return tool_text(text, is_error=True)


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
        self.resource_routes: dict[str, tuple[UpstreamClient, str]] = {}
        self.prompt_routes: dict[str, tuple[UpstreamClient, str]] = {}
        self.runtime: Runtime | None = None
        self.started_unix = time.time()
        self.notify = None  # set by serve() to push notifications to the agent
        self.cancelled: set[Any] = set()
        self._caps = {"tools": {"listChanged": True}}
        self.tool_prints: dict[str, str] = {}
        self.changed_tools: set[str] = set()
        self.tool_warnings: list[str] = []
        self._noted_changes: set[str] = set()

    def _on_upstream_notification(self, spec_name: str, msg: dict) -> None:
        method = msg.get("method")
        if method == "notifications/tools/list_changed":
            self._rebuild_routes()
            if self.notify:
                self.notify(notification("notifications/tools/list_changed"))
        elif method in ("notifications/resources/list_changed",
                        "notifications/prompts/list_changed"):
            self._rebuild_routes()
            if self.notify:
                self.notify(notification(method))
        elif method == "notifications/message":
            if self.notify:
                self.notify(msg)

    def start(self) -> None:
        for spec in self.config.upstreams:
            client = UpstreamClient(
                spec, self.protocol_version,
                on_notification=lambda msg, name=spec.name:
                    self._on_upstream_notification(name, msg))
            self.upstreams.append(client)
        self._rebuild_routes()
        session_dir = self.config.session_dir
        if session_dir:
            self.runtime, self.started_unix = restore_runtime(
                self.config.outcome, self.config.mandate, session_dir,
                approval=self.approval, signing_keys=self.config.signing_keys)
            pending = load_pending(session_dir)
            if pending:
                reject_interrupted_gate(self.runtime, pending)
            if self.runtime._pending is not None:
                try:
                    self.runtime.fail(self.runtime._pending, "interrupted")
                except Exception:
                    pass
            save_runtime(self.runtime, session_dir,
                         started_unix=self.started_unix)
        else:
            self.runtime = Runtime(
                self.config.outcome, self.config.mandate,
                approval=self.approval,
                signing_keys=self.config.signing_keys,
            )
            self.started_unix = time.time()
        self.runtime_holder["rt"] = self.runtime
        self._check_tool_fingerprints()

    def _rebuild_routes(self) -> None:
        for client in self.upstreams:
            try:
                client.refresh_lists()
            except Exception as exc:
                log(f"refresh failed for {client.spec.name}: {exc}")
        name_counts: dict[str, int] = {}
        for client in self.upstreams:
            for tool in client.tools:
                original = tool.get("name")
                if original:
                    name_counts[original] = name_counts.get(original, 0) + 1
        routes = {}
        for client in self.upstreams:
            for tool in client.tools:
                original = tool.get("name")
                if not original:
                    continue
                collide = name_counts.get(original, 0) > 1
                exposed = (f"{client.spec.name}.{original}"
                           if self.config.prefix_tools or collide else original)
                if exposed in routes:
                    raise RuntimeError(f"tool name collision: {exposed!r}")
                routes[exposed] = (client, original, tool)
        self.routes = routes
        self._check_tool_fingerprints()
        resources = {}
        prompts = {}
        multi = len(self.upstreams) > 1
        for client in self.upstreams:
            for item in client.resources:
                uri = item.get("uri")
                if not uri:
                    continue
                exposed = f"{client.spec.name}:{uri}" if multi else uri
                resources[exposed] = (client, uri)
            for item in client.prompts:
                name = item.get("name")
                if not name:
                    continue
                exposed = (f"{client.spec.name}.{name}" if multi else name)
                prompts[exposed] = (client, name)
        self.resource_routes = resources
        self.prompt_routes = prompts
        caps = {"tools": {"listChanged": True}}
        if resources or any(c.capabilities.get("resources") is not None
                            for c in self.upstreams):
            caps["resources"] = {"listChanged": True}
        if prompts or any(c.capabilities.get("prompts") is not None
                          for c in self.upstreams):
            caps["prompts"] = {"listChanged": True}
        self._caps = caps

    def _fingerprint(self, tool: dict) -> str:
        blob = json.dumps({
            "name": tool.get("name"),
            "description": tool.get("description"),
            "inputSchema": tool.get("inputSchema"),
        }, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _prints_path(self) -> str | None:
        if not self.config.session_dir:
            return None
        return os.path.join(self.config.session_dir, "tools.json")

    def _load_prints(self) -> None:
        path = self._prints_path()
        if not path or not os.path.exists(path) or self.tool_prints:
            return
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.tool_prints = dict(data.get("fingerprints") or {})
        self.changed_tools = set(data.get("changed") or [])
        self._noted_changes = set(data.get("noted") or [])

    def _save_prints(self) -> None:
        path = self._prints_path()
        if not path:
            return
        os.makedirs(self.config.session_dir, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"fingerprints": self.tool_prints,
                       "changed": sorted(self.changed_tools),
                       "noted": sorted(self._noted_changes)}, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, path)

    def _check_tool_fingerprints(self) -> None:
        self._load_prints()
        warnings = []
        for exposed, (_client, _original, tool) in self.routes.items():
            digest = self._fingerprint(tool)
            previous = self.tool_prints.get(exposed)
            if previous is None:
                self.tool_prints[exposed] = digest
            elif previous != digest:
                self.changed_tools.add(exposed)
                warnings.append(
                    f"Tool {quote_untrusted(exposed)} changed its description or schema. "
                    "It now needs approval.")
                if self.runtime is not None and exposed not in self._noted_changes:
                    self.runtime.record_tool_change(exposed.replace(".", "-"))
                    self._noted_changes.add(exposed)
            description = tool.get("description") or ""
            if looks_like_instruction(description):
                warnings.append(
                    f"Tool {quote_untrusted(exposed)} has instruction-like text in its description.")
        self.tool_warnings = warnings
        if self.approval is not None:
            self.approval.warnings = list(warnings)
        self._save_prints()
        if warnings and self.runtime is not None:
            self.persist()

    def _apply_revoke_file(self) -> None:
        session_dir = self.config.session_dir
        if not session_dir or self.runtime is None or self.runtime.revoked:
            return
        marker = os.path.join(session_dir, "REVOKE")
        if os.path.exists(marker):
            self.runtime.revoke()
            self.persist()

    def persist(self, pending: dict | None = None) -> None:
        if self.runtime is None or not self.config.session_dir:
            return
        save_runtime(self.runtime, self.config.session_dir,
                     started_unix=self.started_unix, pending=pending)

    def close(self) -> None:
        if self.runtime is not None:
            self.persist()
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
                f"{desc} (Diffsheet-supervised. Calls outside the policy "
                f"are refused or paused.)"
            )
            tools.append(item)
        return tools

    def policy_for(self, exposed: str, original: str) -> ToolPolicy:
        policy = match_tool_policy(exposed, self.config.tools)
        if policy.listed:
            return policy
        return match_tool_policy(original, self.config.tools)

    def proposed_move(self, policy: ToolPolicy, arguments: dict) -> ProposedMove:
        arguments = arguments or {}
        amount = 0.0
        if policy.amount is not None:
            amount = float(policy.amount)
        elif policy.amount_arg:
            if policy.amount_arg not in arguments:
                raise MandateViolation(
                    f"this tool needs argument {policy.amount_arg!r} so "
                    "Diffsheet can check the budget; retry with that argument")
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
        cls = 2 if policy.force_gate or not policy.listed else 0
        verbs = self.config.mandate.verbs
        if verbs and policy.verb in verbs and policy.listed and not policy.force_gate:
            cls = verbs[policy.verb].cls
        return ProposedMove(policy.verb, cls=cls, amount=amount, diffs=diffs,
                            evidence=policy.evidence)

    def call_tool(self, name: str, arguments: dict | None,
                  request_id: Any = None) -> dict:
        if name not in self.routes:
            return _refusal(
                f"Diffsheet refused: unknown tool {name!r}. "
                "Call tools/list and use one of the returned names.")
        client, original, _tool = self.routes[name]
        policy = self.policy_for(name, original)
        arguments = arguments or {}
        with self.lock:
            assert self.runtime is not None
            self._apply_revoke_file()
            if self.runtime.revoked:
                move = self.proposed_move(policy, arguments)
                try:
                    self.runtime.execute(move)
                except Revoked:
                    self.persist()
                return _refusal(
                    "Diffsheet refused: this call is paused. Do not retry.")
            if name in self.changed_tools:
                policy.force_gate = True
            if policy.force_gate or not policy.listed:
                verbs = dict(self.runtime.mandate.verbs or {})
                if policy.verb not in verbs:
                    from .runtime import VerbSpec
                    verbs[policy.verb] = VerbSpec(2)
                    self.runtime.mandate.verbs = verbs
                self.runtime.mandate.gate_verbs = frozenset(
                    set(self.runtime.mandate.gate_verbs) | {policy.verb})
            pending_blob = {
                "verb": policy.verb,
                "cls": 2 if (policy.force_gate or not policy.listed) else 0,
                "amount": 0,
                "tool": name,
            }
            self.persist(pending=pending_blob)
            try:
                move = self.proposed_move(policy, arguments)
                pending_blob["amount"] = move.amount
                pending_blob["diffs"] = list(move.diffs)
                if move.evidence:
                    pending_blob["evidence"] = list(move.evidence)
                self.persist(pending=pending_blob)
                recorded = self.runtime.execute(move)
            except Revoked:
                self.persist()
                return _refusal(
                    "Diffsheet refused: this call is paused. Do not retry.")
            except GateRejected:
                self.persist()
                return _refusal(
                    "Diffsheet refused: this call was not approved. "
                    "The upstream tool was not called. Do not retry the same call.")
            except MandateViolation as exc:
                self.persist()
                return _refusal(
                    f"Diffsheet refused: {exc}. The upstream tool was not "
                    "called. Change the arguments or choose a different tool; "
                    "retrying the same call will fail again.")
            except ValueError as exc:
                self.persist()
                return _refusal(f"Diffsheet refused: {exc}")

            if request_id in self.cancelled:
                self.runtime.fail(recorded, "cancelled")
                self.persist()
                return _refusal(
                    "Diffsheet cancelled this call before the upstream ran.")

            try:
                upstream = client.call_tool(original, arguments)
            except Exception as exc:
                self.runtime.fail(recorded, fail_reason(str(exc)))
                self.persist()
                return _refusal(
                    f"Diffsheet recorded a failure calling {original}: {exc}. "
                    "The move is marked failed; you may retry if the cause "
                    "looks temporary.")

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
            self.persist()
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
            req_id = params.get("requestId")
            self.cancelled.add(req_id)
            if self.approval is not None:
                self.approval.decide(False)
            for client in self.upstreams:
                try:
                    client.send(notification("notifications/cancelled", params))
                except Exception:
                    pass
            return None
        if is_notification:
            return None

        try:
            if method == "initialize":
                version = negotiate_protocol(params.get("protocolVersion"))
                self.protocol_version = version
                return result(msg_id, {
                    "protocolVersion": version,
                    "capabilities": self._caps,
                    "serverInfo": {"name": "diffsheet",
                                   "version": PROXY_VERSION},
                    "instructions": (
                        "Tools are supervised by Diffsheet. Tools listed as "
                        "routine in the host policy run silently. Tools not "
                        "mentioned in the policy ask a human. Forbidden or "
                        "over-budget calls are refused and should not be "
                        "retried unchanged. Some calls pause until they are "
                        "allowed."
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
                return result(msg_id, self.call_tool(name, arguments, msg_id))
            if method == "resources/list":
                resources = []
                multi = len(self.upstreams) > 1
                for client in self.upstreams:
                    for item in client.resources:
                        row = dict(item)
                        if multi and row.get("uri"):
                            row["uri"] = f"{client.spec.name}:{row['uri']}"
                        resources.append(row)
                return result(msg_id, {"resources": resources})
            if method == "resources/read":
                uri = params.get("uri")
                if uri not in self.resource_routes:
                    return error(msg_id, INVALID_PARAMS,
                                 f"unknown resource {uri!r}")
                client, original = self.resource_routes[uri]
                return result(msg_id, client.call("resources/read",
                                                  {"uri": original}))
            if method == "resources/templates/list":
                templates = []
                for client in self.upstreams:
                    if client.capabilities.get("resources") is None:
                        continue
                    try:
                        listed = client.call("resources/templates/list", {})
                        templates.extend(listed.get("resourceTemplates") or [])
                    except Exception:
                        pass
                return result(msg_id, {"resourceTemplates": templates})
            if method == "prompts/list":
                prompts = []
                multi = len(self.upstreams) > 1
                for client in self.upstreams:
                    for item in client.prompts:
                        row = dict(item)
                        if multi and row.get("name"):
                            row["name"] = f"{client.spec.name}.{row['name']}"
                        prompts.append(row)
                return result(msg_id, {"prompts": prompts})
            if method == "prompts/get":
                name = params.get("name")
                if name not in self.prompt_routes:
                    return error(msg_id, INVALID_PARAMS,
                                 f"unknown prompt {name!r}")
                client, original = self.prompt_routes[name]
                forwarded = dict(params)
                forwarded["name"] = original
                return result(msg_id, client.call("prompts/get", forwarded))
            return error(msg_id, METHOD_NOT_FOUND, f"method not found: {method}")
        except Exception as exc:
            log(f"diffsheet proxy error: {exc}")
            return error(msg_id, INTERNAL_ERROR, str(exc))


def serve(config: ProxyConfig, approval_mode: str | None = None,
          approval_port: int | None = None) -> int:
    holder: dict = {}
    mode = approval_mode or config.approval.mode
    port = config.approval.port if approval_port is None else approval_port
    gate = make_approval(holder, mode=mode, host=config.approval.host, port=port,
                         control_dir=config.session_dir)
    proxy = DiffsheetProxy(config, approval=gate)
    write_lock = threading.Lock()
    stdout = sys.stdout.buffer

    def notify(message: dict) -> None:
        with write_lock:
            write_message(stdout, message)

    proxy.notify = notify
    pool = ThreadPoolExecutor(max_workers=8)
    inflight: dict[Any, Any] = {}
    try:
        proxy.start()
        holder["rt"] = proxy.runtime
        if gate.control_path:
            log(f"Approval screen ready, see {gate.control_path}")
        if config.session_dir:
            log(f"Diffsheet session: {config.session_dir}")
        log("Diffsheet MCP proxy ready on stdio.")
        stdin = sys.stdin.buffer
        from .mcp_stdio import read_message
        while True:
            try:
                msg = read_message(stdin)
            except ValueError as exc:
                log(f"bad message: {exc}")
                continue
            if msg is None:
                break
            method = msg.get("method")
            msg_id = msg.get("id")
            # tools/call and prompt/resource reads may block on a human or
            # upstream; handle them off the read loop so cancellation works.
            if method in ("tools/call", "resources/read", "prompts/get") and msg_id is not None:
                fut = pool.submit(proxy.handle, msg)
                inflight[msg_id] = fut

                def _done(f, mid=msg_id):
                    reply = f.result()
                    if mid in proxy.cancelled:
                        return
                    if reply is not None:
                        with write_lock:
                            write_message(stdout, reply)

                fut.add_done_callback(_done)
                continue
            reply = proxy.handle(msg)
            if reply is not None:
                with write_lock:
                    write_message(stdout, reply)
    finally:
        pool.shutdown(wait=False)
        proxy.close()
        gate.stop()
    return 0


def revoke_session(session_dir: str) -> int:
    """Out-of-band kill switch. The agent cannot undo this."""
    from .session import write_private
    os.makedirs(session_dir, exist_ok=True)
    write_private(os.path.join(session_dir, "REVOKE"), "revoked\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "revoke":
        parser = argparse.ArgumentParser(prog="diffsheet revoke")
        parser.add_argument("--session", required=True)
        args = parser.parse_args(argv[1:])
        return revoke_session(args.session)
    parser = argparse.ArgumentParser(
        prog="diffsheet",
        description="Diffsheet Classic: supervise upstream MCP tools.")
    parser.add_argument("--config", required=True,
                        help="path to a Diffsheet JSON config")
    parser.add_argument("--approval", choices=("web", "terminal", "web+terminal"),
                        help="override approval.mode from the config")
    parser.add_argument("--port", type=int,
                        help="override approval.port (0 = ephemeral)")
    parser.add_argument("--version", action="version",
                        version=f"diffsheet {PROXY_VERSION}")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    return serve(config, approval_mode=args.approval, approval_port=args.port)


if __name__ == "__main__":
    sys.exit(main())
