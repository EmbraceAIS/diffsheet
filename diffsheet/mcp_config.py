"""Load a Diffsheet MCP proxy config from a small JSON file.

JSON is used because the library supports Python 3.10 (tomllib is 3.11+)
and JSON is what MCP clients already use for server launch configs.
Secrets never belong in this file: HTTP auth is named by environment
variable, and stdio secrets use env_from.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
from dataclasses import dataclass, field

from .notation import IDENT_RE
from .runtime import Mandate, VerbSpec

TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9._*?-]{1,128}$")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SECRETISH = re.compile(r"(token|secret|password|authorization|api[_-]?key)",
                       re.I)


def tool_to_verb(tool_name: str) -> str:
    """Map an MCP tool name onto a Diffsheet verb ident."""
    verb = tool_name.strip().lower().replace("_", "-").replace(".", "-")
    verb = re.sub(r"[^a-z0-9-]", "-", verb)
    verb = re.sub(r"-{2,}", "-", verb).strip("-")
    if not verb or not IDENT_RE.match(verb):
        raise ValueError(f"tool name {tool_name!r} cannot map to a verb ident")
    return verb


def fail_reason(text: str | None, default: str = "upstream-error") -> str:
    """Turn an upstream error into a notation ident for N=fail:reason."""
    if not text:
        return default
    token = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    if not token:
        return default
    if token[0].isdigit():
        token = "e-" + token
    token = token[:40].strip("-")
    return token if IDENT_RE.match(token) else default


@dataclass
class ToolPolicy:
    verb: str
    amount: float | None = None
    amount_arg: str | None = None
    evidence: tuple[str, str] | None = None
    diffs_from: tuple[str, ...] = ()
    force_gate: bool = False
    listed: bool = True


@dataclass
class UpstreamSpec:
    name: str
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    env_from: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    url: str | None = None
    transport: str = "stdio"
    bearer_env: str | None = None
    headers_env: dict[str, str] = field(default_factory=dict)


@dataclass
class ApprovalSpec:
    mode: str = "web"          # web | terminal | web+terminal
    host: str = "127.0.0.1"
    port: int = 8765


@dataclass
class ProxyConfig:
    outcome: str
    mandate: Mandate
    upstreams: list[UpstreamSpec]
    tools: dict[str, ToolPolicy]
    approval: ApprovalSpec
    path: str
    base_dir: str
    prefix_tools: bool = False
    signing_keys: dict | str | None = None
    session_dir: str | None = None


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise ValueError(message)


def _as_ident_list(name: str, values) -> frozenset:
    if values is None:
        return frozenset()
    _require(isinstance(values, list), f"{name} must be a list of idents")
    out = []
    for item in values:
        _require(isinstance(item, str) and IDENT_RE.match(item),
                 f"{name} entry must be a notation ident, got {item!r}")
        out.append(item)
    return frozenset(out)


def _parse_verbs(raw) -> dict | None:
    if raw is None:
        return None
    _require(isinstance(raw, dict), "mandate.verbs must be an object")
    verbs = {}
    for verb, spec in raw.items():
        _require(isinstance(verb, str) and IDENT_RE.match(verb),
                 f"registry verb must be a notation ident, got {verb!r}")
        if isinstance(spec, int) and not isinstance(spec, bool):
            verbs[verb] = VerbSpec(spec)
        elif isinstance(spec, dict):
            _require("cls" in spec, f"verb {verb!r} needs cls")
            verbs[verb] = VerbSpec(int(spec["cls"]),
                                   tuple(spec.get("effects") or ()))
        else:
            raise ValueError(f"verb {verb!r} must be an int or object")
    return verbs


def _parse_tool_policy(tool: str, raw) -> ToolPolicy:
    _require(TOOL_NAME_RE.match(tool) is not None,
             f"tool name {tool!r} is not a valid MCP tool name or pattern")
    if raw is None:
        raw = {}
    _require(isinstance(raw, dict), f"tools.{tool} must be an object")
    fallback = tool.replace("*", "x").replace("?", "x")
    verb = raw.get("verb") or tool_to_verb(fallback)
    _require(isinstance(verb, str) and IDENT_RE.match(verb),
             f"tools.{tool}.verb must be a notation ident")
    amount = raw.get("amount")
    amount_arg = raw.get("amount_arg")
    if amount is not None:
        _require(isinstance(amount, (int, float)) and not isinstance(amount, bool),
                 f"tools.{tool}.amount must be a number")
        amount = float(amount)
        _require(amount >= 0, f"tools.{tool}.amount must be >= 0")
    if amount_arg is not None:
        _require(isinstance(amount_arg, str) and amount_arg,
                 f"tools.{tool}.amount_arg must be a string")
    evidence = raw.get("evidence")
    ev = None
    if evidence is not None:
        _require(isinstance(evidence, list) and len(evidence) == 2
                 and evidence[0] in ("ev", "cl"),
                 f"tools.{tool}.evidence must be ['ev'|'cl', ident]")
        _require(isinstance(evidence[1], str) and IDENT_RE.match(evidence[1]),
                 f"tools.{tool}.evidence source must be a notation ident")
        ev = (evidence[0], evidence[1])
    diffs_from = raw.get("diffs_from") or []
    _require(isinstance(diffs_from, list)
             and all(isinstance(x, str) for x in diffs_from),
             f"tools.{tool}.diffs_from must be a list of argument names")
    force_gate = bool(raw.get("gate", False))
    return ToolPolicy(verb=verb, amount=amount, amount_arg=amount_arg,
                      evidence=ev, diffs_from=tuple(diffs_from),
                      force_gate=force_gate, listed=True)


def match_tool_policy(name: str, tools: dict[str, ToolPolicy]) -> ToolPolicy:
    if name in tools:
        return tools[name]
    best = None
    best_len = -1
    for pattern, policy in tools.items():
        if any(ch in pattern for ch in "*?") and fnmatch.fnmatch(name, pattern):
            if len(pattern) > best_len:
                best = policy
                best_len = len(pattern)
    if best is not None:
        return best
    return ToolPolicy(verb=tool_to_verb(name), force_gate=True, listed=False)


def _parse_env_map(name: str, raw, *, values_are_env_names: bool) -> dict:
    if raw is None:
        return {}
    _require(isinstance(raw, dict), f"{name} must be an object")
    out = {}
    for key, value in raw.items():
        _require(isinstance(key, str) and key, f"{name} keys must be strings")
        _require(isinstance(value, str), f"{name}.{key} must be a string")
        if values_are_env_names:
            _require(ENV_NAME_RE.match(value) is not None,
                     f"{name}.{key} must name an environment variable")
        elif SECRETISH.search(key):
            raise ValueError(
                f"{name}.{key} looks like a secret; put the value in the "
                f"environment and reference it from env_from or headers_env")
        out[key] = value
    return out


def load_config(path: str) -> ProxyConfig:
    path = os.path.abspath(path)
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    _require(isinstance(raw, dict), "config root must be an object")
    base_dir = os.path.dirname(path)

    outcome = raw.get("outcome")
    _require(isinstance(outcome, str) and outcome.strip(),
             "outcome must be a non-empty string")

    mandate_raw = raw.get("mandate") or {}
    _require(isinstance(mandate_raw, dict), "mandate must be an object")
    mandate = Mandate(
        budget=float(mandate_raw.get("budget") or 0),
        deadline_s=(None if mandate_raw.get("deadline_s") is None
                    else float(mandate_raw["deadline_s"])),
        forbidden_verbs=_as_ident_list("forbidden_verbs",
                                       mandate_raw.get("forbidden_verbs")),
        gate_classes=frozenset(mandate_raw.get("gate_classes") or (2, 3)),
        gate_verbs=_as_ident_list("gate_verbs", mandate_raw.get("gate_verbs")),
        timed_cancel_s=int(mandate_raw.get("timed_cancel_s", 3)),
        verbs=_parse_verbs(mandate_raw.get("verbs")),
        currency=mandate_raw.get("currency"),
        payment_verbs=_as_ident_list(
            "payment_verbs",
            mandate_raw.get("payment_verbs") or ["pay", "pay-deposit"]),
        velocity_limits=tuple(
            (int(item[0]), float(item[1]))
            for item in (mandate_raw.get("velocity_limits")
                         or ((3, 600), (10, 86400)))),
        duplicate_window_s=float(mandate_raw.get("duplicate_window_s", 600)),
        new_payee_gate=bool(mandate_raw.get("new_payee_gate", True)),
        allow_unknown_payee=bool(mandate_raw.get("allow_unknown_payee", False)),
        payee_allowlist=frozenset(mandate_raw.get("payee_allowlist") or []),
        payee_cap=float(mandate_raw.get("payee_cap") or 0),
        daily_cap=float(mandate_raw.get("daily_cap") or 0),
        payee_key=str(mandate_raw.get("payee_key") or "supplier"),
    )

    upstreams_raw = raw.get("upstreams")
    _require(isinstance(upstreams_raw, list) and upstreams_raw,
             "upstreams must be a non-empty list")
    upstreams = []
    for i, item in enumerate(upstreams_raw):
        _require(isinstance(item, dict), f"upstreams[{i}] must be an object")
        name = item.get("name") or f"upstream{i+1}"
        _require(isinstance(name, str) and name, f"upstreams[{i}].name required")
        url = item.get("url")
        command = item.get("command")
        if url:
            _require(isinstance(url, str) and url.startswith(("http://", "https://")),
                     f"upstreams[{i}].url must be an http(s) URL")
            transport = item.get("transport") or "auto"
            _require(transport in ("auto", "streamable-http", "http",
                                   "sse", "http+sse", "legacy-sse"),
                     f"upstreams[{i}].transport is not supported")
            bearer_env = item.get("bearer_env")
            if bearer_env is not None:
                _require(isinstance(bearer_env, str) and ENV_NAME_RE.match(bearer_env),
                         f"upstreams[{i}].bearer_env must be an env var name")
            headers_env = _parse_env_map(f"upstreams[{i}].headers_env",
                                         item.get("headers_env"),
                                         values_are_env_names=True)
            if item.get("headers"):
                raise ValueError(
                    f"upstreams[{i}].headers is not allowed; use headers_env "
                    "so tokens stay out of the config file")
            upstreams.append(UpstreamSpec(
                name=name, url=url, transport=transport,
                bearer_env=bearer_env, headers_env=headers_env))
            continue
        _require(isinstance(command, str) and command,
                 f"upstreams[{i}] needs command (stdio) or url (HTTP)")
        args = item.get("args") or []
        _require(isinstance(args, list) and all(isinstance(a, str) for a in args),
                 f"upstreams[{i}].args must be a list of strings")
        env = _parse_env_map(f"upstreams[{i}].env", item.get("env"),
                             values_are_env_names=False)
        env_from = _parse_env_map(f"upstreams[{i}].env_from",
                                  item.get("env_from"),
                                  values_are_env_names=True)
        cwd = item.get("cwd")
        if cwd is not None:
            _require(isinstance(cwd, str), f"upstreams[{i}].cwd must be a string")
            if not os.path.isabs(cwd):
                cwd = os.path.join(base_dir, cwd)
        else:
            cwd = base_dir
        resolved_args = []
        for arg in args:
            if arg.endswith(".py") and not os.path.isabs(arg):
                candidate = os.path.join(base_dir, arg)
                resolved_args.append(candidate if os.path.exists(candidate) else arg)
            else:
                resolved_args.append(arg)
        upstreams.append(UpstreamSpec(name=name, command=command,
                                      args=resolved_args, env=env,
                                      env_from=env_from, cwd=cwd,
                                      transport="stdio"))

    tools_raw = raw.get("tools") or {}
    _require(isinstance(tools_raw, dict), "tools must be an object")
    tools = {name: _parse_tool_policy(name, spec)
             for name, spec in tools_raw.items()}

    approval_raw = raw.get("approval") or {}
    _require(isinstance(approval_raw, dict), "approval must be an object")
    mode = approval_raw.get("mode", "web")
    _require(mode in ("web", "terminal", "web+terminal"),
             "approval.mode must be web, terminal, or web+terminal")
    host = approval_raw.get("host", "127.0.0.1")
    _require(host in ("127.0.0.1", "localhost", "::1"),
             "approval.host must be a loopback address")
    port = int(approval_raw.get("port", 8765))
    _require(0 <= port <= 65535, "approval.port must be 0-65535")

    signing = raw.get("signing_keys")
    if signing is not None:
        _require(isinstance(signing, (str, dict)),
                 "signing_keys must be a string or object")

    session_dir = raw.get("session_dir")
    if session_dir is None:
        stem = os.path.splitext(os.path.basename(path))[0]
        session_dir = os.path.join(base_dir, ".diffsheet", stem)
    else:
        _require(isinstance(session_dir, str) and session_dir,
                 "session_dir must be a string")
        if not os.path.isabs(session_dir):
            session_dir = os.path.join(base_dir, session_dir)

    return ProxyConfig(
        outcome=outcome,
        mandate=mandate,
        upstreams=upstreams,
        tools=tools,
        approval=ApprovalSpec(mode=mode, host=host, port=port),
        path=path,
        base_dir=base_dir,
        prefix_tools=bool(raw.get("prefix_tools", False)),
        signing_keys=signing,
        session_dir=session_dir,
    )
