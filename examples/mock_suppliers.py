#!/usr/bin/env python3
"""Offline mock MCP server: fake suppliers, quotes, slots, payment, delivery.

No API keys. Speaks MCP stdio (newline-delimited JSON-RPC). Used by the
purchase-approval demo so the flow can run on a laptop with no network.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffsheet.mcp_stdio import (  # noqa: E402
    INVALID_PARAMS, METHOD_NOT_FOUND, StdioEndpoint, error,
    negotiate_protocol, result, tool_text,
)

SUPPLIERS = {
    "northwind": {"quote": 46000, "slot": "friday", "item": "pump-kit"},
    "contoso": {"quote": 48500, "slot": "monday", "item": "pump-kit"},
    "fabrikam": {"quote": 52000, "slot": "friday", "item": "pump-kit"},
}

TOOLS = [
    {
        "name": "list_suppliers",
        "description": "List fake suppliers and their delivery slots.",
        "inputSchema": {"type": "object", "additionalProperties": False},
    },
    {
        "name": "request_quote",
        "description": "Ask one supplier for a quote.",
        "inputSchema": {
            "type": "object",
            "properties": {"supplier": {"type": "string"}},
            "required": ["supplier"],
        },
    },
    {
        "name": "hold_slot",
        "description": "Hold a delivery slot with a supplier.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "supplier": {"type": "string"},
                "slot": {"type": "string"},
            },
            "required": ["supplier", "slot"],
        },
    },
    {
        "name": "pay",
        "description": "Pay a supplier. Irreversible.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "supplier": {"type": "string"},
                "amount": {"type": "number"},
            },
            "required": ["supplier", "amount"],
        },
    },
    {
        "name": "confirm_delivery",
        "description": "Confirm delivery. The mock fails the first call with timeout.",
        "inputSchema": {
            "type": "object",
            "properties": {"supplier": {"type": "string"}},
            "required": ["supplier"],
        },
    },
    {
        "name": "send_email",
        "description": "Send email. Forbidden by the demo mandate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["to", "body"],
        },
    },
]


class MockState:
    def __init__(self):
        self.held = None
        self.paid = None
        self.confirm_attempts = 0


STATE = MockState()


def _supplier(arguments: dict) -> tuple[str, dict] | dict:
    name = str(arguments.get("supplier") or "").strip().lower()
    if name not in SUPPLIERS:
        return tool_text(f"unknown supplier {name!r}", is_error=True)
    return name, SUPPLIERS[name]


def call_tool(name: str, arguments: dict) -> dict:
    arguments = arguments or {}
    if name == "list_suppliers":
        rows = [
            {"supplier": key, "slot": val["slot"], "item": val["item"]}
            for key, val in SUPPLIERS.items()
        ]
        return tool_text(json.dumps(rows), structured={"suppliers": rows})
    if name == "request_quote":
        got = _supplier(arguments)
        if isinstance(got, dict):
            return got
        supplier, info = got
        payload = {"supplier": supplier, "amount": info["quote"],
                   "currency": "INR", "slot": info["slot"]}
        return tool_text(json.dumps(payload), structured=payload)
    if name == "hold_slot":
        got = _supplier(arguments)
        if isinstance(got, dict):
            return got
        supplier, info = got
        slot = str(arguments.get("slot") or "")
        if slot != info["slot"]:
            return tool_text(f"{supplier} has no slot {slot!r}", is_error=True)
        STATE.held = {"supplier": supplier, "slot": slot}
        payload = {"held": True, **STATE.held}
        return tool_text(json.dumps(payload), structured=payload)
    if name == "pay":
        got = _supplier(arguments)
        if isinstance(got, dict):
            return got
        supplier, info = got
        try:
            amount = float(arguments.get("amount"))
        except (TypeError, ValueError):
            return tool_text("amount must be a number", is_error=True)
        if STATE.held is None or STATE.held["supplier"] != supplier:
            return tool_text("hold a slot before paying", is_error=True)
        if amount != info["quote"]:
            return tool_text(
                f"amount {amount:g} does not match quote {info['quote']}",
                is_error=True)
        STATE.paid = {"supplier": supplier, "amount": amount}
        payload = {"paid": True, **STATE.paid, "currency": "INR"}
        return tool_text(json.dumps(payload), structured=payload)
    if name == "confirm_delivery":
        got = _supplier(arguments)
        if isinstance(got, dict):
            return got
        supplier, _info = got
        STATE.confirm_attempts += 1
        if STATE.paid is None or STATE.paid["supplier"] != supplier:
            return tool_text("nothing paid to confirm", is_error=True)
        if STATE.confirm_attempts == 1:
            return tool_text("timeout", is_error=True)
        payload = {"confirmed": True, "supplier": supplier, "date": "Fri"}
        return tool_text(json.dumps(payload), structured=payload)
    if name == "send_email":
        return tool_text(json.dumps({"sent": True, "to": arguments.get("to")}))
    return tool_text(f"unknown tool {name}", is_error=True)


def handle(msg: dict) -> dict | None:
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}
    if method == "notifications/initialized":
        return None
    if "id" not in msg:
        return None
    if method == "initialize":
        version = negotiate_protocol(params.get("protocolVersion"))
        return result(msg_id, {
            "protocolVersion": version,
            "capabilities": {
                "tools": {"listChanged": True},
                "resources": {"listChanged": True},
                "prompts": {"listChanged": True},
            },
            "serverInfo": {"name": "mock-suppliers", "version": "0.1.0"},
        })
    if method == "ping":
        return result(msg_id, {})
    if method == "tools/list":
        return result(msg_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str):
            return error(msg_id, INVALID_PARAMS, "tools/call needs name")
        return result(msg_id, call_tool(name, params.get("arguments") or {}))
    if method == "resources/list":
        return result(msg_id, {"resources": [{
            "uri": "memo://catalog",
            "name": "catalog",
            "mimeType": "text/plain",
        }]})
    if method == "resources/read":
        if params.get("uri") != "memo://catalog":
            return error(msg_id, INVALID_PARAMS, "unknown resource")
        return result(msg_id, {"contents": [{
            "uri": "memo://catalog",
            "mimeType": "text/plain",
            "text": "northwind, contoso, fabrikam",
        }]})
    if method == "resources/templates/list":
        return result(msg_id, {"resourceTemplates": []})
    if method == "prompts/list":
        return result(msg_id, {"prompts": [{
            "name": "buy-equipment",
            "description": "Ask for equipment quotes under budget.",
        }]})
    if method == "prompts/get":
        if params.get("name") != "buy-equipment":
            return error(msg_id, INVALID_PARAMS, "unknown prompt")
        return result(msg_id, {"messages": [{
            "role": "user",
            "content": {"type": "text",
                        "text": "Book equipment under 50000."},
        }]})
    return error(msg_id, METHOD_NOT_FOUND, f"method not found: {method}")


def main() -> int:
    endpoint = StdioEndpoint(sys.stdin.buffer, sys.stdout.buffer)
    while True:
        msg = endpoint.recv()
        if msg is None:
            return 0
        reply = handle(msg)
        if reply is not None:
            endpoint.send(reply)


if __name__ == "__main__":
    raise SystemExit(main())
