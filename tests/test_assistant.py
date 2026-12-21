"""助手接口契约：工具注册、对话循环与 HTTP 载荷，全部离线运行。"""

import asyncio
import json
import unittest
import urllib.error
from unittest.mock import patch
from uuid import uuid4

import yaml

from server import config
from server.assistant import memory, scope, service, tools


def assistant_settings(**overrides):
    values = yaml.safe_load(config.CONFIG_TEMPLATE.read_bytes())["assistant"]
    values.update({"api_key": "test-key", **overrides})
    return config.AssistantSettings.model_validate(values)


class Response:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


class ToolTests(unittest.TestCase):
    def test_failures_are_reported_to_the_model(self):
        self.assertEqual(tools.call("missing", {}), {"error": "Unknown tool: missing"})
        self.assertEqual(tools.call("list_datasets", "x"), {"error": "Arguments must be a JSON object."})
        self.assertEqual(tools.call("dataset_metadata", {"dataset_id": "nope"}),
                         {"error": "Unknown dataset: 'nope'"})
        self.assertIn("outside the grid", tools.call("point_timeseries", {
            "dataset_id": "global-salinity", "base_date": "2026-12-20",
            "longitude": 200.0, "latitude": 0.0, "depth_m": 0.0})["error"])

    def test_listed_datasets_match_registration(self):
        listed = {item["dataset_id"] for item in tools.call("list_datasets", {})}
        self.assertEqual(listed, {"global-salinity", "global-temperature"})

    def test_long_tool_output_is_truncated(self):
        text = tools.content({"values": "x" * tools.MAX_CHARS})
        self.assertTrue(text.endswith("…(truncated)"))
        self.assertLessEqual(len(text), tools.MAX_CHARS + len("…(truncated)"))
        self.assertTrue(tools.content({"a": 1}).startswith('{"a"'))


class IsolationTests(unittest.TestCase):
    def test_registry_is_a_read_only_allowlist(self):
        self.assertEqual(set(tools.HANDLERS), {"list_datasets", "dataset_metadata",
                                               "list_forecast_batches", "point_timeseries"})
        for name in ("upload", "sync", "preprocess", "publish", "run_once", "expire_forecasts",
                     "database", "config", "__import__", "eval"):
            self.assertEqual(tools.call(name, {}), {"error": f"Unknown tool: {name}"})

    def test_arguments_outside_the_schema_are_rejected(self):
        self.assertEqual(tools.call("list_datasets", {"path": "/etc/passwd"}),
                         {"error": "Unsupported argument: path"})
        self.assertEqual(tools.call("dataset_metadata", {"dataset_id": "global-salinity", "api_key": "x"}),
                         {"error": "Unsupported argument: api_key"})

    def test_identifiers_cannot_carry_paths(self):
        for value in ("../../etc/passwd", "a/b", "fc 1", "-rf"):
            self.assertIn("Invalid forecast_id", tools.call("dataset_metadata", {
                "dataset_id": "global-salinity", "forecast_id": value})["error"])
        self.assertIn("Invalid method", tools.call("list_forecast_batches", {"method": "../x"})["error"])
        self.assertIn("Unknown provider",
                      tools.call("list_forecast_batches", {"provider": "../../etc"})["error"])
        self.assertIn("Invalid time", tools.call("dataset_metadata", {
            "dataset_id": "global-salinity", "time": "../../etc/passwd"})["error"])


class MemoryTests(unittest.TestCase):
    answer = {"choices": [{"message": {"role": "assistant", "content": "第一轮回答"}}]}

    def test_second_turn_reuses_stored_history(self):
        session = uuid4().hex
        with patch.object(service, "_complete", return_value=self.answer) as complete:
            service.chat(assistant_settings(), "第一问", session_id=session)
            service.chat(assistant_settings(), "第二问", session_id=session)
        first, second = complete.call_args_list[0].args[2], complete.call_args_list[1].args[2]
        self.assertEqual([item["role"] for item in first], ["system", "user"])
        self.assertEqual([item["content"] for item in second][1:], ["第一问", "第一轮回答", "第二问"])

    def test_unknown_session_falls_back_to_supplied_history(self):
        with patch.object(service, "_complete", return_value=self.answer) as complete:
            service.chat(assistant_settings(), "你好",
                         history=[{"role": "user", "content": "旧"}], session_id=uuid4().hex)
        self.assertEqual([item["content"] for item in complete.call_args.args[2]][1:], ["旧", "你好"])

    def test_memory_can_be_disabled(self):
        session = uuid4().hex
        with patch.object(service, "_complete", return_value=self.answer) as complete:
            for message in ("第一问", "第二问"):
                service.chat(assistant_settings(memory_messages=0), message, session_id=session)
        self.assertEqual([item["role"] for item in complete.call_args.args[2]], ["system", "user"])

    def test_session_is_dropped_after_ttl(self):
        session = uuid4().hex
        memory.sessions.remember(session, [{"role": "user", "content": "旧"}], 20, 1800)
        self.assertEqual(memory.sessions.history(session, 20, 1800), [{"role": "user", "content": "旧"}])
        with patch.object(memory, "monotonic", return_value=memory.monotonic() + 3600):
            self.assertEqual(memory.sessions.history(session, 20, 1800), [])

    def test_stored_turns_are_capped(self):
        session = uuid4().hex
        for index in range(15):
            memory.sessions.remember(session, [{"role": "user", "content": str(index)}], 4, 1800)
        self.assertEqual([item["content"] for item in memory.sessions.history(session, 4, 1800)],
                         ["11", "12", "13", "14"])


class ScopeTests(unittest.TestCase):
    def test_off_topic_requests_are_detected(self):
        for message in ("写一个冒泡排序", "帮我翻译这段话", "推荐一部电影", "今天天气怎么样",
                        "用 python 写个脚本", "给我一段 SQL"):
            self.assertTrue(scope.off_topic(message), message)

    def test_data_questions_are_kept(self):
        for message in ("南海的水温怎么样", "换成下面一层", "2026-12-20 东经120 北纬20 表层盐度",
                        "有哪些数据集", "哪个预报来源更准", "平台有哪些接口"):
            self.assertFalse(scope.off_topic(message), message)

    def test_off_topic_turns_skip_the_model(self):
        session = uuid4().hex
        with patch.object(service, "_complete") as complete:
            result = service.chat(assistant_settings(), "写一个冒泡排序", session_id=session)
        complete.assert_not_called()
        self.assertEqual(result, dict(reply=scope.REFUSAL, model=assistant_settings().model,
                                      tool_calls=[], usage=None, blocked=True))
        self.assertEqual(memory.sessions.history(session, 20, 1800), [])


class ChatTests(unittest.TestCase):
    def test_missing_key_is_not_configured(self):
        with self.assertRaises(service.NotConfigured):
            service.chat(assistant_settings(api_key=""), "你好")

    def test_request_uses_configured_endpoint_and_bearer_key(self):
        seen = {}

        def fake(request, timeout):
            seen.update(url=request.full_url, timeout=timeout, headers=dict(request.header_items()))
            return Response(json.dumps({"choices": [{"message": {"role": "assistant", "content": " 好的 "}}]}).encode())

        with patch.object(service.urllib.request, "urlopen", side_effect=fake):
            result = service.chat(assistant_settings(), "你好")
        self.assertEqual(seen["url"], "https://api.siliconflow.cn/v1/chat/completions")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(seen["timeout"], assistant_settings().timeout_seconds)
        self.assertEqual(result["reply"], "好的")
        self.assertEqual((result["model"], result["tool_calls"]), ("deepseek-ai/DeepSeek-V4.1-Flash", []))

    def test_tool_round_then_answer(self):
        rounds = [
            {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call_1", "type": "function",
                 "function": {"name": "list_datasets", "arguments": "{}"}}]}}],
             "usage": {"total_tokens": 10}},
            {"choices": [{"message": {"role": "assistant", "content": "两个数据集。"}}],
             "usage": {"total_tokens": 20}},
        ]
        with patch.object(service, "_complete", side_effect=rounds) as complete:
            result = service.chat(assistant_settings(), "有哪些数据集？")
        self.assertEqual(result["reply"], "两个数据集。")
        self.assertEqual(result["tool_calls"], [{"name": "list_datasets", "arguments": {}, "ok": True}])
        self.assertEqual(result["usage"], {"total_tokens": 20})
        messages = complete.call_args_list[1].args[2]
        self.assertEqual(messages[0], {"role": "system", "content": service.SYSTEM_PROMPT})
        self.assertEqual(messages[-1]["role"], "tool")
        self.assertEqual(messages[-1]["tool_call_id"], "call_1")
        self.assertEqual(json.loads(messages[-1]["content"])[0]["variable"], "so")

    def test_invalid_arguments_do_not_stop_the_turn(self):
        rounds = [
            {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "bad", "type": "function",
                 "function": {"name": "list_datasets", "arguments": "not-json"}}]}}]},
            {"choices": [{"message": {"role": "assistant", "content": "无法调用。"}}]},
        ]
        with patch.object(service, "_complete", side_effect=rounds):
            result = service.chat(assistant_settings(), "问题")
        self.assertEqual(result["tool_calls"], [{"name": "list_datasets", "arguments": {}, "ok": False}])
        self.assertEqual(result["reply"], "无法调用。")

    def test_round_limit_forces_answer_without_tools(self):
        looping = {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c", "type": "function", "function": {"name": "list_datasets", "arguments": "{}"}}]}}]}
        final = {"choices": [{"message": {"role": "assistant", "content": "仍无结论"}}]}
        with patch.object(service, "_complete", side_effect=[looping, looping, final]) as complete:
            result = service.chat(assistant_settings(max_rounds=2), "问题")
        self.assertEqual((complete.call_count, result["reply"]), (3, "仍无结论"))
        self.assertFalse(complete.call_args.kwargs["use_tools"])

    def test_tool_budget_caps_calls_per_turn(self):
        calls = [{"id": f"c{index}", "type": "function",
                  "function": {"name": "list_datasets", "arguments": "{}"}}
                 for index in range(service.MAX_CALLS + 3)]
        rounds = [{"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": calls}}]},
                  {"choices": [{"message": {"role": "assistant", "content": "够了。"}}]}]
        with patch.object(service, "_complete", side_effect=rounds):
            result = service.chat(assistant_settings(), "把全部数据都查一遍")
        self.assertEqual(len(result["tool_calls"]), service.MAX_CALLS + 3)
        self.assertEqual([call["ok"] for call in result["tool_calls"]].count(False), 3)

    def test_tool_markup_in_content_is_retried_once(self):
        markup = {"choices": [{"message": {"role": "assistant",
                                           "content": '<｜DSML｜ calls><｜DSML｜ invoke name="get_accuracy">'}}]}
        clean = {"choices": [{"message": {"role": "assistant", "content": "平台只能按格点给出误差。"}}],
                 "usage": {"total_tokens": 30}}
        with patch.object(service, "_complete", side_effect=[markup, clean]) as complete:
            result = service.chat(assistant_settings(), "哪个来源更准？")
        self.assertEqual(result["reply"], "平台只能按格点给出误差。")
        self.assertEqual(result["usage"], {"total_tokens": 30})
        self.assertFalse(complete.call_args.kwargs["use_tools"])

    def test_persistent_tool_markup_falls_back(self):
        markup = {"choices": [{"message": {"role": "assistant", "content": "DSML invoke"}}]}
        with patch.object(service, "_complete", side_effect=[markup, markup]):
            result = service.chat(assistant_settings(), "哪个来源更准？")
        self.assertEqual(result["reply"], service.FALLBACK)

    def test_transport_failure_is_retried_once(self):
        ok = Response(json.dumps({"choices": [{"message": {"role": "assistant", "content": "好"}}]}).encode())
        with patch.object(service.urllib.request, "urlopen",
                          side_effect=[urllib.error.URLError("boom"), ok]) as urlopen:
            result = service.chat(assistant_settings(), "你好")
        self.assertEqual((urlopen.call_count, result["reply"]), (2, "好"))

    def test_rejection_is_not_retried(self):
        rejected = urllib.error.HTTPError("https://api.siliconflow.cn/v1/chat/completions", 401,
                                          "Unauthorized", {}, None)
        with patch.object(service.urllib.request, "urlopen", side_effect=rejected) as urlopen:
            with self.assertRaises(service.UpstreamError):
                service.chat(assistant_settings(), "你好")
        self.assertEqual(urlopen.call_count, 1)
        with patch.object(service.urllib.request, "urlopen", return_value=Response(b"not json")):
            with self.assertRaises(service.UpstreamError):
                service.chat(assistant_settings(), "你好")
        with patch.object(service.urllib.request, "urlopen", return_value=Response(b'{"choices": []}')):
            with self.assertRaises(service.UpstreamError):
                service.chat(assistant_settings(), "你好")


class StreamTests(unittest.TestCase):
    def test_fragmented_tool_calls_are_merged(self):
        rounds = [
            iter([{"choices": [{"delta": {"tool_calls": [{
                "index": 0, "id": "call_1",
                "function": {"name": "point_times", "arguments": '{"dataset_id": '}}]}}]},
                  {"choices": [{"delta": {"tool_calls": [{
                      "index": 0, "function": {"name": "eries",
                                               "arguments": '"global-temperature"}'}}]}}]}]),
            iter([{"choices": [{"delta": {"content": "答"}}]},
                  {"choices": [{"delta": {"content": "案"}}]}]),
        ]
        with patch.object(service, "_stream_chunks", side_effect=rounds), \
                patch.object(tools, "call", return_value={"value": 1}) as call:
            events = list(service.stream(assistant_settings(), "南海水温"))
        self.assertEqual(call.call_args.args[:2],
                         ("point_timeseries", {"dataset_id": "global-temperature"}))
        self.assertIn({"type": "tool", "name": "point_timeseries", "ok": True,
                       "arguments": {"dataset_id": "global-temperature"}}, events)
        self.assertEqual("".join(event["text"] for event in events if event["type"] == "delta"), "答案")
        self.assertEqual((events[-1]["type"], events[-1]["reply"]), ("done", "答案"))

    def test_blocked_stream_skips_upstream(self):
        with patch.object(service, "_stream_chunks") as chunks:
            events = list(service.stream(assistant_settings(), "写一个冒泡排序"))
        chunks.assert_not_called()
        self.assertEqual(events[0], {"type": "delta", "text": scope.REFUSAL})
        self.assertTrue(events[-1]["blocked"])

    def test_upstream_failure_becomes_error_event(self):
        def broken(*args, **kwargs):
            raise service.UpstreamError("Assistant service is unavailable.")
            yield  # pragma: no cover

        with patch.object(service, "_stream_chunks", broken):
            events = list(service.stream(assistant_settings(), "南海水温"))
        self.assertEqual(events[-1], {"type": "error", "message": "Assistant service is unavailable."})


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import server.api.assistant as controller
        import server.main as main

        self.controller = controller
        self.app = main.app
        self.app.state.settings = config.Settings.model_validate(
            yaml.safe_load(config.CONFIG_TEMPLATE.read_bytes()))

    async def call(self, payload):
        body = json.dumps(payload).encode()
        scope = dict(type="http", http_version="1.1", method="POST", path="/api/v1/assistant/chat",
                     query_string=b"", scheme="http", server=("localhost", 80),
                     headers=[(b"content-type", b"application/json"),
                              (b"content-length", str(len(body)).encode())])
        chunks = iter([body])
        messages = []

        async def receive():
            chunk = next(chunks, None)
            if chunk is None:
                await asyncio.Event().wait()
            return dict(type="http.request", body=chunk, more_body=False)

        async def send(message):
            messages.append(message)

        await self.app(scope, receive, send)
        return messages[0]["status"], json.loads(b"".join(m.get("body", b"") for m in messages))

    async def test_unconfigured_endpoint_is_unavailable(self):
        status, result = await self.call({"message": "你好"})
        self.assertEqual((status, result["code"], result["data"]), (503, 2001, None))
        self.assertEqual(result["message"], "Assistant is not configured.")

    async def test_reply_and_tool_trace_are_returned(self):
        reply = dict(reply="两个数据集。", model="deepseek-ai/DeepSeek-V4.1-Flash",
                     tool_calls=[{"name": "list_datasets", "arguments": {}, "ok": True}],
                     usage={"total_tokens": 20})
        with patch.object(self.controller.assistant, "chat", return_value=reply) as chat:
            status, result = await self.call({"message": " 有哪些数据集？ ",
                                              "history": [{"role": "user", "content": "你好"}]})
        session_id = chat.call_args.args[3]
        self.assertRegex(session_id, r"^[0-9a-f]{32}$")
        self.assertEqual((status, result["code"]), (200, 0))
        self.assertEqual(result["data"], {**reply, "session_id": session_id})
        self.assertEqual(chat.call_args.args[1:3], ("有哪些数据集？", [{"role": "user", "content": "你好"}]))

    async def test_blocked_reply_is_returned_in_band(self):
        reply = dict(reply=scope.REFUSAL, model="deepseek-ai/DeepSeek-V4.1-Flash",
                     tool_calls=[], blocked=True)
        with patch.object(self.controller.assistant, "chat", return_value=reply):
            status, result = await self.call({"message": "写一个冒泡排序"})
        self.assertEqual((status, result["code"], result["data"]["blocked"]), (200, 0, True))
        self.assertEqual(result["data"]["tool_calls"], [])

    async def test_client_session_id_is_reused(self):
        reply = dict(reply="好的。", model="deepseek-ai/DeepSeek-V4.1-Flash", tool_calls=[])
        session_id = "0123456789abcdef0123456789abcdef"
        with patch.object(self.controller.assistant, "chat", return_value=reply) as chat:
            status, result = await self.call({"message": "继续", "session_id": session_id})
        self.assertEqual((status, result["data"]["session_id"]), (200, session_id))
        self.assertEqual(chat.call_args.args[3], session_id)
        status, result = await self.call({"message": "继续", "session_id": "not-hex"})
        self.assertEqual((status, result["code"]), (422, 1001))

    async def test_unknown_fields_and_blank_message_are_rejected(self):
        for payload in ({"message": "你好", "extra": 1}, {"message": "   "}, {}):
            with self.subTest(payload=payload):
                status, result = await self.call(payload)
                self.assertEqual((status, result["code"], result["data"]), (422, 1001, None))

    async def test_upstream_failure_maps_to_503(self):
        with patch.object(self.controller.assistant, "chat",
                          side_effect=service.UpstreamError("Assistant service is unavailable.")):
            status, result = await self.call({"message": "你好"})
        self.assertEqual((status, result["code"]), (503, 2001))
        self.assertEqual(result["message"], "Assistant service is unavailable.")

    async def call_stream(self, payload):
        body = json.dumps(payload).encode()
        scope = dict(type="http", http_version="1.1", method="POST",
                     path="/api/v1/assistant/chat/stream", query_string=b"", scheme="http",
                     server=("localhost", 80),
                     headers=[(b"content-type", b"application/json"),
                              (b"content-length", str(len(body)).encode())])
        chunks = iter([body])
        messages = []

        async def receive():
            chunk = next(chunks, None)
            if chunk is None:
                await asyncio.Event().wait()
            return dict(type="http.request", body=chunk, more_body=False)

        async def send(message):
            messages.append(message)

        await self.app(scope, receive, send)
        head = messages[0]
        text = b"".join(m.get("body", b"") for m in messages
                        if m["type"] == "http.response.body").decode()
        return head["status"], dict(head["headers"]), text

    async def test_stream_endpoint_emits_sse_frames(self):
        events = [{"type": "delta", "text": "答"},
                  {"type": "done", "reply": "答案", "model": "m", "tool_calls": []}]
        with patch.object(self.controller.assistant, "stream", return_value=iter(events)) as stream:
            status, headers, text = await self.call_stream({"message": "南海水温"})
        session_id = stream.call_args.args[3]
        frames = [json.loads(line[5:].strip()) for line in text.splitlines()
                  if line.startswith("data:")]
        self.assertEqual(status, 200)
        self.assertEqual(headers[b"content-type"], b"text/event-stream; charset=utf-8")
        self.assertEqual([frame["type"] for frame in frames], ["delta", "done"])
        self.assertEqual(frames[-1], {**events[-1], "session_id": session_id})

    async def test_unconfigured_stream_is_unavailable(self):
        status, headers, text = await self.call_stream({"message": "你好"})
        self.assertEqual((status, json.loads(text)["code"]), (503, 2001))
        self.assertTrue(headers[b"content-type"].startswith(b"application/json"))
