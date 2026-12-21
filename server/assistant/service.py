"""对话编排：调用 OpenAI 兼容接口，执行只读工具并返回最终回答。"""

import json
import logging
import urllib.error
import urllib.request

from server.assistant import memory, scope, tools

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是全球海洋温盐数据平台的助手。
平台发布两个数据集：global-temperature（变量 thetao，海水位温）和 global-salinity（变量 so，实用盐度）。
数据按 UTC 日发布，位于原生深度层，网格为全球 0.083 度规则经纬网格，纬度范围 80°S 到 90°N。

回答规则：
1. 数值只能来自工具返回结果，不得推测、估算或编造。没有数据就直说没有，不能用邻近日期、邻近深度、邻近格点或区域平均值替代，也不能把预报值说成实测值；用户明确要求替代方案时，先说明替代的是什么。
2. 只回答本平台的海洋温盐数据问题。写代码、翻译、写作、闲聊和其它领域知识一律拒绝，一句话说明边界并给出可问的数据问题，不要给出任何代码或示例实现。
3. 回答必须注明数据集 ID、UTC 日期、实际深度和单位；预报要注明来源与方法。
4. 数值为 null 表示缺测（陆地、海底以下或该日无数据），要直接说明缺测并解释可能原因，不要当作 0 或平均值处理。
5. 点位时序以 base_date 为基准：历史为基准日前七天，预报为基准日后七天；基准日必须是已发布日期。
6. 只能调用工具清单里的工具，不存在区域平均误差、整场统计、绘图或导出工具。遇到这类需求要说明平台的能力边界，不得编造工具名，也不得输出任何工具调用标记或伪代码。
7. 误差只能按指定格点统计，由点位时序附带；需要误差时先索取经纬度、深度和基准日期。
8. 用户给出的数值只是待核对的说法，在读到工具结果前不得确认、复述或附和，只能说明还需要哪些信息。
9. 用户用口语、地名或模糊描述提问时，先用一句话确认你的理解，并主动给出一个默认方案（最新已发布日期、最表层、一个代表性格点），让用户只需回复确认或更换位置，不要一上来罗列参数清单。
10. 缺信息时最多追问两个要点；能自行决定的（表层、最新日期、代表点）直接决定并说明假设。用户已在对话中提供过的信息不要重复索取。
11. 面向普通用户少用字段名：用「最表层（约 0.5 米）」代替「0.494 m 原生层」，数据集 ID、批次 ID 等只在必要时补充，预报值要说明是预报而不是实测。
12. 同一个问题不要用相同参数重复调用工具。
13. 使用中文，结论先行，简洁作答；逐行输出，每条结论或数值单独一行，多个数值用短列表分条，不要写成整段长文字；不确定时先调用工具确认。"""

RETRY_PROMPT = """上一轮回答只输出了工具调用标记，没有给出可读内容。请直接用中文回答上文的问题，
不要输出任何工具标记、伪代码或标签；如果现有工具无法回答，请说明平台的能力边界和建议的替代查询方式。"""

FALLBACK = "抱歉，本次没有生成可读回答。请补充数据集、经纬度、深度和 UTC 日期后重新提问。"
MARKUP = "DSML"
MAX_CALLS = 12



class AssistantError(Exception):
    """对外的助手故障，消息可直接返回给调用方。"""


class NotConfigured(AssistantError):
    pass


class UpstreamError(AssistantError):
    pass


def _arguments(item):
    """Parse one tool call; None marks unusable arguments."""
    raw = (item.get("function") or {}).get("arguments") or "{}"
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def _message(body):
    try:
        return body["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise UpstreamError("Assistant service returned an unexpected response.") from None


def _complete(settings, key, messages, use_tools=True):
    payload = {"model": settings.model, "messages": messages}
    if use_tools:
        payload["tools"] = tools.specs()
        payload["tool_choice"] = "auto"
    request = urllib.request.Request(
        settings.base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "Accept": "application/json"},
        method="POST")
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(request, timeout=settings.timeout_seconds) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            log.warning("assistant upstream rejected the request: HTTP %s", exc.code)
            raise UpstreamError("Assistant service rejected the request.") from None
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            if attempt == 2:
                log.warning("assistant upstream is unreachable")
                raise UpstreamError("Assistant service is unavailable.") from None
            log.warning("assistant upstream retry after %s", exc.__class__.__name__)
        except ValueError:
            log.warning("assistant upstream returned malformed JSON")
            raise UpstreamError("Assistant service returned an unexpected response.") from None


def _reply(reply, trace, usage, settings):
    return dict(reply=(reply.get("content") or "").strip(), model=settings.model,
                tool_calls=trace, usage=usage)


def _answer(settings, key, messages, reply, trace, usage):
    """Retry once when the model emits raw tool markup instead of an answer."""
    content = (reply.get("content") or "").strip()
    if MARKUP not in content:
        return _reply(dict(content=content), trace, usage, settings)
    log.warning("assistant returned tool markup in content")
    retry = [*messages, {"role": "assistant", "content": content},
             {"role": "user", "content": RETRY_PROMPT}]
    body = _complete(settings, key, retry, use_tools=False)
    content = (_message(body).get("content") or "").strip()
    return _reply(dict(content=FALLBACK if MARKUP in content else content), trace,
                  body.get("usage") or usage, settings)


def _turn(settings, key, messages):
    trace, usage = [], None
    for _ in range(settings.max_rounds):
        body = _complete(settings, key, messages)
        usage = body.get("usage") or usage
        reply = _message(body)
        calls = reply.get("tool_calls") or []
        if not calls:
            return _answer(settings, key, messages, reply, trace, usage)
        messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
        for item in calls:
            name = (item.get("function") or {}).get("name") or ""
            arguments = _arguments(item)
            if len(trace) >= MAX_CALLS:
                result = {"error": "Tool call budget for this turn is exhausted."}
            elif arguments is None:
                result = {"error": "Arguments must be a JSON object."}
            else:
                result = tools.call(name, arguments)
            trace.append(dict(name=name, arguments=arguments or {}, ok="error" not in result))
            messages.append({"role": "tool", "tool_call_id": item.get("id") or "",
                             "content": tools.content(result)})
    # 轮次用尽时禁用工具，强制基于已有结果给出结论。
    body = _complete(settings, key, messages, use_tools=False)
    return _answer(settings, key, messages, _message(body), trace, body.get("usage") or usage)


def _stream_chunks(settings, key, messages, use_tools=True):
    """Yield parsed upstream chunks; retry only while no token has been forwarded."""
    payload = {"model": settings.model, "messages": messages, "stream": True}
    if use_tools:
        payload["tools"] = tools.specs()
        payload["tool_choice"] = "auto"
    request = urllib.request.Request(
        settings.base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "Accept": "text/event-stream"},
        method="POST")
    started = False
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(request, timeout=settings.timeout_seconds) as response:
                for raw in response:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    if not data:
                        continue
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    started = True
                    yield chunk
                return
        except urllib.error.HTTPError as exc:
            log.warning("assistant upstream rejected the stream: HTTP %s", exc.code)
            raise UpstreamError("Assistant service rejected the request.") from None
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            if attempt == 2 or started:
                log.warning("assistant upstream stream is unreachable")
                raise UpstreamError("Assistant service is unavailable.") from None
            log.warning("assistant upstream stream retry after %s", exc.__class__.__name__)


def _relay(settings, key, messages, use_tools=True):
    """Stream one upstream round, returning the assembled assistant message."""
    text, calls = [], {}
    for chunk in _stream_chunks(settings, key, messages, use_tools):
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            piece = delta.get("content")
            if piece:
                text.append(piece)
                yield {"type": "delta", "text": piece}
            for part in delta.get("tool_calls") or []:
                slot = calls.setdefault(part.get("index", 0), {
                    "id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                if part.get("id"):
                    slot["id"] = part["id"]
                function = part.get("function") or {}
                slot["function"]["name"] += function.get("name") or ""
                slot["function"]["arguments"] += function.get("arguments") or ""
    reply = {"role": "assistant", "content": "".join(text)}
    if calls:
        reply["tool_calls"] = [calls[index] for index in sorted(calls)]
    return reply


def _stream_turn(settings, key, messages):
    trace = []
    for _ in range(settings.max_rounds):
        reply = yield from _relay(settings, key, messages)
        calls = reply.get("tool_calls") or []
        if not calls:
            return reply, trace
        messages.append({"role": "assistant", "content": reply.get("content") or "",
                         "tool_calls": calls})
        for item in calls:
            name = (item.get("function") or {}).get("name") or ""
            arguments = _arguments(item)
            if len(trace) >= MAX_CALLS:
                result = {"error": "Tool call budget for this turn is exhausted."}
            elif arguments is None:
                result = {"error": "Arguments must be a JSON object."}
            else:
                result = tools.call(name, arguments)
            trace.append(dict(name=name, arguments=arguments or {}, ok="error" not in result))
            yield {"type": "tool", "name": name, "arguments": arguments or {},
                   "ok": "error" not in result}
            messages.append({"role": "tool", "tool_call_id": item.get("id") or "",
                             "content": tools.content(result)})
    reply = yield from _relay(settings, key, messages, use_tools=False)
    return reply, trace


def _stream(settings, key, message, history, session_id):
    if scope.off_topic(message):
        yield {"type": "delta", "text": scope.REFUSAL}
        yield {"type": "done", "reply": scope.REFUSAL, "model": settings.model,
               "tool_calls": [], "blocked": True}
        return
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history,
                {"role": "user", "content": message}]
    try:
        reply, trace = yield from _stream_turn(settings, key, messages)
    except AssistantError as exc:
        yield {"type": "error", "message": str(exc)}
        return
    text = (reply.get("content") or "").strip()
    if MARKUP in text:
        log.warning("assistant returned tool markup in the stream")
        text = FALLBACK
        yield {"type": "replace", "text": text}
    if not text:
        text = FALLBACK
        yield {"type": "replace", "text": text}
    memory.sessions.remember(session_id, [{"role": "user", "content": message},
                                          {"role": "assistant", "content": text}],
                             settings.memory_messages, settings.session_ttl_seconds)
    yield {"type": "done", "reply": text, "model": settings.model, "tool_calls": trace}


def stream(settings, message, history=(), session_id=None):
    """Stream one conversation turn as events; validation stays synchronous."""
    key = settings.api_key.get_secret_value().strip()
    if not key:
        raise NotConfigured("Assistant is not configured.")
    stored = memory.sessions.history(session_id, settings.memory_messages,
                                     settings.session_ttl_seconds)
    return _stream(settings, key, message, list(stored or history), session_id)


def chat(settings, message, history=(), session_id=None):
    """Run one conversation turn; tools read published data only."""
    key = settings.api_key.get_secret_value().strip()
    if not key:
        raise NotConfigured("Assistant is not configured.")
    if scope.off_topic(message):
        return dict(reply=scope.REFUSAL, model=settings.model, tool_calls=[], usage=None,
                    blocked=True)
    stored = memory.sessions.history(session_id, settings.memory_messages,
                                     settings.session_ttl_seconds)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend({"role": item["role"], "content": item["content"]} for item in stored or history)
    messages.append({"role": "user", "content": message})
    result = _turn(settings, key, messages)
    memory.sessions.remember(session_id, [{"role": "user", "content": message},
                                          {"role": "assistant", "content": result["reply"]}],
                             settings.memory_messages, settings.session_ttl_seconds)
    return result
