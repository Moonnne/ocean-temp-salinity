"""Bounded OpenAI-compatible HTTP transport. Never expose upstream error bodies."""

import json
import logging
import urllib.error
import urllib.request
from http.client import HTTPException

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


def _events(response):
    remaining = MAX_RESPONSE_BYTES
    while remaining:
        line = response.readline(remaining + 1)
        remaining -= len(line)
        if not line or remaining < 0:
            break
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            return
        if data:
            yield _parse(data)
    # A silent EOF is not a successful answer, even after valid deltas.
    raise UpstreamError(INVALID_RESPONSE)


def _request(settings, key, messages, use_tools, *, stream):
    payload = {"model": settings.model, "messages": messages}
    if use_tools:
        payload.update(tools=prompts.load().tools, tool_choice="auto")
    if stream:
        payload["stream"] = True
    request = urllib.request.Request(
        settings.base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Accept": "text/event-stream" if stream else "application/json"},
        method="POST",
    )
    request.add_unredirected_header("Authorization", f"Bearer {key}")
    started = False
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=settings.timeout_seconds) as response:
                if stream:
                    for chunk in _events(response):
                        started = True
                        yield chunk
                else:
                    data = response.read(MAX_RESPONSE_BYTES + 1)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise UpstreamError(INVALID_RESPONSE)
                    yield _parse(data)
                return
        except urllib.error.HTTPError as exc:
            exc.close()
            log.warning("Assistant upstream rejected request (HTTP %s)", exc.code)
            raise UpstreamError("Assistant service rejected the request.") from None
        except (OSError, HTTPException) as exc:
            if started or attempt:
                raise UpstreamError("Assistant service is unavailable.") from None
            log.warning("Retrying assistant request after %s", type(exc).__name__)
        except (ValueError, RecursionError):
            raise UpstreamError(INVALID_RESPONSE) from None


def complete(settings, key, messages, use_tools=True):
    body, = _request(settings, key, messages, use_tools, stream=False)
    return body


def stream_chunks(settings, key, messages, use_tools=True):
    return _request(settings, key, messages, use_tools, stream=True)
