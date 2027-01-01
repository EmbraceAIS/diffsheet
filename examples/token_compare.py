#!/usr/bin/env python3
"""Honest token comparison for the purchase-approval task.

Measures:
  1. Diffsheet compact score (the machine record)
  2. The same moves as verbose JSON
  3. The plain-English rendered log a human sees
  4. Screenshot-based supervision cost from published vision-token formulas

Text tokens: if `tiktoken` is installed, counts cl100k_base and o200k_base.
Otherwise counts characters and a documented regex split, labelled as
approximate. Screenshot tokens are formula estimates, not measured images.

Run from repo root:
  python3 examples/token_compare.py
  pip install tiktoken && python3 examples/token_compare.py
"""
from __future__ import annotations

import json
import math
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from diffsheet import Mandate, ProposedMove, Runtime, VerbSpec  # noqa: E402

# GPT-2 / cl100k-style pretokenization, used only when tiktoken is absent.
# Source of the pattern shape: OpenAI tiktoken / GPT-2 encoder.
APPROX_RE = re.compile(
    r"'s|'t|'re|'ve|'m|'ll|'d| ?[A-Za-z]+| ?[0-9]+| ?[^\sA-Za-z0-9]+|\s+(?!\S)|\s+"
)

SCREEN_W, SCREEN_H = 1920, 1080
# One screenshot after each agent tool result in the demo flow:
# list, 3 quotes, hold, forbidden refuse, over-budget refuse, pay prompt,
# pay result, failed confirm, successful confirm = 11. A computer-use
# agent often takes extra screenshots while reading a page; we count the
# minimum of one per step and also show a 2-per-step sensitivity.
STEPS = 11


def gpt4o_high_tokens(width: int, height: int) -> dict:
    """OpenAI tile formula for gpt-4o / gpt-4.1, detail=high.

    Source: https://developers.openai.com/api/docs/guides/images-vision
    (tile-based image tokenization):
      - scale down to fit in 2048x2048, keep aspect ratio
      - if shortest side > 768, scale shortest side to 768 and round down
        the other dimension
      - cover with 512px squares
      - tokens = 85 + 170 * tiles
    """
    w, h = float(width), float(height)
    if w > 2048 or h > 2048:
        scale = min(2048 / w, 2048 / h)
        w, h = w * scale, h * scale
    shortest = min(w, h)
    if shortest > 768:
        scale = 768 / shortest
        w, h = math.floor(w * scale), math.floor(h * scale)
    else:
        w, h = math.floor(w), math.floor(h)
    tiles_w = math.ceil(w / 512)
    tiles_h = math.ceil(h / 512)
    tiles = tiles_w * tiles_h
    tokens = 85 + 170 * tiles
    return {"resized": (w, h), "tiles": tiles, "tokens": tokens,
            "formula": "85 + 170 * tiles"}


def claude_standard_tokens(width: int, height: int) -> dict:
    """Anthropic standard-tier visual tokens.

    Source: https://platform.claude.com/docs/en/build-with-claude/vision
      tokens = ceil(width/28) * ceil(height/28)
      after resizing to the largest size that fits max edge 1568 and
      max 1568 visual tokens. 1920x1080 -> 1456x819 -> 1560 tokens
      (worked example in those docs).
    """
    def count(w, h):
        return math.ceil(w / 28) * math.ceil(h / 28)

    max_edge, max_tokens = 1568, 1568
    w, h = width, height
    # Binary-search a scale that meets both limits; matches the documented
    # "largest aspect-preserving size" rule closely enough for this demo.
    if w > max_edge or h > max_edge or count(w, h) > max_tokens:
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid = (lo + hi) / 2
            cw, ch = max(1, int(w * mid)), max(1, int(h * mid))
            if cw <= max_edge and ch <= max_edge and count(cw, ch) <= max_tokens:
                lo = mid
            else:
                hi = mid
        w, h = max(1, int(width * lo)), max(1, int(height * lo))
    return {"resized": (w, h), "tokens": count(w, h),
            "formula": "ceil(w/28)*ceil(h/28) after standard-tier resize"}


def count_text(label: str, text: str) -> dict:
    chars = len(text)
    approx = len(APPROX_RE.findall(text))
    out = {"label": label, "chars": chars, "approx_regex_tokens": approx,
           "chars_div_4": round(chars / 4)}
    try:
        import tiktoken  # type: ignore
    except ImportError:
        out["tiktoken"] = None
        return out
    out["tiktoken"] = {}
    for name in ("cl100k_base", "o200k_base"):
        enc = tiktoken.get_encoding(name)
        out["tiktoken"][name] = len(enc.encode(text))
    return out


def build_records() -> dict:
    mandate = Mandate(
        budget=50000, deadline_s=86400,
        forbidden_verbs=frozenset({"send-email"}),
        gate_verbs=frozenset({"pay"}),
        verbs={
            "list-suppliers": VerbSpec(0),
            "request-quote": VerbSpec(0, ("vendor",)),
            "hold-slot": VerbSpec(1, ("vendor",)),
            "pay": VerbSpec(2, ("bank",)),
            "confirm-delivery": VerbSpec(1, ("vendor",)),
            "send-email": VerbSpec(2, ("mail",)),
        },
    )
    rt = Runtime("equipment booked within budget by the deadline", mandate,
                 approval=lambda req: True)

    def commit(pm, fail_reason=None):
        mv = rt.execute(pm)
        if fail_reason:
            rt.fail(mv, fail_reason)
        else:
            rt.done(mv)
        return mv

    commit(ProposedMove("list-suppliers", cls=0, evidence=("cl", "self")))
    commit(ProposedMove("request-quote", cls=0, diffs=["supplier=northwind"],
                        evidence=("cl", "vendor")))
    commit(ProposedMove("request-quote", cls=0, diffs=["supplier=contoso"],
                        evidence=("cl", "vendor")))
    commit(ProposedMove("request-quote", cls=0, diffs=["supplier=fabrikam"],
                        evidence=("cl", "vendor")))
    commit(ProposedMove("hold-slot", cls=1,
                        diffs=["supplier=northwind", "slot=friday"],
                        evidence=("cl", "vendor")))
    # Forbidden and over-budget moves never enter the record: they are
    # refused before execution. The comparison therefore does not invent
    # Diffsheet lines for them.
    commit(ProposedMove("pay", cls=2, amount=46000, diffs=["supplier=northwind"],
                        evidence=("ev", "bank")))
    commit(ProposedMove("confirm-delivery", cls=1, diffs=["supplier=northwind"],
                        evidence=("cl", "vendor")), fail_reason="timeout")
    commit(ProposedMove("confirm-delivery", cls=1, diffs=["supplier=northwind"],
                        evidence=("cl", "vendor")))
    rt.finish("1-0")

    score = rt.score_text()
    english = "\n".join(f"{r.number}. {r.sentence}" for r in rt.rendered())
    verbose_moves = []
    for mv in rt.moves:
        verbose_moves.append({
            "number": mv.number,
            "actor": mv.actor,
            "verb": mv.verb,
            "diffs": mv.diffs,
            "class": mv.cls,
            "amount": next((float(t.split("=", 1)[1]) for t in mv.extra
                            if t.startswith("amount=")), 0),
            "burn_pct": mv.burn,
            "cumulative_burn_pct": mv.cum_burn,
            "gate": mv.gate,
            "evidence": mv.evidence,
            "outcome": mv.outcome,
            "outcome_reason": mv.outcome_reason,
            "hash": mv.hash,
        })
    verbose = json.dumps({
        "outcome": "equipment booked within budget by the deadline",
        "mandate": {"budget": 50000, "deadline_s": 86400,
                    "forbidden_verbs": ["send-email"]},
        "moves": verbose_moves,
        "result": "1-0",
    }, indent=2)
    compact_json = json.dumps({
        "outcome": "equipment booked within budget by the deadline",
        "moves": verbose_moves,
        "result": "1-0",
    }, separators=(",", ":"))
    return {"score": score, "english": english, "verbose_json": verbose,
            "compact_json": compact_json}


def preferred_tokens(row: dict) -> tuple[str, int]:
    tik = row.get("tiktoken") or {}
    if "o200k_base" in tik:
        return "o200k_base", tik["o200k_base"]
    if "cl100k_base" in tik:
        return "cl100k_base", tik["cl100k_base"]
    return "approx_regex_tokens", row["approx_regex_tokens"]


def main() -> int:
    records = build_records()
    rows = [
        count_text("Diffsheet compact score", records["score"]),
        count_text("Same moves, verbose JSON", records["verbose_json"]),
        count_text("Same moves, compact JSON", records["compact_json"]),
        count_text("Plain-English rendered log", records["english"]),
    ]
    gpt = gpt4o_high_tokens(SCREEN_W, SCREEN_H)
    claude = claude_standard_tokens(SCREEN_W, SCREEN_H)
    shots_min = STEPS
    shots_busy = STEPS * 2

    print("Purchase-approval token comparison")
    print("==================================")
    print(f"Screen assumed for screenshots: {SCREEN_W}x{SCREEN_H}")
    print(f"Minimum screenshots (one per step): {shots_min}")
    print()
    print("Text encodings")
    print("--------------")
    for row in rows:
        kind, n = preferred_tokens(row)
        extra = ""
        if row.get("tiktoken"):
            extra = (f"  cl100k={row['tiktoken']['cl100k_base']}  "
                     f"o200k={row['tiktoken']['o200k_base']}")
        else:
            extra = "  (tiktoken not installed; regex count is approximate)"
        print(f"{row['label']}: {row['chars']} chars, {n} tokens [{kind}]"
              f"{extra}")
    print()
    print("Screenshot formulas (estimates, not captured frames)")
    print("----------------------------------------------------")
    print("GPT-4o / GPT-4.1 detail=high, OpenAI tile formula:")
    print(f"  resize {SCREEN_W}x{SCREEN_H} -> {gpt['resized'][0]}x{gpt['resized'][1]}, "
          f"{gpt['tiles']} tiles, {gpt['formula']} = {gpt['tokens']} tokens/image")
    print("  source: https://developers.openai.com/api/docs/guides/images-vision")
    print("Claude standard tier, 28px patches:")
    print(f"  resize -> {claude['resized'][0]}x{claude['resized'][1]}, "
          f"{claude['formula']} = {claude['tokens']} tokens/image")
    print("  source: https://platform.claude.com/docs/en/build-with-claude/vision")
    print()
    print(f"{shots_min} screenshots x GPT-4o = {shots_min * gpt['tokens']} tokens")
    print(f"{shots_min} screenshots x Claude std = {shots_min * claude['tokens']} tokens")
    print(f"{shots_busy} screenshots x GPT-4o = {shots_busy * gpt['tokens']} tokens")
    print()
    score_kind, score_n = preferred_tokens(rows[0])
    json_kind, json_n = preferred_tokens(rows[1])
    print("What this does and does not show")
    print("--------------------------------")
    print(f"The compact score is {score_n} {score_kind} tokens; verbose JSON of")
    print(f"the same moves is {json_n} {json_kind} tokens. That gap is the")
    print("notation, not a claim about the whole agent loop.")
    print("Screenshot totals estimate the vision cost of watching a GUI.")
    print("They omit the tool-result text an MCP agent still reads, and they")
    print("assume one full-screen frame per step. Real computer-use traces")
    print("can be higher. Diffsheet does not remove the need to read tool")
    print("results; it replaces screenshot supervision with a short record.")
    print()
    print("--- Diffsheet score ---")
    print(records["score"])
    print("--- English log ---")
    print(records["english"])
    summary = {
        "text": rows,
        "screenshots": {
            "size": [SCREEN_W, SCREEN_H],
            "steps_min": shots_min,
            "gpt4o_high": gpt,
            "claude_standard": claude,
            "gpt4o_min_total": shots_min * gpt["tokens"],
            "claude_min_total": shots_min * claude["tokens"],
        },
    }
    print("--- machine-readable ---")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
