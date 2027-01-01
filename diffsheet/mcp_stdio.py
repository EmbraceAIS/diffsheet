"""Minimal MCP stdio transport and JSON-RPC helpers (stdlib only).

MCP stdio is newline-delimited JSON-RPC 2.0: one UTF-8 message per line,
no embedded newlines. Some older clients still use LSP-style
Content-Length frames; the reader accepts both, the writer emits
newline-delimited messages (the current spec).

This is a small subset of MCP — initialize, ping, tools/list, tools/call —
enough to proxy tools. It is not a full SDK. Logs go to stderr so stdout
stays a clean protocol channel.
"""
from __future__ import annotations

import json
import sys
from typing import Any, BinaryIO, TextIO

JSONRPC = "2.0"
SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2025-11-25"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def negotiate_protocol(requested: str | None) -> str:
    if requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return DEFAULT_PROTOCOL_VERSION


def read_message(stream: BinaryIO) -> dict | None:
    """Read one JSON-RPC message. Return None on EOF."""
    while True:
        line = stream.readline()
        if not line:
            return None
        if line in (b"\n", b"\r\n"):
            continue
        stripped = line.lstrip()
        if stripped.lower().startswith(b"content-length:"):
            return _read_content_length(stream, stripped)
        try:
            msg = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid JSON-RPC line: {exc}") from exc
        if not isinstance(msg, dict):
            raise ValueError("JSON-RPC message must be an object")
        return msg


def _read_content_length(stream: BinaryIO, first_header: bytes) -> dict | None:
    headers = {}
    line = first_header
    while True:
        if line in (b"\n", b"\r\n", b""):
            break
        if b":" not in line:
            raise ValueError("malformed Content-Length header block")
        key, value = line.decode("ascii", "replace").split(":", 1)
        headers[key.strip().lower()] = value.strip()
        line = stream.readline()
        if not line:
            return None
    try:
        length = int(headers["content-length"])
    except (KeyError, ValueError) as exc:
        raise ValueError("missing or invalid Content-Length") from exc
    body = stream.read(length)
    if len(body) < length:
        return None
    msg = json.loads(body.decode("utf-8"))
    if not isinstance(msg, dict):
        raise ValueError("JSON-RPC message must be an object")
    return msg


def write_message(stream: BinaryIO, message: dict) -> None:
    payload = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
    if "\n" in payload:
        raise ValueError("MCP messages must not contain embedded newlines")
    stream.write(payload.encode("utf-8") + b"\n")
    stream.flush()


def request(id_: Any, method: str, params: dict | None = None) -> dict:
    msg = {"jsonrpc": JSONRPC, "id": id_, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def notification(method: str, params: dict | None = None) -> dict:
    msg = {"jsonrpc": JSONRPC, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def result(id_: Any, value: Any) -> dict:
    return {"jsonrpc": JSONRPC, "id": id_, "result": value}


def error(id_: Any, code: int, message: str, data: Any = None) -> dict:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": JSONRPC, "id": id_, "error": err}


def tool_text(text: str, *, is_error: bool = False,
              structured: dict | None = None) -> dict:
    out: dict[str, Any] = {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }
    if structured is not None:
        out["structuredContent"] = structured
    return out


def log(message: str, stream: TextIO | None = None) -> None:
    (stream or sys.stderr).write(message.rstrip() + "\n")
    (stream or sys.stderr).flush()


class StdioEndpoint:
    """Synchronous request/response helper over a pair of binary streams."""

    def __init__(self, reader: BinaryIO, writer: BinaryIO):
        self.reader = reader
        self.writer = writer
        self._next_id = 1

    def send(self, message: dict) -> None:
        write_message(self.writer, message)

    def recv(self) -> dict | None:
        return read_message(self.reader)

    def call(self, method: str, params: dict | None = None) -> dict:
        req_id = self._next_id
        self._next_id += 1
        self.send(request(req_id, method, params))
        while True:
            msg = self.recv()
            if msg is None:
                raise ConnectionError(f"EOF waiting for {method} response")
            if msg.get("id") != req_id:
                # Ignore notifications and unrelated messages.
                continue
            if "error" in msg:
                err = msg["error"]
                raise RuntimeError(
                    f"{method} failed: {err.get('message', err)}")
            return msg.get("result") or {}


class StdioClient:
    """Threaded stdio client that can receive notifications during a call."""

    def __init__(self, reader: BinaryIO, writer: BinaryIO,
                 on_notification=None):
        import threading
        self.reader = reader
        self.writer = writer
        self.on_notification = on_notification
        self._next_id = 1
        self._pending: dict[Any, dict] = {}
        self._events: dict[Any, threading.Event] = {}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._closed = False
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def send(self, message: dict) -> None:
        with self._write_lock:
            write_message(self.writer, message)

    def call(self, method: str, params: dict | None = None,
             timeout: float = 120.0) -> dict:
        import threading
        with self._lock:
            req_id = self._next_id
            self._next_id += 1
            done = threading.Event()
            self._events[req_id] = done
        self.send(request(req_id, method, params))
        if not done.wait(timeout=timeout):
            raise TimeoutError(f"timeout waiting for {method}")
        with self._lock:
            msg = self._pending.pop(req_id, None)
            self._events.pop(req_id, None)
        if msg is None:
            raise ConnectionError(f"no response for {method}")
        if "error" in msg:
            err = msg["error"]
            raise RuntimeError(f"{method} failed: {err.get('message', err)}")
        return msg.get("result") or {}

    def cancel(self, req_id: Any, reason: str = "cancelled") -> None:
        self.send(notification("notifications/cancelled",
                               {"requestId": req_id, "reason": reason}))

    def _read_loop(self) -> None:
        while not self._closed:
            try:
                msg = read_message(self.reader)
            except Exception:
                break
            if msg is None:
                break
            if "method" in msg and "id" not in msg:
                if self.on_notification:
                    try:
                        self.on_notification(msg)
                    except Exception:
                        pass
                continue
            msg_id = msg.get("id")
            with self._lock:
                self._pending[msg_id] = msg
                done = self._events.get(msg_id)
            if done:
                done.set()

    def close(self) -> None:
        self._closed = True
