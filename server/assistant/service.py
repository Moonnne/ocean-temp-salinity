"""对话编排：调用 OpenAI 兼容接口，执行只读工具并返回最终回答。"""

import json
from time import perf_counter, sleep

from server.assistant import memory, prompts, scope, tools, upstream
from server.assistant.attachments import Exchange
from server.assistant.upstream import INVALID_RESPONSE, UpstreamError

FALLBACK = "这次没能整理出完整的回答，请再试一次。"
MARKUP = "DSML"
MAX_CALLS = 12
MAX_TOOL_REQUESTS = 64  # Bound rejected calls as well as executed ones.


class NotConfigured(Exception):
    """The assistant key or required prompt text is unavailable."""


def _arguments(item):
    raw = item["function"].get("arguments") or "{}"
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            return None
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return value
    except (ValueError, TypeError, RecursionError):
        return None


def _validate_reply(reply):
    if not isinstance(reply, dict) or not isinstance(reply.get("content") or "", str):
        raise UpstreamError(INVALID_RESPONSE)
    calls = reply.get("tool_calls") or []
    if not isinstance(calls, list):
        raise UpstreamError(INVALID_RESPONSE)
    if len(calls) > MAX_TOOL_REQUESTS:
        raise UpstreamError(INVALID_RESPONSE)
    for item in calls:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            raise UpstreamError(INVALID_RESPONSE)
        fn = item.get("function")
        if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn["name"]:
            raise UpstreamError(INVALID_RESPONSE)
    return reply


def _message(body):
    try:
        choice = body["choices"][0]
        if choice.get("finish_reason") in ("length", "content_filter"):
            raise UpstreamError(INVALID_RESPONSE)
        return _validate_reply(choice["message"])
    except (KeyError, IndexError, TypeError, AttributeError):
        raise UpstreamError(INVALID_RESPONSE) from None


def _relay(settings, key, messages, use_tools):
    """Merge indexed function fragments from the one requested completion."""
    text, calls = [], {}
    received = False
    for chunk in upstream.stream_chunks(settings, key, messages, use_tools):
        choices = chunk.get("choices")
        if choices == [] and "usage" in chunk:
            continue
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise UpstreamError(INVALID_RESPONSE)
        choice = choices[0]
        delta = choice.get("delta")
        if not isinstance(delta, dict) or choice.get("finish_reason") in ("length", "content_filter"):
            raise UpstreamError(INVALID_RESPONSE)
        received = True
        piece = delta.get("content")
        if piece:
            if not isinstance(piece, str):
                raise UpstreamError(INVALID_RESPONSE)
            text.append(piece)
            yield {"type": "delta", "text": piece}
        parts = delta.get("tool_calls") or []
        if not isinstance(parts, list):
            raise UpstreamError(INVALID_RESPONSE)
        for part in parts:
            if not isinstance(part, dict):
                raise UpstreamError(INVALID_RESPONSE)
            index = part.get("index", 0)
            fn = part.get("function") or {}
            if type(index) is not int or index < 0 or not isinstance(fn, dict):
                raise UpstreamError(INVALID_RESPONSE)
            slot = calls.setdefault(index, {"id": "", "type": "function",
                                            "function": {"name": "", "arguments": ""}})
            if part.get("id"):
                slot["id"] = part["id"]
            for field in ("name", "arguments"):
                fragment = fn.get(field) or ""
                if not isinstance(fragment, str):
                    raise UpstreamError(INVALID_RESPONSE)
                slot["function"][field] += fragment
    if not received:
        raise UpstreamError(INVALID_RESPONSE)
    reply = {"role": "assistant", "content": "".join(text)}
    if calls:
        reply["tool_calls"] = [calls[index] for index in sorted(calls)]
    return _validate_reply(reply)


def _summary(name, result, ok):
    """Only small, public summaries go to the browser, never the raw tool result."""
    if not ok:
        return "查询未完成，请检查参数或数据可用性"
    if name == "region_info":
        return result["region_id"]
    if name == "list_datasets":
        return f"已发布 {sum(bool(row.get('published')) for row in result)} 个源场"
    if name == "list_forecast_series":
        return f"找到 {len(result)} 条预报序列"
    if name == "dataset_metadata":
        return f"{len(result['times'])} 个时次 · {len(result['depths_m'])} 个深度层"
    if name == "point_timeseries" and "baseline" in result:
        values = [*result["history"]["values"], result["baseline"]["value"],
                  *result["source_after"]["values"]]
        sources = {s["forecast_id"] for k in ("forecast_history", "forecast") for s in result[k]["series"]}
        return f"源场 {sum(v is not None for v in values)} 天 · {len(sources)} 条预报序列"
    return "查询完成"


def _execute(reply, messages, trace, exchange):
    calls = reply["tool_calls"]
    messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
    for item in calls:
        name = item["function"]["name"]
        arguments = _arguments(item)
        tool = tools.REGISTRY.get(name)
        schema = tool.schema["properties"] if tool else {}
        public = {k: v for k, v in (arguments or {}).items()
                  if k in schema and (type(v) in (float, int, bool) or isinstance(v, str) and len(v) <= 80)}
        record = dict(call_id=str(len(trace) + 1), name=name if tool else "unknown",
                      arguments=public)
        yield {"type": "tool_start", **record}
        started = perf_counter()
        versions = {}
        if len(trace) >= MAX_CALLS:
            result = {"error": "Tool call budget for this turn is exhausted."}
        elif arguments is None:
            result = {"error": "Arguments must be a JSON object."}
        elif exchange and name == "point_timeseries":
            result = tools.call(name, arguments, versions=versions)
        else:
            result = tools.call(name, arguments)
        content, ok = tools.encode_result(result)
        record.update(ok=ok, duration_ms=round((perf_counter() - started) * 1000, 2),
                      summary=_summary(name, result, ok))
        if ok and exchange and name == "region_info":
            exchange.region(record["call_id"], result["region_id"], arguments["show_on_map"])
        if ok and exchange and name == "point_timeseries":
            exchange.point(record["call_id"], result, versions, arguments)
        trace.append(record)
        messages.append({"role": "tool", "tool_call_id": item["id"], "content": content})
        yield {"type": "tool_end", **record}


def clear_session(session_id):
    memory.sessions.clear(session_id)


def _turn(settings, message, history, session_id, *, streaming, resume=False, map_context=None):
    key = settings.api_key.get_secret_value().strip()
    if not key:
        raise NotConfigured("智能助手尚未配置，请联系管理员。")
    if scope.off_topic(message):
        return _blocked(settings, streaming)
    token = memory.sessions.begin(session_id) if session_id and settings.memory_messages else None
    stored = memory.sessions.history(session_id, settings.memory_messages, settings.session_ttl_seconds)
    if resume and settings.memory_messages and not stored and not history:
        return iter([{"type": "history_required"}])
    context = stored or (list(history)[-settings.memory_messages:] if settings.memory_messages else [])
    try:
        exchange = Exchange(map_context, message) if map_context else None
        prompt = prompts.load().system_message()
        if exchange:
            prompt += "\n" + prompts.load().map_context + "\n" + exchange.prompt()
    except prompts.PromptError as exc:
        raise NotConfigured(str(exc)) from None
    messages = [{"role": "system", "content": prompt}, *context,
                {"role": "user", "content": message}]
    return _run(settings, key, messages, session_id, streaming, context if not stored else (), token, exchange)


def _blocked(settings, streaming):
    yield {"type": "delta", "text": scope.REFUSAL}
    result = dict(type="done", reply=scope.REFUSAL, model=settings.model, blocked=True)
    if not streaming:
        result["tool_calls"] = []
    yield result


def _run(settings, key, messages, session_id, streaming, restored, token, exchange):
    """Both endpoints share the same budgets, tool execution and memory commit."""
    user = messages[-1]
    trace, usage = [], None
    retries = 0

    def request(context, use_tools):
        nonlocal retries, usage
        while True:
            try:
                if streaming:
                    return (yield from _relay(settings, key, context, use_tools))
                body = upstream.complete(settings, key, context, use_tools=use_tools)
                usage = body.get("usage") or usage
                return _message(body)
            except upstream.RetryableError as exc:
                # Never shorten a provider cooldown or wait indefinitely on an invalid response.
                if retries >= settings.max_retries or exc.retry_after > 120:
                    raise UpstreamError("模型暂时不可用，请稍后再试。") from None
                retries += 1
                delay = max(2 ** retries, exc.retry_after)
                yield dict(type="retry", attempt=retries, max_retries=settings.max_retries,
                           delay_seconds=delay)

    for index in range(settings.max_rounds + 1):
        use_tools = index < settings.max_rounds and len(trace) < MAX_CALLS
        reply = yield from request(messages, use_tools)
        if not reply.get("tool_calls"):
            break
        if not use_tools:
            raise UpstreamError(INVALID_RESPONSE)
        yield from _execute(reply, messages, trace, exchange)

    text = (reply.get("content") or "").strip()
    if MARKUP in text and not streaming:
        retry = [*messages, {"role": "assistant", "content": text},
                 {"role": "user", "content": prompts.load().retry}]
        corrected = yield from request(retry, False)
        text = (corrected.get("content") or "").strip()
    if not text or MARKUP in text:
        text = FALLBACK
        yield {"type": "replace", "text": text}
    elif len(text) <= 4000:
        memory.sessions.remember(session_id, [user, {"role": "assistant", "content": text}],
                                 settings.memory_messages, settings.session_ttl_seconds, restored=restored, token=token)
    result = dict(type="done", reply=text, model=settings.model)
    if exchange and text != FALLBACK:
        result.update(exchange.finish())
    if not streaming:
        result["tool_calls"] = trace
        result["usage"] = usage if isinstance(usage, dict) else None
    yield result


def _stream(events, defer_wait):
    try:
        for event in events:
            yield event
            if event["type"] == "retry" and not defer_wait:
                sleep(event["delay_seconds"])
    except UpstreamError as exc:
        yield {"type": "error", "message": str(exc)}


def stream(settings, message, history=(), session_id=None, *, resume=False, defer_wait=False, map_context=None):
    """The HTTP event consumer defers retry waits to the cancellable async response."""
    return _stream(_turn(settings, message, history, session_id, streaming=True, resume=resume,
                         map_context=map_context), defer_wait)


def chat(settings, message, history=(), session_id=None):
    for event in _turn(settings, message, history, session_id, streaming=False):
        if event["type"] == "retry":
            sleep(event["delay_seconds"])
        elif event["type"] == "done":
            event.pop("type")
            event.setdefault("usage", None)
            return event
    raise UpstreamError(INVALID_RESPONSE)
