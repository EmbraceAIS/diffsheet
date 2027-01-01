#!/usr/bin/env python3
"""Tiny Streamable HTTP (and optional legacy SSE) MCP upstream for tests."""
from __future__ import annotations

import json
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mock_suppliers import handle  # noqa: E402

SESSIONS = {}
SSE_QUEUES = {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def _auth_ok(self) -> bool:
        expected = os.environ.get("MOCK_HTTP_TOKEN")
        if not expected:
            return True
        got = self.headers.get("Authorization") or ""
        return got == f"Bearer {expected}"

    def do_POST(self):
        if not self._auth_ok():
            self.send_response(401)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        msg = json.loads(raw.decode("utf-8"))
        path = urlparse(self.path).path
        if path.startswith("/sse-messages"):
            session = parse_qs(urlparse(self.path).query).get("sessionId", [""])[0]
            reply = handle(msg)
            queue = SSE_QUEUES.get(session)
            if reply is not None and queue is not None:
                queue.append(reply)
            self.send_response(202)
            self.end_headers()
            return
        reply = handle(msg)
        session = self.headers.get("MCP-Session-Id") or str(uuid.uuid4())
        SESSIONS[session] = True
        if reply is None:
            self.send_response(202)
            self.send_header("MCP-Session-Id", session)
            self.end_headers()
            return
        body = json.dumps(reply).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("MCP-Session-Id", session)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._auth_ok():
            self.send_response(401)
            self.end_headers()
            return
        path = urlparse(self.path).path
        if path.rstrip("/") in ("/sse", "/mcp/sse"):
            session = str(uuid.uuid4())
            SSE_QUEUES[session] = []
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            endpoint = f"/sse-messages?sessionId={session}"
            self.wfile.write(f"event: endpoint\ndata: {endpoint}\n\n".encode())
            self.wfile.flush()
            try:
                while True:
                    queue = SSE_QUEUES.get(session) or []
                    if queue:
                        msg = queue.pop(0)
                        data = json.dumps(msg)
                        self.wfile.write(f"event: message\ndata: {data}\n\n".encode())
                        self.wfile.flush()
                    else:
                        import time
                        time.sleep(0.05)
            except Exception:
                return
        self.send_response(405)
        self.end_headers()

    def do_DELETE(self):
        self.send_response(200)
        self.end_headers()


def main() -> int:
    host = os.environ.get("MOCK_HTTP_HOST", "127.0.0.1")
    port = int(os.environ.get("MOCK_HTTP_PORT", "0"))
    httpd = ThreadingHTTPServer((host, port), Handler)
    bound = httpd.server_address[1]
    sys.stderr.write(f"mock-http-upstream {bound}\n")
    sys.stderr.flush()
    httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
