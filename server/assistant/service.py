"""对话编排：调用 Responses API，执行只读工具并返回最终回答。"""

from contextlib import closing
from time import perf_counter, sleep

from server.assistant import memory, prompts, responses, scope, tools, upstream
from server.assistant.attachments import Exchange
from server.assistant.responses import INVALID_RESPONSE, NotConfigured, UpstreamError

MAX_CALLS = 12


def _summary(name, result, ok):
    """Only small, public summaries go to the browser, never the raw tool result."""
    if not ok:
        return "查询未完成，请检查参数或数据可用性"
    if name == "set_map_view":
        return "地图显示请求"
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


def _execute(reply, items, trace, exchange):
    # Preserve output order and opaque reasoning items for stateless follow-ups.
    items.extend(reply.output)
    for item in reply.calls:
        name = item["name"]
        arguments = responses.arguments(item)
        tool = tools.REGISTRY.get(name)
        schema = tool.schema["properties"] if tool else {}
        public = {k: v for k, v in (arguments or {}).items()
                  if k in schema and (type(v) in (float, int, bool) or isinstance(v, str) and len(v) <= 80)}
        if exchange and name in ("region_info", "point_timeseries"):
            public.setdefault("show_on_map", True)
        record = dict(call_id=str(len(trace) + 1), name=name if tool else "unknown",
                      arguments=public)
        yield {"type": "tool_start", **record}
        started = perf_counter()
        versions = {}
        if len(trace) >= MAX_CALLS:
            result = {"error": "Tool call budget for this turn is exhausted."}
        elif arguments is None:
            result = {"error": "Arguments must be a JSON object."}
        elif name == "set_map_view" and not exchange:
            result = {"error": "Map is unavailable."}
        elif (name == "set_map_view" and arguments.get("playing") is True
              and exchange.context.can_play is not True and "dataset_id" not in arguments
              and "provider" not in arguments):
            result = {"error": "At least two available frames are required to play."}
        elif (name == "set_map_view" and "provider" in arguments
              and arguments["provider"] not in exchange.context.providers):
            result = {"error": "Requested forecast button is unavailable."}
        elif (name == "set_map_view" and "dataset_id" in arguments
              and arguments["dataset_id"] not in exchange.context.datasets):
            result = {"error": "Requested layer is unavailable."}
        elif exchange and name == "point_timeseries":
            result = tools.call(name, arguments, versions=versions)
        else:
            result = tools.call(name, arguments)
        content, ok = tools.encode_result(result)
        record.update(ok=ok, duration_ms=round((perf_counter() - started) * 1000, 2),
                      summary=_summary(name, result, ok))
        if ok and exchange and name == "set_map_view":
            exchange.display.append((record["call_id"], result))
        if ok and exchange and name == "region_info":
            exchange.region(record["call_id"], result["region_id"], public["show_on_map"])
        if ok and exchange and name == "point_timeseries":
            exchange.point(record["call_id"], result, versions, arguments)
        trace.append(record)
        items.append({"type": "function_call_output", "call_id": item["call_id"], "output": content})
        yield {"type": "tool_end", **record}


def clear_session(session_id):
    memory.sessions.clear(session_id)


def _turn(settings, message, history, session_id, *, streaming, resume=False, map_context=None):
    if not settings.api_key.get_secret_value().strip():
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
    items = [*context, {"role": "user", "content": message}]
    return _run(settings, responses.endpoint(settings), prompt, items, session_id, streaming,
                context if not stored else (), token, exchange)


def _blocked(settings, streaming):
    yield {"type": "delta", "text": scope.REFUSAL}
    result = dict(type="done", reply=scope.REFUSAL, model=settings.model, blocked=True)
    if not streaming:
        result["tool_calls"] = []
    yield result


def _run(settings, url, instructions, items, session_id, streaming, restored, token, exchange):
    """Both endpoints share budgets, tool execution and a single memory commit."""
    user = items[-1]
    trace = []
    seen = set()
    retries = 0

    def request(use_tools):
        nonlocal retries
        while True:
            try:
                if streaming:
                    events = upstream.stream_chunks(settings, url, items, instructions=instructions,
                                                    use_tools=use_tools)
                    with closing(events):
                        return (yield from responses.relay(events, seen))
                body = upstream.complete(settings, url, items, instructions=instructions, use_tools=use_tools)
                return responses.parse(body, seen)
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
        reply = yield from request(use_tools)
        if not reply.calls:
            break
        if not use_tools:
            raise UpstreamError(INVALID_RESPONSE)
        yield from _execute(reply, items, trace, exchange)

    text = reply.text
    if not reply.refused and len(text) <= 4000:
        memory.sessions.remember(session_id, [user, {"role": "assistant", "content": text}],
                                 settings.memory_messages, settings.session_ttl_seconds, restored=restored, token=token)
    result = dict(type="done", reply=text, model=settings.model)
    if exchange and not reply.refused:
        result.update(exchange.finish())
    if not streaming:
        result["tool_calls"] = trace
        result["usage"] = reply.usage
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
