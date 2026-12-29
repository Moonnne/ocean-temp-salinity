"""Responses wire format shared by the JSON and SSE clients."""

from dataclasses import dataclass
import json
import re
from urllib.parse import urlsplit

import httpx

from server.assistant import prompts

INVALID_RESPONSE = "回答未能完整接收，请再试一次。"
MAX_TOOL_REQUESTS = 64  # Count rejected requests as well as executed tools.


class NotConfigured(Exception):
    """Assistant configuration errors must not prevent the map from starting."""


class UpstreamError(Exception):
    """Only fixed, client-safe messages may cross the API boundary."""


def endpoint(settings) -> httpx.URL:
    """Resolve the operation on the configured origin before attaching credentials."""
    base = settings.base_url
    path = settings.responses_path
    try:
        parts = urlsplit(base)
        root = parts.path.rstrip("/")
        if (not parts.hostname or parts.port == 0 or parts.scheme not in ("https", "http")
                or parts.username is not None or any(c in base for c in "?#\\")
                or any(ord(c) < 32 for c in base)):
            raise ValueError
        if not path:
            if root.endswith("/responses"):
                path = root
            elif not root or re.search(r"/v\d+(?:\.\d+)?$", root):
                path = root + "/responses"
            else:
                raise ValueError
        # Only plain path segments. Never resolve user-configured network references.
        if not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)+", path) or {"..", "."}.intersection(path.split("/")):
            raise ValueError
        url = httpx.URL(base)
        if not url.host or url.userinfo:
            raise ValueError
        return url.copy_with(path=path)
    except (ValueError, httpx.InvalidURL):
        raise NotConfigured("请检查智能助手的 Responses API 地址和请求路径。") from None


def payload(model, instructions, items, *, stream, use_tools):
    body = dict(model=model, instructions=instructions, input=items, store=False, stream=stream)
    if use_tools:
        body.update(tools=prompts.load().tools, tool_choice="auto")
    return body


@dataclass(frozen=True, slots=True)
class Reply:
    output: list[dict]
    calls: list[dict]
    text: str
    refused: bool
    usage: dict | None


def _string(value):
    if not isinstance(value, str) or not value.strip():
        raise UpstreamError(INVALID_RESPONSE)
    return value


def parse(body, seen: set[str]) -> Reply:
    """Only a completed response can authorize tools. Validate the entire batch first."""
    if (not isinstance(body, dict) or body.get("status") != "completed"
            or body.get("error") is not None or not isinstance(body.get("output"), list)):
        raise UpstreamError(INVALID_RESPONSE)
    calls, text, refusals = [], [], []
    for item in body["output"]:
        if not isinstance(item, dict) or item.get("status") not in (None, "completed"):
            raise UpstreamError(INVALID_RESPONSE)
        kind = item.get("type")
        if kind == "reasoning":
            continue  # Kept opaque in output for this turn's next request.
        if kind == "function_call":
            call_id = _string(item.get("call_id"))
            _string(item.get("name"))
            if (call_id in seen or len(calls) >= MAX_TOOL_REQUESTS
                    or not isinstance(item.get("arguments"), str)):
                raise UpstreamError(INVALID_RESPONSE)
            seen.add(call_id)
            calls.append(item)
            continue
        if (kind != "message" or item.get("role") != "assistant"
                or not isinstance(item.get("content"), list)):
            raise UpstreamError(INVALID_RESPONSE)
        for part in item["content"]:
            if not isinstance(part, dict):
                raise UpstreamError(INVALID_RESPONSE)
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                text.append(part["text"])
            elif part.get("type") == "refusal":
                refusals.append(_string(part.get("refusal")))
            else:
                raise UpstreamError(INVALID_RESPONSE)
    if calls and refusals:
        raise UpstreamError(INVALID_RESPONSE)
    answer = "".join(refusals or text).strip()
    if not calls and not answer:
        raise UpstreamError(INVALID_RESPONSE)
    usage = body.get("usage")
    return Reply(body["output"], calls, answer, bool(refusals), usage if isinstance(usage, dict) else None)


def relay(events, seen):
    """Forward visible text only. Arguments and reasoning never reach the browser."""
    fragments = []
    for event in events:
        kind = _string(event.get("type"))
        if kind in ("response.failed", "response.incomplete", "response.cancelled", "error"):
            raise UpstreamError(INVALID_RESPONSE)
        if kind in ("response.output_text.delta", "response.refusal.delta"):
            piece = event.get("delta")
            if not isinstance(piece, str):
                raise UpstreamError(INVALID_RESPONSE)
            if piece:
                fragments.append(piece)
                yield {"type": "delta", "text": piece}
        elif kind == "response.completed":
            reply = parse(event.get("response"), seen)
            # Clear interim commentary before the next tool round.
            visible = "" if reply.calls else reply.text
            if "".join(fragments) != visible:
                yield {"type": "replace" if fragments else "delta", "text": visible}
            return reply
    raise UpstreamError(INVALID_RESPONSE)


def arguments(item):
    try:
        value = json.loads(item["arguments"])
        if not isinstance(value, dict):
            return None
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return value
    except (ValueError, TypeError, RecursionError):
        return None
