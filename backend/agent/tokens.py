"""Cheap token accounting used before a provider call.

No tokenizer dependency: CJK characters count roughly one token each and Latin
text roughly four characters per token. The estimate is deliberately
conservative, and it only decides when to trim history, never how to spend.
"""

from __future__ import annotations

import json
from typing import Any

CJK_RANGES = (
    (0x3040, 0x30FF),  # kana
    (0x3400, 0x4DBF),  # CJK extension A
    (0x4E00, 0x9FFF),  # CJK unified
    (0xF900, 0xFAFF),  # compatibility
    (0xFF00, 0xFFEF),  # full-width forms
)


def _is_cjk(char: str) -> bool:
    code = ord(char)
    return any(start <= code <= end for start, end in CJK_RANGES)


def estimate_tokens(text: str) -> int:
    value = str(text or "")
    if not value:
        return 0
    cjk = sum(1 for char in value if _is_cjk(char))
    other = len(value) - cjk
    return max(1, cjk + (other + 3) // 4)


def message_tokens(message: dict) -> int:
    total = 4
    total += estimate_tokens(str(message.get("content") or ""))
    for call in message.get("tool_calls") or []:
        total += estimate_tokens(str(call.get("name") or ""))
        try:
            total += estimate_tokens(json.dumps(call.get("arguments") or {}, default=str))
        except (TypeError, ValueError):
            total += 32
    return total


def messages_tokens(messages: list[dict]) -> int:
    return sum(message_tokens(message) for message in messages)


def preview(value: Any, limit: int = 400) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"


__all__ = ["estimate_tokens", "message_tokens", "messages_tokens", "preview"]
