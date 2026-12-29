"""Bounded HTTP transport for the Responses API. Never expose upstream error bodies."""

import json
import logging
from email.utils import parsedate_to_datetime
from math import ceil
from time import time
from threading import Lock

import httpx

from server.assistant import responses
from server.assistant.responses import INVALID_RESPONSE, UpstreamError

log = logging.getLogger(__name__)
MAX_RESPONSE_BYTES = 1024 * 1024


class RetryableError(UpstreamError):
    """Only failures before any response fragment are eligible for replay."""

    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


def _retry_after(header):
    if not header:
        return 0
    try:
        if header.strip().isdecimal():
            return int(header)
        stamp = parsedate_to_datetime(header)
        if stamp.tzinfo is not None:
            return max(0, ceil(stamp.timestamp() - time()))
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return 0


def _parse(raw):
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict) or obj.get("error") is not None:
        raise UpstreamError(INVALID_RESPONSE)
    # Reject non-finite numbers or lone surrogates before reusing JSON in SSE.
    json.dumps(obj, allow_nan=False, ensure_ascii=False).encode("utf-8")
    return obj


_clients: dict[bool, httpx.Client] = {}
_lock = Lock()


def _client(trust_env: bool) -> httpx.Client:
    """Reuse connections without mixing direct and system-proxy traffic."""
    with _lock:
        if trust_env not in _clients:
            _clients[trust_env] = httpx.Client(
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=4),
                follow_redirects=False,
                trust_env=trust_env,
            )
        return _clients[trust_env]


def close():
    with _lock:
        for client in _clients.values():
            client.close()
        _clients.clear()


def _bounded(response):
    remaining = MAX_RESPONSE_BYTES
    try:
        for chunk in response.iter_bytes():
            remaining -= len(chunk)
            if remaining < 0:
                raise UpstreamError(INVALID_RESPONSE)
            yield chunk
    except httpx.TransportError:
        if remaining < MAX_RESPONSE_BYTES:
            raise UpstreamError("回答中断了，请重新提问。") from None
        raise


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
                if raw:
                    yield _parse(raw)


def _request(settings, url, items, *, instructions, use_tools, stream):
    payload = responses.payload(settings.model, instructions, items, stream=stream, use_tools=use_tools)
    key = settings.api_key.get_secret_value().strip()
    headers = {"Authorization": f"Bearer {key}", "Accept-Encoding": "identity",
               "Accept": "text/event-stream" if stream else "application/json"}
    try:
        client = _client(settings.trust_env)
        request = client.build_request("POST", url, json=payload, headers=headers,
                                       timeout=settings.timeout_seconds)
        # Reuse connections without sharing upstream cookies between conversations.
        request.headers.pop("cookie", None)
        response = client.send(request, stream=True)
        try:
            if not response.is_success:
                log.warning("Assistant upstream rejected request (HTTP %s)", response.status_code)
                if response.status_code in (408, 429, 500, 502, 503, 504):
                    raise RetryableError("模型服务繁忙，请稍后再试。",
                                         _retry_after(response.headers.get("Retry-After")))
                raise UpstreamError("模型服务未接受请求，请稍后再试。")
            if stream:
                yield from _events(response)
            else:
                yield _parse(b"".join(_bounded(response)))
            return
        finally:
            response.close()
    except httpx.TransportError as exc:
        log.warning("Assistant transport failed (%s)", type(exc).__name__)
        raise RetryableError("暂时无法连接模型，请稍后再试。") from None
    except (ValueError, RecursionError, httpx.HTTPError, httpx.InvalidURL):
        raise UpstreamError(INVALID_RESPONSE) from None


def complete(settings, url, items, *, instructions, use_tools):
    body, = _request(settings, url, items, instructions=instructions, use_tools=use_tools, stream=False)
    return body


def stream_chunks(settings, url, items, *, instructions, use_tools):
    return _request(settings, url, items, instructions=instructions, use_tools=use_tools, stream=True)
