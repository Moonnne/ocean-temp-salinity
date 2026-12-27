"""Bounded OpenAI-compatible HTTP transport. Never expose upstream error bodies."""

import json
import logging
from threading import Lock

import httpx

from server.assistant import prompts

log = logging.getLogger(__name__)
MAX_RESPONSE_BYTES = 1024 * 1024
INVALID_RESPONSE = "Assistant service returned an unexpected response."


class UpstreamError(Exception):
    """Only fixed, client-safe messages may cross the API boundary."""


def _parse(raw):
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict) or "error" in obj:
        raise UpstreamError(INVALID_RESPONSE)
    # Reject non-finite numbers or lone surrogates before reusing JSON in SSE.
    json.dumps(obj, allow_nan=False, ensure_ascii=False).encode("utf-8")
    return obj


_pool: httpx.Client | None = None
_lock = Lock()


def _client() -> httpx.Client:
    """Lazily shared by synchronous chat requests and the SSE thread pool."""
    global _pool
    with _lock:
        if _pool is None:
            _pool = httpx.Client(
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=4),
                follow_redirects=False,
            )
        return _pool


def close():
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None


def _bounded(response):
    remaining = MAX_RESPONSE_BYTES
    for chunk in response.iter_bytes():
        remaining -= len(chunk)
        if remaining < 0:
            raise UpstreamError(INVALID_RESPONSE)
        yield chunk


def _events(response):
    # The upstream byte limit also bounds unterminated lines. Decode only complete events.
    pending = bytearray()
    data = []
    for chunk in _bounded(response):
        parts = chunk.split(b"\n")
        pending.extend(parts[0])
        for part in parts[1:]:
            line = bytes(pending).removesuffix(b"\r")
            pending = bytearray(part)
            if line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))
            elif not line and data:
                raw = b"\n".join(data).strip()
                data.clear()
                if raw == b"[DONE]":
                    return
                if raw:
                    yield _parse(raw)
    # A silent EOF must never commit a partial answer to session memory.
    raise UpstreamError(INVALID_RESPONSE)


def _request(settings, key, messages, use_tools, *, stream):
    payload = {"model": settings.model, "messages": messages}
    if use_tools:
        payload.update(tools=prompts.load().tools, tool_choice="auto")
    if stream:
        payload["stream"] = True
    headers = {"Authorization": f"Bearer {key}", "Accept-Encoding": "identity",
               "Accept": "text/event-stream" if stream else "application/json"}
    url = settings.base_url.rstrip("/") + "/chat/completions"
    started = False
    for attempt in range(2):
        try:
            client = _client()
            request = client.build_request("POST", url, json=payload, headers=headers,
                                           timeout=settings.timeout_seconds)
            # Reuse connections without sharing upstream cookies between conversations.
            request.headers.pop("cookie", None)
            response = client.send(request, stream=True)
            try:
                if not response.is_success:
                    log.warning("Assistant upstream rejected request (HTTP %s)", response.status_code)
                    raise UpstreamError("Assistant service rejected the request.")
                if stream:
                    for chunk in _events(response):
                        started = True
                        yield chunk
                else:
                    yield _parse(b"".join(_bounded(response)))
                return
            finally:
                response.close()
        except httpx.TransportError as exc:
            if started or attempt:
                raise UpstreamError("Assistant service is unavailable.") from None
            log.warning("Retrying assistant request after %s", type(exc).__name__)
        except (ValueError, RecursionError, httpx.HTTPError, httpx.InvalidURL):
            raise UpstreamError(INVALID_RESPONSE) from None


def complete(settings, key, messages, use_tools=True):
    body, = _request(settings, key, messages, use_tools, stream=False)
    return body


def stream_chunks(settings, key, messages, use_tools=True):
    return _request(settings, key, messages, use_tools, stream=True)
