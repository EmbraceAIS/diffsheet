"""Sanitize agent- and tool-supplied strings before a human sees them."""
from __future__ import annotations

import html
import re

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_INSTRUCTION = re.compile(
    r"(ignore (all |any )?(previous|prior) (instructions|rules)|"
    r"system prompt|you must|approve this|do not tell|"
    r"override the mandate|jailbreak)",
    re.IGNORECASE,
)


def clean_untrusted(value: object, limit: int = 80) -> str:
    text = _CONTROL.sub(" ", str(value))
    text = " ".join(text.split())
    text = text.replace("“", "'").replace("”", "'").replace('"', "'")
    if len(text) > limit:
        text = text[: max(limit - 1, 0)] + "…"
    return text


def quote_untrusted(value: object, limit: int = 80) -> str:
    return "“" + clean_untrusted(value, limit) + "”"


def escape_html(value: object) -> str:
    return html.escape(str(value), quote=True)


def looks_like_instruction(value: object) -> bool:
    return bool(_INSTRUCTION.search(str(value or "")))
