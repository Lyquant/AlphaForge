"""LLM client for the in-page research assistant.

Two wire formats behind one interface: the OpenAI chat-completions shape
(DeepSeek, OpenAI and anything compatible) and Anthropic's Messages API. The
assistant loop only ever sees `Reply`, so swapping a provider is configuration,
not code.

Both formats stream when a callback is supplied, and both are retried on
transient failures. A retry is only safe before the first token reached the
caller; after that the reply is returned (or raised) as-is, because replaying it
would duplicate text and tool calls.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from backend.agent import settings as agent_settings

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"
MAX_ATTEMPTS = int(os.getenv("AGENT_LLM_RETRIES", "3"))
RETRY_BASE = float(os.getenv("AGENT_LLM_RETRY_BASE", "1.5"))

DeltaHandler = Callable[[str], None]


class LLMError(RuntimeError):
    """A provider failure, or a configuration the caller must fix."""


class _Retryable(LLMError):
    def __init__(self, message: str, *, partial: bool = False):
        super().__init__(message)
        self.partial = partial


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class Reply:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)


def config(model_key: str = "") -> dict:
    """The model profile in force: the chosen one, the default, else the env."""
    return agent_settings.effective(model_key)


def configured(model_key: str = "") -> bool:
    return bool(config(model_key)["configured"])


def _normalize_usage(raw: dict | None) -> dict:
    usage = dict(raw or {})
    prompt, completion, total = agent_settings.token_split(usage)
    usage.update(
        {
            "input_tokens": prompt,
            "output_tokens": completion,
            "total_tokens": total,
        }
    )
    return usage


def _openai_messages(messages: list[dict]) -> list[dict]:
    rows: list[dict] = []
    for message in messages:
        role = message.get("role", "user")
        if role == "tool":
            rows.append(
                {
                    "role": "tool",
                    "tool_call_id": message.get("tool_call_id", ""),
                    "content": message.get("content", ""),
                }
            )
            continue
        row: dict[str, Any] = {"role": role, "content": message.get("content", "")}
        if role == "assistant" and message.get("tool_calls"):
            row["tool_calls"] = [
                {
                    "id": call["id"],
                    "type": "function",
                    "function": {
                        "name": call["name"],
                        "arguments": json.dumps(call.get("arguments") or {}),
                    },
                }
                for call in message["tool_calls"]
            ]
            if not row["content"]:
                row["content"] = None
        rows.append(row)
    return rows


def _anthropic_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    """Split the canonical history into (system, alternating messages)."""
    system_parts: list[str] = []
    rows: list[dict] = []
    for message in messages:
        role = message.get("role", "user")
        if role == "system":
            system_parts.append(str(message.get("content", "")))
            continue
        if role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": message.get("tool_call_id", ""),
                "content": str(message.get("content", "")),
            }
            # Consecutive tool results belong to one user turn.
            if rows and rows[-1]["role"] == "user" and isinstance(rows[-1]["content"], list):
                rows[-1]["content"].append(block)
            else:
                rows.append({"role": "user", "content": [block]})
            continue
        content: list[dict] = []
        text = str(message.get("content", "") or "")
        if text:
            content.append({"type": "text", "text": text})
        if role == "assistant":
            for call in message.get("tool_calls") or []:
                content.append(
                    {
                        "type": "tool_use",
                        "id": call["id"],
                        "name": call["name"],
                        "input": call.get("arguments") or {},
                    }
                )
        if not content:
            content = [{"type": "text", "text": " "}]
        rows.append({"role": role, "content": content})
    return "\n\n".join(system_parts), rows


def _system_blocks(system: str) -> list[dict]:
    """Anthropic prompt caching: the large, stable prompt is marked ephemeral."""
    if not system:
        return []
    block: dict[str, Any] = {"type": "text", "text": system}
    if agent_settings.prompt_cache_enabled():
        block["cache_control"] = {"type": "ephemeral"}
    return [block]


def _retry_delay(attempt: int, response: httpx.Response | None = None) -> float:
    if response is not None:
        raw = response.headers.get("retry-after", "")
        try:
            return float(min(30.0, max(0.0, float(raw))))
        except ValueError:
            pass
    delay = min(20.0, RETRY_BASE * (2 ** max(0, attempt - 1))) + random.uniform(0, 0.4)
    return float(delay)


def _status_error(response: httpx.Response) -> _Retryable | LLMError:
    body = response.text[:400].replace("\n", " ")
    message = f"provider returned {response.status_code}: {body}"
    if response.status_code == 429 or response.status_code >= 500:
        return _Retryable(message)
    return LLMError(message)


def _post_json(url: str, headers: dict, payload: dict, timeout: float) -> dict:
    last: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            last = _Retryable(f"{type(exc).__name__}: {exc}")
            if attempt >= MAX_ATTEMPTS:
                raise last from exc
            time.sleep(_retry_delay(attempt))
            continue
        if response.status_code >= 400:
            error = _status_error(response)
            if isinstance(error, _Retryable) and attempt < MAX_ATTEMPTS:
                last = error
                time.sleep(_retry_delay(attempt, response))
                continue
            raise error
        try:
            data = response.json()
        except ValueError as exc:  # noqa: BLE001 - a non-JSON 200 is a provider bug
            raise LLMError("provider returned a non-JSON body") from exc
        if not isinstance(data, dict):
            raise LLMError("provider returned an unexpected body")
        return data
    raise last or LLMError("provider request failed")


def _stream_lines(
    url: str,
    headers: dict,
    payload: dict,
    timeout: float,
    consume: Callable[[str, str, bool], None],
) -> bool:
    """POST an SSE request and hand (event, data, first) to ``consume``.

    Returns False when the request failed before any byte arrived, so the
    caller may retry with the non-streaming path.
    """
    started = False
    last: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with (
                httpx.Client(timeout=timeout) as client,
                client.stream("POST", url, headers=headers, json=payload) as response,
            ):
                if response.status_code >= 400:
                    response.read()
                    error = _status_error(response)
                    if isinstance(error, _Retryable) and attempt < MAX_ATTEMPTS:
                        last = error
                        time.sleep(_retry_delay(attempt, response))
                        continue
                    raise error
                event = ""
                for line in response.iter_lines():
                    if line == "":
                        event = ""
                        continue
                    if line.startswith("event:"):
                        event = line[6:].strip()
                        continue
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        continue
                    first = not started
                    started = True
                    consume(event, data, first)
            return started
        except _Retryable as exc:
            if started:
                raise _Retryable(str(exc), partial=True) from exc
            last = exc
            if attempt >= MAX_ATTEMPTS:
                raise
            time.sleep(_retry_delay(attempt))
        except httpx.HTTPError as exc:
            if started:
                raise _Retryable(f"{type(exc).__name__}: {exc}", partial=True) from exc
            last = _Retryable(f"{type(exc).__name__}: {exc}")
            if attempt >= MAX_ATTEMPTS:
                raise last from exc
            time.sleep(_retry_delay(attempt))
    if isinstance(last, _Retryable):
        raise last
    return False


def _parse_tool_arguments(raw: Any) -> dict:
    try:
        value = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return {"_raw": raw}
    return value if isinstance(value, dict) else {"value": value}


def _chat_openai(
    settings: dict,
    messages: list[dict],
    tools: list[dict],
    on_delta: DeltaHandler | None,
    reasoning: str = "",
) -> Reply:
    payload: dict[str, Any] = {
        "model": settings["model"],
        "messages": _openai_messages(messages),
        "max_tokens": settings["max_tokens"],
    }
    if settings.get("temperature") is not None:
        payload["temperature"] = float(settings["temperature"])
    if reasoning:
        payload["reasoning_effort"] = reasoning
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    url = f"{settings['base_url']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings['api_key']}",
        "Content-Type": "application/json",
    }

    if on_delta:
        content_parts: list[str] = []
        pending_calls: dict[int, dict] = {}
        usage: dict = {}

        def consume(_event: str, data: str, _first: bool) -> None:
            try:
                chunk = json.loads(data)
            except ValueError:
                return
            if chunk.get("usage"):
                usage.update(chunk["usage"])
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                text = delta.get("content")
                if text:
                    content_parts.append(str(text))
                    on_delta(str(text))
                for item in delta.get("tool_calls") or []:
                    index = int(item.get("index") or 0)
                    entry = pending_calls.setdefault(
                        index, {"id": "", "name": "", "arguments": ""}
                    )
                    if item.get("id"):
                        entry["id"] = str(item["id"])
                    function = item.get("function") or {}
                    if function.get("name"):
                        entry["name"] += str(function["name"])
                    if function.get("arguments"):
                        entry["arguments"] += str(function["arguments"])

        payload["stream"] = True
        streamed = False
        # Some OpenAI-compatible gateways reject stream_options. Retry the
        # stream without it before giving up on streaming entirely.
        for with_usage in (True, False):
            if with_usage:
                payload["stream_options"] = {"include_usage": True}
            else:
                payload.pop("stream_options", None)
            try:
                streamed = _stream_lines(
                    url, headers, payload, settings["timeout"], consume
                )
                break
            except _Retryable as exc:
                if exc.partial:
                    raise
                streamed = False
                break
            except LLMError:
                streamed = False
                if not with_usage:
                    break
                continue
        if streamed:
            tool_calls = [
                ToolCall(
                    id=entry["id"] or f"call_{index}",
                    name=entry["name"],
                    arguments=_parse_tool_arguments(entry["arguments"] or "{}"),
                )
                for index, entry in sorted(pending_calls.items())
            ]
            return Reply(
                content="".join(content_parts),
                tool_calls=tool_calls,
                usage=_normalize_usage(usage),
            )
        payload.pop("stream", None)
        payload.pop("stream_options", None)

    data = _post_json(url, headers, payload, settings["timeout"])
    choices = data.get("choices") or []
    if not choices:
        raise LLMError("provider returned no choices")
    message = choices[0].get("message") or {}
    calls: list[ToolCall] = []
    for item in message.get("tool_calls") or []:
        function = item.get("function") or {}
        calls.append(
            ToolCall(
                id=str(item.get("id") or f"call_{len(calls)}"),
                name=str(function.get("name") or ""),
                arguments=_parse_tool_arguments(function.get("arguments") or "{}"),
            )
        )
    return Reply(
        content=str(message.get("content") or ""),
        tool_calls=calls,
        usage=_normalize_usage(data.get("usage") or {}),
    )


THINKING_BUDGETS = {"low": 2048, "medium": 8192, "high": 16000}


def _chat_anthropic(
    settings: dict,
    messages: list[dict],
    tools: list[dict],
    on_delta: DeltaHandler | None,
    reasoning: str = "",
) -> Reply:
    system, rows = _anthropic_messages(messages)
    payload: dict[str, Any] = {
        "model": settings["model"],
        "max_tokens": settings["max_tokens"],
        "messages": rows,
    }
    thinking = False
    if reasoning:
        budget = THINKING_BUDGETS.get(reasoning, 0)
        if budget:
            # Thinking tokens count as output, and the budget must leave room
            # for the answer itself. Temperature is fixed while thinking is on.
            payload["max_tokens"] = max(int(settings["max_tokens"]), budget + 1024)
            payload["thinking"] = {"type": "enabled", "budget_tokens": budget}
            thinking = True
    if settings.get("temperature") is not None and not thinking:
        payload["temperature"] = float(settings["temperature"])
    blocks = _system_blocks(system)
    if blocks:
        payload["system"] = blocks
    if tools:
        payload["tools"] = [
            {
                "name": tool["function"]["name"],
                "description": tool["function"].get("description", ""),
                "input_schema": tool["function"].get("parameters") or {"type": "object"},
            }
            for tool in tools
        ]
    url = f"{settings['base_url']}/v1/messages"
    headers = {
        "x-api-key": settings["api_key"],
        "anthropic-version": ANTHROPIC_VERSION,
        "Content-Type": "application/json",
    }

    if on_delta:
        stream_text: list[str] = []
        tool_blocks: dict[int, dict] = {}
        usage: dict = {}

        def consume(event: str, data: str, _first: bool) -> None:
            try:
                chunk = json.loads(data)
            except ValueError:
                return
            kind = chunk.get("type") or event
            if kind == "message_start":
                usage.update((chunk.get("message") or {}).get("usage") or {})
            elif kind == "content_block_start":
                index = int(chunk.get("index") or 0)
                block = chunk.get("content_block") or {}
                if block.get("type") == "tool_use":
                    tool_blocks[index] = {
                        "id": str(block.get("id") or f"toolu_{index}"),
                        "name": str(block.get("name") or ""),
                        "json": "",
                    }
            elif kind == "content_block_delta":
                index = int(chunk.get("index") or 0)
                delta = chunk.get("delta") or {}
                if delta.get("type") == "text_delta":
                    text = str(delta.get("text") or "")
                    if text:
                        stream_text.append(text)
                        on_delta(text)
                elif delta.get("type") == "input_json_delta":
                    entry = tool_blocks.setdefault(
                        index, {"id": f"toolu_{index}", "name": "", "json": ""}
                    )
                    entry["json"] += str(delta.get("partial_json") or "")
            elif kind == "message_delta":
                usage.update(chunk.get("usage") or {})

        payload["stream"] = True
        try:
            streamed = _stream_lines(url, headers, payload, settings["timeout"], consume)
        except _Retryable as exc:
            if exc.partial:
                raise
            streamed = False
        if streamed:
            stream_calls = [
                ToolCall(
                    id=entry["id"],
                    name=entry["name"],
                    arguments=_parse_tool_arguments(entry["json"] or "{}"),
                )
                for _index, entry in sorted(tool_blocks.items())
            ]
            return Reply(
                content="\n".join(part for part in stream_text if part),
                tool_calls=stream_calls,
                usage=_normalize_usage(usage),
            )
        payload.pop("stream", None)

    data = _post_json(url, headers, payload, settings["timeout"])
    text_parts: list[str] = []
    calls: list[ToolCall] = []
    for block in data.get("content") or []:
        if block.get("type") == "text":
            text_parts.append(str(block.get("text") or ""))
        elif block.get("type") == "tool_use":
            calls.append(
                ToolCall(
                    id=str(block.get("id") or f"toolu_{len(calls)}"),
                    name=str(block.get("name") or ""),
                    arguments=block.get("input") if isinstance(block.get("input"), dict) else {},
                )
            )
    return Reply(
        content="\n".join(part for part in text_parts if part),
        tool_calls=calls,
        usage=_normalize_usage(data.get("usage") or {}),
    )


def chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    *,
    profile: dict | None = None,
    model: str = "",
    temperature: float | None = None,
    on_delta: DeltaHandler | None = None,
    reasoning: str = "",
) -> Reply:
    """One completion turn. Raises `LLMError` when the provider is unusable."""
    settings = dict(profile or config())
    if model:
        settings["model"] = model
    if temperature is not None:
        settings["temperature"] = temperature
    if not settings["configured"]:
        raise LLMError("no LLM API key is configured for the assistant")
    effort = str(reasoning or settings.get("reasoning_effort") or "").strip().lower()
    if effort not in ("", "low", "medium", "high"):
        effort = ""
    tool_specs = tools or []
    anthropic = settings.get("protocol") == "anthropic" or agent_settings.protocol_of(
        settings["provider"]
    ) == "anthropic"

    def run(level: str) -> Reply:
        if anthropic:
            return _chat_anthropic(settings, messages, tool_specs, on_delta, level)
        return _chat_openai(settings, messages, tool_specs, on_delta, level)

    try:
        return run(effort)
    except _Retryable as exc:
        # A partial stream must not be replayed; it would duplicate the text.
        if exc.partial or not effort:
            raise
        return run("")
    except LLMError:
        # Plenty of OpenAI-compatible gateways reject `reasoning_effort`, and
        # not every Anthropic model accepts extended thinking: retry plainly.
        if not effort:
            raise
        return run("")


__all__ = ["LLMError", "Reply", "ToolCall", "chat", "config", "configured"]
