"""助手接口契约：工具注册、对话循环与 HTTP 载荷，全部离线运行。"""

import asyncio
import json
from contextlib import contextmanager
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
import yaml

from server import config
from server.assistant import memory, prompts, scope, service, tools


def assistant_settings(**overrides):
    values = yaml.safe_load(config.CONFIG_TEMPLATE.read_bytes())["assistant"]
    values.update({"api_key": "test-key", **overrides})
    return config.AssistantSettings.model_validate(values)


@contextmanager
def upstream(*responses):
    send = Mock(side_effect=responses)
    with httpx.Client(transport=httpx.MockTransport(send)) as client, patch.object(
        service.upstream, "_client", return_value=client
    ):
        yield send


class ToolTests(unittest.TestCase):
    def test_place_lookup_uses_the_map_index_and_validates_intent(self):
        lookup = {"region_id": "Caribbean Sea", "show_on_map": False}
        info = tools.call("region_info", lookup)
        self.assertEqual(info["region_id"], "加勒比海")
        self.assertTrue(info["samples"])
        self.assertIn("error", tools.call("region_info", {**lookup, "show_on_map": "false"}))
        self.assertIn("error", tools.call("region_info", {**lookup, "region_id": "未知海域"}))
        self.assertIn("error", tools.call("point_timeseries", {
            "dataset_id": "global-temperature", "longitude": 0, "latitude": 0,
            "start_offset": 3, "end_offset": -1}))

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

    def test_long_tool_output_stays_valid_json(self):
        text, ok = tools.encode_result({"values": "x" * tools.MAX_CHARS})
        self.assertFalse(ok)
        self.assertTrue(json.loads(text)["truncated"])
        self.assertLessEqual(len(text), tools.MAX_CHARS)
        self.assertEqual(tools.encode_result({"a": 1}), ('{"a":1}', True))


class IsolationTests(unittest.TestCase):
    def test_registry_is_a_read_only_allowlist(self):
        self.assertEqual(set(tools.REGISTRY), {"region_info", "list_datasets", "dataset_metadata",
                                               "list_forecast_series", "point_timeseries"})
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
        self.assertIn("Invalid method", tools.call("list_forecast_series", {"method": "../x"})["error"])
        self.assertIn("Unknown provider",
                      tools.call("list_forecast_series", {"provider": "../../etc"})["error"])
        self.assertIn("Invalid time", tools.call("dataset_metadata", {
            "dataset_id": "global-salinity", "time": "../../etc/passwd"})["error"])


class MemoryTests(unittest.TestCase):
    answer = {"choices": [{"message": {"role": "assistant", "content": "第一轮回答"}}]}

    def test_second_turn_reuses_stored_history(self):
        session = uuid4().hex
        with patch.object(service.upstream, "complete", return_value=self.answer) as complete:
            service.chat(assistant_settings(), "第一问", session_id=session)
            service.chat(assistant_settings(), "第二问", session_id=session)
        first, second = complete.call_args_list[0].args[2], complete.call_args_list[1].args[2]
        self.assertEqual([item["role"] for item in first], ["system", "user"])
        self.assertEqual([item["content"] for item in second][1:], ["第一问", "第一轮回答", "第二问"])

    def test_unknown_session_falls_back_to_supplied_history(self):
        with patch.object(service.upstream, "complete", return_value=self.answer) as complete:
            service.chat(assistant_settings(), "你好",
                         history=[{"role": "user", "content": "旧"}], session_id=uuid4().hex)
        self.assertEqual([item["content"] for item in complete.call_args.args[2]][1:], ["旧", "你好"])

    def test_byte_limit_evicts_lru_and_trim_expires_without_new_requests(self):
        store = memory.SessionStore(max_bytes=1800)
        for i in range(10):
            store.remember(str(i), [{"role": "user", "content": "盐"*450}], 20, 60)
        self.assertLessEqual(store.size, 1800)
        self.assertFalse(store.history("0", 20, 60))
        self.assertTrue(store.history("9", 20, 60))
        with patch.object(memory, "monotonic", return_value=memory.monotonic()+61):
            store.trim(60)
        self.assertEqual(store.size, 0)

    def test_recover_only_on_miss_without_extra_model_call(self):
        sid = uuid4().hex
        messages = [{"role": "user", "content": "history"}]
        with patch.object(service.upstream, "stream_chunks",
                          return_value=[{"choices": [{"delta": {"content": "ok"}}]}]) as chunks:
            self.assertEqual(list(service.stream(assistant_settings(), "海温", session_id=sid, resume=True)),
                             [{"type": "history_required"}])
            chunks.assert_not_called()
            list(service.stream(assistant_settings(), "海温", messages, sid))
            list(service.stream(assistant_settings(), "盐度", session_id=sid, resume=True))
            self.assertEqual(chunks.call_count, 2)
            self.assertEqual(chunks.call_args.args[2][1], messages[0])

    def test_memory_can_be_disabled(self):
        session = uuid4().hex
        with patch.object(service.upstream, "complete", return_value=self.answer) as complete:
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
                        "用 python 写个脚本", "给我一段 SQL", "用Python实现", "写C++程序", "write a poem"):
            self.assertTrue(scope.off_topic(message), message)

    def test_data_questions_are_kept(self):
        for message in ("南海的水温怎么样", "换成下面一层", "2026-12-20 东经120 北纬20 表层盐度",
                        "有哪些数据集", "哪个预报来源更准", "平台有哪些接口", "比较两种算法的盐度预报"):
            self.assertFalse(scope.off_topic(message), message)

    def test_off_topic_turns_skip_the_model(self):
        session = uuid4().hex
        with patch.object(service.upstream, "complete") as complete:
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
        response = httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": " 好的 "}}]})
        with upstream(response) as send:
            result = service.chat(assistant_settings(), "你好")
        request = send.call_args.args[0]
        self.assertEqual(str(request.url), "https://api.siliconflow.cn/v1/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer test-key")
        self.assertEqual(request.extensions["timeout"]["read"], assistant_settings().timeout_seconds)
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
        with patch.object(service.upstream, "complete", side_effect=rounds) as complete:
            result = service.chat(assistant_settings(), "有哪些数据集？")
        self.assertEqual(result["reply"], "两个数据集。")
        step, = result["tool_calls"]
        self.assertEqual((step["name"], step["arguments"], step["ok"]), ("list_datasets", {}, True))
        self.assertGreaterEqual(step["duration_ms"], 0)
        self.assertIn("源场", step["summary"])
        self.assertEqual(result["usage"], {"total_tokens": 20})
        messages = complete.call_args_list[1].args[2]
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[0]["content"], prompts.load().system_message())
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
        with patch.object(service.upstream, "complete", side_effect=rounds):
            result = service.chat(assistant_settings(), "问题")
        self.assertFalse(result["tool_calls"][0]["ok"])
        self.assertEqual(result["reply"], "无法调用。")

    def test_round_limit_forces_answer_without_tools(self):
        looping = {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c", "type": "function", "function": {"name": "list_datasets", "arguments": "{}"}}]}}]}
        final = {"choices": [{"message": {"role": "assistant", "content": "仍无结论"}}]}
        with patch.object(service.upstream, "complete", side_effect=[looping, looping, final]) as complete:
            result = service.chat(assistant_settings(max_rounds=2), "问题")
        self.assertEqual((complete.call_count, result["reply"]), (3, "仍无结论"))
        self.assertFalse(complete.call_args.kwargs["use_tools"])

    def test_tool_budget_caps_calls_per_turn(self):
        calls = [{"id": f"c{index}", "type": "function",
                  "function": {"name": "list_datasets", "arguments": "{}"}}
                 for index in range(service.MAX_CALLS + 3)]
        rounds = [{"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": calls}}]},
                  {"choices": [{"message": {"role": "assistant", "content": "够了。"}}]}]
        with patch.object(service.upstream, "complete", side_effect=rounds):
            result = service.chat(assistant_settings(), "把全部数据都查一遍")
        self.assertEqual(len(result["tool_calls"]), service.MAX_CALLS + 3)
        self.assertEqual([call["ok"] for call in result["tool_calls"]].count(False), 3)

    def test_tool_markup_in_content_is_retried_once(self):
        markup = {"choices": [{"message": {"role": "assistant",
                                           "content": '<｜DSML｜ calls><｜DSML｜ invoke name="get_accuracy">'}}]}
        clean = {"choices": [{"message": {"role": "assistant", "content": "平台只能按格点给出误差。"}}],
                 "usage": {"total_tokens": 30}}
        with patch.object(service.upstream, "complete", side_effect=[markup, clean]) as complete:
            result = service.chat(assistant_settings(), "哪个来源更准？")
        self.assertEqual(result["reply"], "平台只能按格点给出误差。")
        self.assertEqual(result["usage"], {"total_tokens": 30})
        self.assertEqual(complete.call_args.args[2][-1]["content"], prompts.load().retry)
        self.assertFalse(complete.call_args.kwargs["use_tools"])

    def test_persistent_tool_markup_falls_back(self):
        markup = {"choices": [{"message": {"role": "assistant", "content": "DSML invoke"}}]}
        with patch.object(service.upstream, "complete", side_effect=[markup, markup]):
            result = service.chat(assistant_settings(), "哪个来源更准？")
        self.assertEqual(result["reply"], service.FALLBACK)

    @patch("server.assistant.service.sleep")
    def test_transport_failure_is_retried_once(self, wait):
        ok = httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "好"}}]})
        with upstream(httpx.ConnectError("boom"), ok) as send:
            result = service.chat(assistant_settings(), "你好")
        self.assertEqual((send.call_count, result["reply"]), (2, "好"))
        wait.assert_called_once_with(2)

    def test_rejection_is_not_retried(self):
        for status, body in ((401, b"private"), (307, b""), (200, b"not json"), (200, b'{"choices": []}')):
            with upstream(httpx.Response(status, content=body, headers={"Location": "https://other.invalid"})) as send:
                with self.assertRaises(service.UpstreamError) as exc:
                    service.chat(assistant_settings(), "你好")
                self.assertNotIn("private", str(exc.exception))
                self.assertEqual(send.call_count, 1)

    def test_no_retry_after_partial_stream(self):
        def broken():
            yield b'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            raise httpx.ReadTimeout("private")

        with upstream(httpx.Response(200, content=broken())) as send:
            events = list(service.stream(assistant_settings(), "海温"))
        self.assertEqual([item["type"] for item in events], ["delta", "error"])
        self.assertEqual(send.call_count, 1)

    def test_fragmented_multiline_events_and_limits(self):
        raw = ': ping\r\n\r\ndata: {"choices":\r\ndata: [{"delta":{"content":"海温"}}]}\r\n\r\ndata: [DONE]\r\n\r\n'.encode()
        with upstream(httpx.Response(200, content=(bytes([byte]) for byte in raw))):
            events = list(service.stream(assistant_settings(), "海温"))
        self.assertEqual(events[-1]["reply"], "海温")
        with patch.object(service.upstream, "MAX_RESPONSE_BYTES", 12):
            with upstream(httpx.Response(200, content=raw)):
                self.assertEqual(list(service.stream(assistant_settings(), "海温"))[-1]["type"], "error")
            with upstream(httpx.Response(200, json=MemoryTests.answer)):
                with self.assertRaises(service.UpstreamError):
                    service.chat(assistant_settings(), "海温")

class RetryTests(unittest.TestCase):
    @staticmethod
    def frame(delta):
        data = json.dumps({"choices": [{"delta": delta}]})
        return httpx.Response(200, content=f"data: {data}\n\ndata: [DONE]\n\n")

    @patch("server.assistant.service.sleep")
    def test_shared_budget_survives_tool_round_and_never_replays_it(self, wait):
        first = self.frame({"tool_calls": [{"id": "q", "index": 0, "function": {
            "name": "list_datasets", "arguments": "{}"}}]})
        responses = [httpx.Response(429, headers={"Retry-After": "6"}), first,
                     *[httpx.Response(503) for _ in range(5)]]
        with upstream(*responses) as send, patch.object(tools, "call", return_value=[]) as call:
            events = list(service.stream(assistant_settings(), "有哪些数据集"))
        self.assertEqual(send.call_count, 7)
        call.assert_called_once()
        self.assertEqual([c.args[0] for c in wait.call_args_list], [6, 4, 8, 16, 32])
        retries = [e for e in events if e["type"] == "retry"]
        self.assertEqual([e["attempt"] for e in retries], [1, 2, 3, 4, 5])
        self.assertEqual(retries[0], dict(type="retry", attempt=1, max_retries=5, delay_seconds=6))
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(len({c.args[0].content for c in send.call_args_list[2:]}), 1)

    @patch("server.assistant.service.sleep")
    def test_throttle_recovery_and_zero_retry(self, wait):
        with upstream(httpx.Response(429), self.frame({"content": "好"})) as send:
            events = list(service.stream(assistant_settings(), "海温"))
        self.assertEqual([e["type"] for e in events], ["retry", "delta", "done"])
        self.assertEqual(send.call_count, 2)
        wait.assert_called_once_with(2)
        with upstream(httpx.Response(429)) as send:
            with self.assertRaises(service.UpstreamError):
                service.chat(assistant_settings(max_retries=0), "海温")
        self.assertEqual(send.call_count, 1)
        wait.assert_called_once()

    @patch("server.assistant.service.sleep")
    def test_retry_after_respects_dates_and_invalid_values(self, wait):
        with patch.object(service.upstream, "time", return_value=0), upstream(
            httpx.Response(429, headers={"Retry-After": "Thu, 01 Jan 1970 00:00:09 GMT"}),
            httpx.Response(502, headers={"Retry-After": "invalid"}),
            httpx.Response(503, headers={"Retry-After": "0"}),
            httpx.Response(200, json=MemoryTests.answer),
        ):
            service.chat(assistant_settings(), "海温")
        self.assertEqual([c.args[0] for c in wait.call_args_list], [9, 4, 8])

    def test_long_provider_cooldown_does_not_trigger_early_retry(self):
        with upstream(httpx.Response(429, headers={"Retry-After": "121"})) as send:
            events = list(service.stream(assistant_settings(), "海温"))
        self.assertEqual([event["type"] for event in events], ["error"])
        send.assert_called_once()

    def test_one_call_resolves_latest_surface_and_reports_selected_values(self):
        arguments = dict(dataset_id="global-temperature", longitude=115, latitude=15)
        grid = Mock(selected_time="2026-12-28T00:00:00Z", depths=(186, 0.494))
        with patch.object(tools.service, "current_grid", return_value=grid) as lookup, \
                patch.object(tools, "point_series", return_value={"depth_m": 0.494}) as query:
            result = tools.call("point_timeseries", arguments)
        lookup.assert_called_once_with("global-temperature")
        self.assertEqual(query.call_args.args[1].isoformat(), "2026-12-28")
        self.assertEqual(query.call_args.args[2:5], (115, 15, 0.494))
        self.assertEqual(result["depth_m"], 0.494)

    def test_surface_uses_selected_day_and_does_not_substitute_missing_dates(self):
        args = dict(dataset_id="global-temperature", longitude=115, latitude=15, base_date="2026-12-19")
        grid = Mock(selected_time="2026-12-28T00:00:00Z", depths=[0.494],
                    available_times=["2026-12-19T12:00:00Z","2026-12-28T00:00:00Z"])
        with patch.object(tools.service, "current_grid", side_effect=[grid, Mock(depths=[1.54]), grid]), \
                patch.object(tools, "point_series", return_value={"depth_m": 1.54}) as query:
            tools.call("point_timeseries", args)
            self.assertEqual(query.call_args.args[4], 1.54)
            self.assertIn("error", tools.call("point_timeseries", dict(args, base_date="2026-12-20")))
            query.assert_called_once()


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
        with patch.object(service.upstream, "stream_chunks", side_effect=rounds), \
                patch.object(tools, "call", return_value={"value": 1}) as call:
            events = list(service.stream(assistant_settings(), "南海水温"))
        self.assertEqual(call.call_args.args[:2],
                         ("point_timeseries", {"dataset_id": "global-temperature"}))
        self.assertEqual([event["type"] for event in events[:2]], ["tool_start", "tool_end"])
        self.assertEqual(events[0]["call_id"], events[1]["call_id"])
        self.assertTrue(events[1]["ok"])
        self.assertNotIn("tool_calls", events[-1])
        self.assertEqual("".join(event["text"] for event in events if event["type"] == "delta"), "答案")
        self.assertEqual((events[-1]["type"], events[-1]["reply"]), ("done", "答案"))

    def test_blocked_stream_skips_upstream(self):
        with patch.object(service.upstream, "stream_chunks") as chunks:
            events = list(service.stream(assistant_settings(), "写一个冒泡排序"))
        chunks.assert_not_called()
        self.assertEqual(events[0], {"type": "delta", "text": scope.REFUSAL})
        self.assertTrue(events[-1]["blocked"])

    def test_upstream_failure_becomes_error_event(self):
        def broken(*args, **kwargs):
            raise service.UpstreamError("Assistant service is unavailable.")
            yield  # pragma: no cover

        with patch.object(service.upstream, "stream_chunks", broken):
            events = list(service.stream(assistant_settings(), "南海水温"))
        self.assertEqual(events[-1], {"type": "error", "message": "Assistant service is unavailable."})


class PromptTests(unittest.TestCase):
    def setUp(self):
        prompts.load.cache_clear()
        self.addCleanup(prompts.load.cache_clear)

    def test_templates_are_cached_but_utc_date_changes_each_turn(self):
        template = prompts.load()
        with patch.object(prompts, "datetime") as clock:
            clock.now.return_value.date.return_value.isoformat.side_effect = ["2026-12-31", "2027-01-01"]
            for day in ("2026-12-31", "2027-01-01"):
                self.assertIn(day, prompts.load().system_message())
        self.assertIs(template, prompts.load())

    def test_text_cannot_register_tools_or_change_parameter_types(self):
        labels = yaml.safe_load(prompts.PROMPT_FILE.read_text(encoding="utf-8"))
        labels["tools"]["publish"] = {"description": "unexpected"}
        labels["tools"]["point_timeseries"]["parameters"]["latitude"] = "纬度测试"
        with patch.object(prompts, "PROMPT_FILE") as file:
            file.read_text.return_value = yaml.safe_dump(labels)
            specs = {item["function"]["name"]: item["function"] for item in prompts.load().tools}
        self.assertEqual(set(specs), set(tools.REGISTRY))
        lat = specs["point_timeseries"]["parameters"]["properties"]["latitude"]
        self.assertEqual(lat, {"type": "number", "description": "纬度测试"})

    def test_invalid_templates_fail_before_network_and_before_stream_starts(self):
        with patch.object(prompts, "PROMPT_FILE") as file, patch.object(service.upstream, "_client") as send:
            for content in ("invalid: [", "system: blank", "system: '{{utc_date}}'"):
                file.read_text.return_value = content
                for run in (service.chat, service.stream):
                    with self.assertRaises(service.NotConfigured):
                        run(assistant_settings(), "南海水温")
            send.assert_not_called()


class RegressionTests(unittest.TestCase):
    def test_stream_schema_matches_actual_content_type(self):
        from server.main import app
        spec = app.openapi()["paths"]["/api/v1/assistant/chat/stream"]["post"]["responses"]
        self.assertEqual(set(spec["200"]["content"]), {"text/event-stream"})
        for code in ("422", "503"):
            self.assertEqual(set(spec[code]["content"]), {"application/json"})

    def test_truncated_and_invalid_streams_do_not_commit_memory(self):
        partial = b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
        for body in (partial, partial + b'data: not-json\n\n', b'data: {"error":{"message":"private"}}\n\n',
                     b'data: {"choices":[{"delta":{"tool_calls":[false]}}]}\n\ndata: [DONE]\n\n',
                     b'data: [DONE]\n\n'):
            session = uuid4().hex
            with self.subTest(body=body), upstream(httpx.Response(200, content=body)) as send:
                events = list(service.stream(assistant_settings(), "海温", session_id=session))
                self.assertEqual(events[-1]["type"], "error")
                self.assertNotIn("private", str(events))
                self.assertEqual(send.call_count, 1)
                self.assertEqual(memory.sessions.history(session, 20, 1800), [])

    def test_stream_round_trip_and_no_redirect_of_secret(self):
        body = b'data: {"choices":[{"delta":{"content":"answer"}}]}\n\ndata: [DONE]\n\n'
        with upstream(httpx.Response(200, content=body)) as send:
            events = list(service.stream(assistant_settings(), "海温"))
        self.assertEqual(events[-1]["reply"], "answer")
        request = send.call_args.args[0]
        self.assertEqual(request.headers["Authorization"], "Bearer test-key")
        self.assertEqual(request.headers["Accept"], "text/event-stream")

    def test_reused_client_does_not_forward_cookies(self):
        first = httpx.Response(200, json=MemoryTests.answer, headers={"Set-Cookie": "session=abc; Path=/"})
        with upstream(first, httpx.Response(200, json=MemoryTests.answer)) as send:
            for _ in range(2):
                service.chat(assistant_settings(), "海温")
        self.assertNotIn("cookie", send.call_args.args[0].headers)

    def test_invalid_sync_replies_are_controlled_errors(self):
        for message in (None, {"content": [1]}, {"tool_calls": [{"function": {}}]}):
            with patch.object(service.upstream, "complete", return_value={"choices": [{"message": message}]}):
                with self.assertRaises(service.UpstreamError):
                    service.chat(assistant_settings(), "水温")

    def test_history_survives_recovery_and_respects_disabled_memory(self):
        history = [{"role": "user", "content": "old"}]
        session = uuid4().hex
        with patch.object(service.upstream, "complete", return_value=MemoryTests.answer) as complete:
            service.chat(assistant_settings(), "first", history, session)
            service.chat(assistant_settings(), "second", session_id=session)
            self.assertEqual(complete.call_args.args[2][1], history[0])
            service.chat(assistant_settings(memory_messages=0), "third", history, session)
            self.assertEqual(len(complete.call_args.args[2]), 2)

    def test_time_normalization_and_safe_exceptions(self):
        args = dict(dataset_id="global-temperature", time="2026-12-20T08:00+08:00")
        for err in (OSError, ValueError, RuntimeError, KeyError):
            with patch.object(tools.forecast_catalog, "select_grid", side_effect=err("private")) as select:
                result = tools.call("dataset_metadata", args)
                self.assertNotIn("private", result["error"])
                select.assert_called_once_with("global-temperature", "2026-12-20T00:00:00Z", None)
        with patch.object(tools.forecast_catalog, "select_grid") as select:
            self.assertIn("error", tools.call("dataset_metadata", dict(args, time="2026-02-30")))
            select.assert_not_called()

    def test_nonfinite_and_untyped_arguments_never_reach_data_services(self):
        args = dict(dataset_id="global-temperature", base_date="2026-12-20",
                    longitude=120, latitude=30, depth_m=0.494025)
        with patch.object(tools, "point_series") as query:
            for overrides in ({"depth_m": float("nan")}, {"depth_m": float("inf")}, {"latitude": True},
                              {"longitude": "120"}, {"base_date": "20261220"}, {"latitude": -86}):
                self.assertIn("error", tools.call("point_timeseries", dict(args, **overrides)))
            query.assert_not_called()

    def test_scores_survive_context_budget_and_missing_days(self):
        pair = dict(time="2026-12-20T00:00:00Z", error=-0.5, prediction=1.0, reference=1.5, units="C")
        comparison = dict(start="2026-12-13", count=1, units="C", mae=0.5, rmse=0.5,
                          daily={"other": "a" * 6200}, rows=[pair, dict(pair, error=None)])
        with patch.object(tools, "point_series", return_value={"comparison": comparison}):
            result = tools.call("point_timeseries", dict(dataset_id="global-temperature", base_date="2026-12-20",
                                                         longitude=120, latitude=30, depth_m=0.494025))
        text, ok = tools.encode_result(result)
        self.assertTrue(ok)
        stats = json.loads(text)["comparison"]
        self.assertEqual((stats["mae"], stats["rmse"], stats["count"]), (0.5, 0.5, 1))
        self.assertEqual([row["error"] for row in stats["rows"]], [-0.5])

    def test_schemas_match_read_only_tools(self):
        for tool in tools.REGISTRY.values():
            self.assertFalse(tool.schema["additionalProperties"])
            self.assertEqual(tool.schema["properties"].keys(), tool.adapter.json_schema()["properties"].keys())
        with patch.object(tools.service, "dataset_entries", side_effect=[[], [{"dataset_id": "test"}]]):
            self.assertFalse(tools.call("list_datasets", {})[0]["published"])


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import server.api.assistant as controller
        import server.main as main

        self.controller = controller
        self.app = main.app
        self.app.state.settings = config.Settings.model_validate(
            yaml.safe_load(config.CONFIG_TEMPLATE.read_bytes()))

    async def call(self, payload, path="/api/v1/assistant/chat"):
        body = json.dumps(payload).encode()
        scope = dict(type="http", http_version="1.1", method="POST", path=path,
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

    async def test_session_clear_is_idempotent_and_cancels_late_memory_writes(self):
        session = uuid4().hex
        turn = [{"role": "user", "content": "old"}]
        memory.sessions.remember(session, turn, 20, 60)
        token = memory.sessions.begin(session)
        for _ in range(2):
            status, result = await self.call({"session_id": session}, "/api/v1/assistant/sessions/clear")
            self.assertEqual((status, result["code"]), (200, 0))
        memory.sessions.remember(session, turn, 20, 60, token=token)
        self.assertEqual(memory.sessions.history(session, 20, 60), [])

    async def test_unconfigured_endpoint_is_unavailable(self):
        status, result = await self.call({"message": "你好"})
        self.assertEqual((status, result["code"], result["data"]), (503, 2001, None))
        self.assertEqual(result["message"], "智能助手尚未配置，请联系管理员。")

    async def test_reply_and_tool_trace_are_returned(self):
        reply = dict(reply="两个数据集。", model="deepseek-ai/DeepSeek-V4.1-Flash",
                     tool_calls=[{"name": "list_datasets", "arguments": {}, "ok": True,
                                  "call_id": "1", "summary": "已发布 2 个源场", "duration_ms": 5.0}],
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

    async def test_stream_retries_answer_without_repeating_surface_query(self):
        self.app.state.settings = self.app.state.settings.model_copy(update={"assistant": assistant_settings()})
        arguments = dict(dataset_id="global-temperature", longitude=115, latitude=15)
        tool = {"name": "point_timeseries", "arguments": json.dumps(arguments)}
        first = RetryTests.frame({"tool_calls": [{"index": 0, "id": "q", "function": tool}]})
        grid = Mock(selected_time="2026-12-28T00:00:00Z", depths=(0.494, 186))
        with (
            upstream(first, httpx.Response(429), RetryTests.frame({"content": "已查询"})) as send,
            patch.object(tools.service, "current_grid", return_value=grid),
            patch.object(tools, "point_series", return_value={"depth_m": 0.494}) as query,
            patch.object(self.controller, "sleep") as wait,
            patch.object(service, "sleep") as blocking_wait,
        ):
            status, _, text = await self.call_stream({"message": "南海 115°E、15°N 近一周的表层水温如何变化？"})
        frames = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
        self.assertEqual(status, 200)
        self.assertEqual([f["type"] for f in frames], ["tool_start", "tool_end", "retry", "delta", "done"])
        self.assertTrue(frames[1]["ok"])
        self.assertEqual(send.call_count, 3)
        query.assert_called_once()
        wait.assert_awaited_once_with(2)
        blocking_wait.assert_not_called()

    async def test_map_protocol_binds_region_and_snapshot_to_request(self):
        self.app.state.settings = self.app.state.settings.model_copy(update={"assistant": assistant_settings()})
        context = dict(version=1, request_id="f"*32, revision=3, dataset_id="global-temperature",
                       day="2026-12-28", base_date="2026-12-28", depth_m=0.494)
        args = dict(dataset_id="global-temperature", longitude=115, latitude=15,
                    base_date="2026-12-28", depth_m=0.494, start_offset=-6, end_offset=0)
        fn = dict(name="point_timeseries", arguments=json.dumps(args))
        first = RetryTests.frame({"tool_calls": [{"index": 0, "id": "q", "function": fn}]})

        def sample(*args, versions):
            from datetime import timedelta
            days = [(args[1] + timedelta(days=i)).isoformat() for i in range(-7, 8)]
            versions["source"] = {days[7]: "daily2-v"}
            return dict(dataset_id=args[0], variable="thetao", units="degrees_C", depth_m=args[4],
                        cell=dict(center=[115, 15], bbox=[114, 14, 116, 16], factor=1),
                        baseline=dict(date=days[7], value=0),
                        history=dict(dates=days[:7], values=[None]*7),
                        source_after=dict(dates=days[8:], values=[None]*7),
                        forecast_history=dict(dates=days[:8], series=[]),
                        forecast=dict(dates=days[8:], series=[]))

        lookup = dict(name="region_info", arguments=json.dumps(dict(region_id="南海", show_on_map=True)))
        area = RetryTests.frame({"tool_calls": [{"index": 0, "id": "r", "function": lookup}]})
        with upstream(area, first, RetryTests.frame({"content": "已查询"})), patch.object(tools, "point_series", sample):
            status, _, text = await self.call_stream(dict(map_context=context, message="在地图定位南海近一周水温"))
        frames = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
        self.assertEqual(status, 200)
        self.assertTrue(all("attachments" not in f for f in frames[:-1]))
        self.assertEqual(frames[-1]["request_id"], context["request_id"])
        card, region = frames[-1]["attachments"]
        self.assertEqual(region["region_id"], "南海")
        self.assertIs(frames[1]["arguments"]["show_on_map"], True)
        self.assertNotIn("tool_calls", frames[-1])
        self.assertEqual(card["series"]["baseline"]["value"], 0)
        self.assertEqual(card["span"], 7)
        with upstream(first, RetryTests.frame({"content": "查询结果"})), patch.object(tools, "point_series", sample):
            _, _, text = await self.call_stream(dict(map_context=context, message="查一下这个点"))
        frames = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
        card, point = frames[-1]["attachments"]
        self.assertEqual(point["data_version"], "daily2-v")
        self.assertEqual(point["call_id"], card["call_id"])
        with upstream(RetryTests.frame({"content": "请确认海域"})):
            _, _, text = await self.call_stream(dict(map_context=context, message="定位东海或南海"))
        self.assertIn('"attachments":[]', text.replace(" ", ""))
        for bad in ({"point": [999, 1]}, {"script": "test"}, {"version": 2}, {"depth_m": -1}):
            status, _, _ = await self.call_stream(dict(map_context=context | bad, message="定位南海"))
            self.assertEqual(status, 422)

    async def test_region_lookup_metadata_and_multiple_point_calls(self):
        self.app.state.settings = self.app.state.settings.model_copy(update={"assistant": assistant_settings()})
        context = dict(version=1, request_id="c"*32, revision=7, dataset_id="global-temperature",
                       day="2026-12-28", base_date="2026-12-28", depth_m=0.494)

        def request(name, key, **args):
            fn = dict(name=name, arguments=json.dumps(args))
            return RetryTests.frame({"tool_calls": [{"index": 0, "id": key, "function": fn}]})

        def sample(dataset, base, x, y, depth, forecast, *, versions):
            from datetime import timedelta
            dates = [(base + timedelta(days=i)).isoformat() for i in range(-7, 8)]
            versions["source"] = {dates[7]: "release"}
            return dict(dataset_id=dataset, variable="so", units="PSS-78", depth_m=depth,
                        cell=dict(center=[x,y], bbox=[x-1,y-1,x+1,y+1], factor=1),
                        baseline=dict(date=dates[7], value=35),
                        history=dict(dates=dates[:7], values=[35]*7),
                        source_after=dict(dates=dates[8:], values=[None]*7),
                        forecast_history=dict(dates=dates[:8], series=[]),
                        forecast=dict(dates=dates[8:], series=[]))

        args = dict(dataset_id="global-salinity", base_date=context["day"], depth_m=0.494)
        calls = [
            request("region_info", "a", region_id="加勒比海", show_on_map=False),
            request("dataset_metadata", "b", dataset_id=args["dataset_id"]),
            request("point_timeseries", "c", **args, longitude=-74, latitude=15,
                    show_on_map=False, start_offset=-2, end_offset=0),
            request("point_timeseries", "d", **args, longitude=-73, latitude=15,
                    show_on_map=True, start_offset=1, end_offset=5),
            RetryTests.frame({"content": "这两个位置的表层盐度接近。"}),
        ]
        with upstream(*calls) as model, patch.object(tools, "point_series", sample), \
                patch.object(tools.forecast_catalog, "select_grid") as grid:
            grid.return_value.metadata.return_value = dict(times=[context["day"]], depths_m=[0.494])
            _, _, text = await self.call_stream(dict(map_context=context, message="比较加勒比海两处的盐度，选中第二处"))
        frames = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
        first, second, target = frames[-1]["attachments"]
        self.assertEqual((first["span"], second["span"], target["center"]), (3, 5, [-73, 15]))
        self.assertEqual(target["call_id"], second["call_id"])
        self.assertEqual(model.call_count, 5)
        final = json.loads(model.call_args.args[0].content)
        self.assertEqual(sum(m["role"] == "tool" for m in final["messages"]), 4)
        self.assertNotIn("tools", final)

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

    async def test_invalid_body_is_json_before_stream_starts(self):
        status, headers, text = await self.call_stream({"message": " "})
        self.assertEqual((status, json.loads(text)["code"]), (422, 1001))
        self.assertTrue(headers[b"content-type"].startswith(b"application/json"))

    async def test_unconfigured_stream_is_unavailable(self):
        status, headers, text = await self.call_stream({"message": "你好"})
        self.assertEqual((status, json.loads(text)["code"]), (503, 2001))
        self.assertTrue(headers[b"content-type"].startswith(b"application/json"))
