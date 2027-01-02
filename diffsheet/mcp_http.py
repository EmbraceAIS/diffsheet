"""MCP HTTP clients: Streamable HTTP and legacy HTTP+SSE (stdlib only).

Streamable HTTP (2025-03-26+): POST JSON-RPC to one endpoint; the server
may answer with application/json or text/event-stream. Session id and
protocol version travel in headers.

Legacy HTTP+SSE (2024-11-05): GET opens an SSE stream whose first event
names the POST endpoint; responses arrive on the SSE stream.

Auth headers are resolved from environment variables at connect time.
Tokens are never read from the config file.
"""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from typing import Any, Callable
from urllib.parse import urljoin

from .mcp_stdio import log, notification, request


class HttpError(RuntimeError):
    pass


def resolve_headers(spec) -> dict[str, str]:
    headers = {"Accept": "application/json, text/event-stream",
               "Content-Type": "application/json"}
    if getattr(spec, "bearer_env", None):
        token = _env(spec.bearer_env)
        headers["Authorization"] = f"Bearer {token}"
    for header, env_name in (getattr(spec, "headers_env", None) or {}).items():
        headers[header] = _env(env_name)
    return headers


def _env(name: str) -> str:
    import os
    value = os.environ.get(name)
    if value is None or value == "":
        raise HttpError(f"environment variable {name} is not set")
    return value


def _read_sse_events(fp) -> Any:
    event = {"event": "message", "data": []}
    while True:
        line = fp.readline()
        if not line:
            if event["data"]:
                yield _finish_event(event)
            return
        text = line.decode("utf-8", "replace").rstrip("\r\n")
        if text == "":
            if event["data"] or event.get("event") == "endpoint":
                yield _finish_event(event)
            event = {"event": "message", "data": []}
            continue
        if text.startswith(":"):
            continue
        if ":" in text:
            field, value = text.split(":", 1)
            if value.startswith(" "):
                value = value[1:]
        else:
            field, value = text, ""
        if field == "event":
            event["event"] = value
        elif field == "data":
            event["data"].append(value)
        elif field == "id":
            event["id"] = value


def _finish_event(event: dict) -> dict:
    return {"event": event.get("event") or "message",
            "data": "\n".join(event.get("data") or []),
            "id": event.get("id")}


class StreamableHttpClient:
    def __init__(self, url: str, headers: dict[str, str],
                 protocol_version: str,
                 on_notification: Callable[[dict], None] | None = None):
        self.url = url
        self.headers = dict(headers)
        self.protocol_version = protocol_version
        self.session_id: str | None = None
        self.on_notification = on_notification
        self._next_id = 1
        self._lock = threading.Lock()

    def _request_headers(self) -> dict[str, str]:
        headers = dict(self.headers)
        headers["MCP-Protocol-Version"] = self.protocol_version
        if self.session_id:
            headers["MCP-Session-Id"] = self.session_id
        return headers

    def send(self, message: dict) -> None:
        self._post(message, expect_response=False)

    def call(self, method: str, params: dict | None = None) -> dict:
        with self._lock:
            req_id = self._next_id
            self._next_id += 1
        msg = self._post(request(req_id, method, params), expect_response=True)
        if msg is None:
            raise HttpError(f"no response for {method}")
        if "error" in msg:
            err = msg["error"]
            raise RuntimeError(f"{method} failed: {err.get('message', err)}")
        return msg.get("result") or {}

    def _post(self, message: dict, expect_response: bool) -> dict | None:
        body = json.dumps(message).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, method="POST",
                                     headers=self._request_headers())
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                session = resp.headers.get("MCP-Session-Id")
                if session:
                    self.session_id = session
                if resp.status == 202 or not expect_response:
                    return None
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
                if ctype == "text/event-stream":
                    return self._read_sse_response(resp, message.get("id"))
                raw = resp.read()
                if not raw:
                    return None
                parsed = json.loads(raw.decode("utf-8"))
                if isinstance(parsed, list):
                    for item in parsed:
                        if item.get("id") == message.get("id"):
                            return item
                    return parsed[-1] if parsed else None
                return parsed
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise HttpError(f"HTTP {exc.code} from {self.url}: {detail}") from exc

    def _read_sse_response(self, resp, req_id) -> dict | None:
        for event in _read_sse_events(resp):
            if not event["data"]:
                continue
            try:
                msg = json.loads(event["data"])
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            if "method" in msg and "id" not in msg:
                if self.on_notification:
                    self.on_notification(msg)
                continue
            if msg.get("id") == req_id:
                return msg
        return None

    def close(self) -> None:
        if not self.session_id:
            return
        headers = self._request_headers()
        req = urllib.request.Request(self.url, method="DELETE", headers=headers)
        try:
            urllib.request.urlopen(req, timeout=5).close()
        except Exception:
            pass


class LegacySseClient:
    """Deprecated 2024-11-05 HTTP+SSE transport."""

    def __init__(self, url: str, headers: dict[str, str],
                 on_notification: Callable[[dict], None] | None = None):
        self.url = url
        self.headers = dict(headers)
        self.headers["Accept"] = "text/event-stream"
        self.on_notification = on_notification
        self._next_id = 1
        self._pending: dict[Any, dict] = {}
        self._events: dict[Any, threading.Event] = {}
        self._lock = threading.Lock()
        self._post_url: str | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._listen, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=15):
            raise HttpError(f"legacy SSE endpoint event not received from {url}")

    def _listen(self) -> None:
        req = urllib.request.Request(self.url, method="GET", headers=self.headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                for event in _read_sse_events(resp):
                    if self._stop.is_set():
                        return
                    if event["event"] == "endpoint":
                        self._post_url = urljoin(self.url, event["data"])
                        self._ready.set()
                        continue
                    if not event["data"]:
                        continue
                    try:
                        msg = json.loads(event["data"])
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    if "method" in msg and "id" not in msg:
                        if self.on_notification:
                            self.on_notification(msg)
                        continue
                    msg_id = msg.get("id")
                    with self._lock:
                        self._pending[msg_id] = msg
                        ev = self._events.get(msg_id)
                    if ev:
                        ev.set()
        except Exception as exc:
            log(f"legacy SSE listen failed: {exc}")
            self._ready.set()

    def send(self, message: dict) -> None:
        self._post(message)

    def call(self, method: str, params: dict | None = None) -> dict:
        with self._lock:
            req_id = self._next_id
            self._next_id += 1
            done = threading.Event()
            self._events[req_id] = done
        self._post(request(req_id, method, params))
        if not done.wait(timeout=60):
            raise HttpError(f"timeout waiting for {method}")
        with self._lock:
            msg = self._pending.pop(req_id, None)
            self._events.pop(req_id, None)
        if msg is None:
            raise HttpError(f"no response for {method}")
        if "error" in msg:
            err = msg["error"]
            raise RuntimeError(f"{method} failed: {err.get('message', err)}")
        return msg.get("result") or {}

    def _post(self, message: dict) -> None:
        if not self._post_url:
            raise HttpError("legacy SSE POST endpoint is not ready")
        headers = dict(self.headers)
        headers["Accept"] = "application/json, text/event-stream"
        headers["Content-Type"] = "application/json"
        body = json.dumps(message).encode("utf-8")
        req = urllib.request.Request(self._post_url, data=body, method="POST",
                                     headers=headers)
        try:
            urllib.request.urlopen(req, timeout=30).close()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise HttpError(f"HTTP {exc.code} from {self._post_url}: {detail}") from exc

    def close(self) -> None:
        self._stop.set()


def connect_http(spec, protocol_version: str,
                 on_notification: Callable[[dict], None] | None = None):
    headers = resolve_headers(spec)
    transport = (spec.transport or "auto").lower()
    if transport in ("sse", "http+sse", "legacy-sse"):
        client = LegacySseClient(spec.url, headers, on_notification)
        _handshake(client, protocol_version)
        return client
    if transport in ("streamable-http", "http", "auto"):
        try:
            client = StreamableHttpClient(spec.url, headers, protocol_version,
                                          on_notification)
            _handshake(client, protocol_version)
            return client
        except HttpError as exc:
            if transport != "auto":
                raise
            log(f"streamable HTTP failed ({exc}); trying legacy SSE")
            client = LegacySseClient(spec.url, headers, on_notification)
            _handshake(client, protocol_version)
            return client
    raise HttpError(f"unknown HTTP transport {transport!r}")


def _handshake(client, protocol_version: str) -> None:
    info = client.call("initialize", {
        "protocolVersion": protocol_version,
        "capabilities": {},
        "clientInfo": {"name": "diffsheet-proxy", "version": "0.2.0"},
    })
    negotiated = info.get("protocolVersion") or protocol_version
    if hasattr(client, "protocol_version"):
        client.protocol_version = negotiated
    client.send(notification("notifications/initialized"))
    client.server_info = info.get("serverInfo") or {}
    client.capabilities = info.get("capabilities") or {}
