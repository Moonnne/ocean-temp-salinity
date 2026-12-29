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


def function_call(key, name="list_datasets", arguments="{}"):
    return dict(type="function_call", id="fc_" + key, call_id=key, name=name, arguments=arguments)


def completed(*items, usage=None):
    output = [dict(type="message", role="assistant", content=[dict(type="output_text", text=item)])
              if isinstance(item, str) else item for item in items]
    return dict(status="completed", output=output, error=None, usage=usage)


def terminal(*items):
    return dict(type="response.completed", response=completed(*items))


def stream_events(*events):
    for event in events:
        yield dict(type="response.output_text.delta", delta=event) if isinstance(event, str) else event


def wire(event):
    return ("data: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode()


def frame(*items):
    return httpx.Response(200, content=wire(terminal(*items)))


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
        self.assertEqual(set(tools.REGISTRY), {"set_map_view", "region_info", "list_datasets", "dataset_metadata",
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
    answer = completed("第一轮回答")

    def test_second_turn_reuses_stored_history(self):
        session = uuid4().hex
        with patch.object(service.upstream, "complete", return_value=self.answer) as complete:
            service.chat(assistant_settings(), "第一问", session_id=session)
            service.chat(assistant_settings(), "第二问", session_id=session)
        first, second = complete.call_args_list[0].args[2], complete.call_args_list[1].args[2]
        self.assertEqual([item["role"] for item in first], ["user"])
        self.assertEqual([item["content"] for item in second], ["第一问", "第一轮回答", "第二问"])

    def test_unknown_session_falls_back_to_supplied_history(self):
        with patch.object(service.upstream, "complete", return_value=self.answer) as complete:
            service.chat(assistant_settings(), "你好",
                         history=[{"role": "user", "content": "旧"}], session_id=uuid4().hex)
        self.assertEqual([item["content"] for item in complete.call_args.args[2]], ["旧", "你好"])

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
                          side_effect=lambda *a, **kw: stream_events(terminal("ok"))) as chunks:
            self.assertEqual(list(service.stream(assistant_settings(), "海温", session_id=sid, resume=True)),
                             [{"type": "history_required"}])
            chunks.assert_not_called()
            list(service.stream(assistant_settings(), "海温", messages, sid))
            list(service.stream(assistant_settings(), "盐度", session_id=sid, resume=True))
            self.assertEqual(chunks.call_count, 2)
            self.assertEqual(chunks.call_args.args[2][0], messages[0])

    def test_memory_can_be_disabled(self):
        session = uuid4().hex
        with patch.object(service.upstream, "complete", return_value=self.answer) as complete:
            for message in ("第一问", "第二问"):
                service.chat(assistant_settings(memory_messages=0), message, session_id=session)
        self.assertEqual([item["role"] for item in complete.call_args.args[2]], ["user"])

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
        response = httpx.Response(200, json=completed(" 好的 "))
        with upstream(response) as send:
            result = service.chat(assistant_settings(), "你好")
        payload = json.loads(send.call_args.args[0].content)
        self.assertEqual(payload["instructions"], prompts.load().system_message())
        self.assertEqual(payload["input"], [{"role": "user", "content": "你好"}])
        self.assertFalse(payload["store"])
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual({spec["name"] for spec in payload["tools"]}, set(tools.REGISTRY))
        for spec in payload["tools"]:
            self.assertEqual(spec["type"], "function")
            self.assertFalse(spec["strict"])
            self.assertFalse(spec["parameters"]["additionalProperties"])
        request = send.call_args.args[0]
        self.assertEqual(str(request.url), "https://api.siliconflow.cn/v1/responses")
        self.assertEqual(request.headers["Authorization"], "Bearer test-key")
        self.assertEqual(request.extensions["timeout"]["read"], assistant_settings().timeout_seconds)
        self.assertEqual(result["reply"], "好的")
        self.assertEqual((result["model"], result["tool_calls"]), ("deepseek-ai/DeepSeek-V4.1-Flash", []))

    def test_tool_round_then_answer(self):
        rounds = [
            completed(function_call("call_1"), usage={"total_tokens": 10}),
            completed("两个数据集。", usage={"total_tokens": 20}),
        ]
        with patch.object(service.upstream, "complete", side_effect=rounds) as complete:
            result = service.chat(assistant_settings(), "有哪些数据集？")
        self.assertEqual(result["reply"], "两个数据集。")
        step, = result["tool_calls"]
        self.assertEqual((step["name"], step["arguments"], step["ok"]), ("list_datasets", {}, True))
        self.assertGreaterEqual(step["duration_ms"], 0)
        self.assertIn("源场", step["summary"])
        self.assertEqual(result["usage"], {"total_tokens": 20})
        items = complete.call_args_list[1].args[2]
        self.assertEqual(complete.call_args.kwargs["instructions"], prompts.load().system_message())
        self.assertEqual(items[-1]["type"], "function_call_output")
        self.assertEqual(items[-1]["call_id"], "call_1")
        self.assertEqual(json.loads(items[-1]["output"])[0]["variable"], "so")

    def test_invalid_arguments_do_not_stop_the_turn(self):
        rounds = [
            completed(function_call("bad", arguments="not-json")),
            completed("无法调用。"),
        ]
        with patch.object(service.upstream, "complete", side_effect=rounds):
            result = service.chat(assistant_settings(), "问题")
        self.assertFalse(result["tool_calls"][0]["ok"])
        self.assertEqual(result["reply"], "无法调用。")

    def test_round_limit_forces_answer_without_tools(self):
        rounds = [completed(function_call("a")), completed(function_call("b")), completed("仍无结论")]
        with patch.object(service.upstream, "complete", side_effect=rounds) as complete:
            result = service.chat(assistant_settings(max_rounds=2), "问题")
        self.assertEqual((complete.call_count, result["reply"]), (3, "仍无结论"))
        self.assertFalse(complete.call_args.kwargs["use_tools"])

    def test_tool_budget_caps_calls_per_turn(self):
        calls = [function_call(f"c{i}") for i in range(service.MAX_CALLS + 3)]
        rounds = [completed(*calls), completed("够了。")]
        with patch.object(service.upstream, "complete", side_effect=rounds):
            result = service.chat(assistant_settings(), "把全部数据都查一遍")
        self.assertEqual(len(result["tool_calls"]), service.MAX_CALLS + 3)
        self.assertEqual([call["ok"] for call in result["tool_calls"]].count(False), 3)

    def test_stateless_replay_keeps_output_order_and_correlates_parallel_calls(self):
        opaque = dict(type="reasoning", id="rs_1", summary=[], encrypted_content="opaque")
        calls = [function_call("a"), function_call("b", "list_forecast_series")]
        first = completed(opaque, "先查一下", *calls)
        session = uuid4().hex
        with upstream(httpx.Response(200, json=first), httpx.Response(200, json=completed("已查询")),
                      httpx.Response(200, json=completed("后续问题"))) as send, \
                patch.object(tools, "call", return_value=[]) as run:
            result = service.chat(assistant_settings(), "预报数据", session_id=session)
            service.chat(assistant_settings(), "继续", session_id=session)
        self.assertEqual(run.call_count, 2)
        self.assertEqual([x["call_id"] for x in result["tool_calls"]], ["1", "2"])
        payload = json.loads(send.call_args_list[1].args[0].content)
        self.assertNotIn("previous_response_id", payload)
        self.assertEqual(payload["input"][1:-2], first["output"])
        self.assertEqual([x["call_id"] for x in payload["input"][-2:]], ["a", "b"])
        self.assertNotIn("opaque", str(result))
        self.assertNotIn(b"opaque", send.call_args.args[0].content)

    def test_duplicate_id_or_incomplete_batch_never_executes_unvalidated_calls(self):
        call = function_call("a")
        for batch in ([call, call], [call, {}], [call, dict(call, status="incomplete")]):
            with upstream(httpx.Response(200, json=completed(*batch))), patch.object(tools, "call") as run:
                with self.assertRaises(service.UpstreamError):
                    service.chat(assistant_settings(), "海温")
                run.assert_not_called()
        with upstream(frame(call), frame(call)), patch.object(tools, "call", return_value=[]) as run:
            self.assertEqual(list(service.stream(assistant_settings(), "海温"))[-1]["type"], "error")
            run.assert_called_once()

    def test_endpoint_must_stay_on_configured_origin(self):
        for base, path, expected in (
            ("https://example.org/proxy/v1/", "", "/proxy/v1/responses"),
            ("https://example.org/api/v1/responses", "", "/api/v1/responses"),
            ("https://example.org/custom", "/gateway/models", "/gateway/models"),
        ):
            with upstream(httpx.Response(200, json=completed("好"))) as send:
                service.chat(assistant_settings(base_url=base, responses_path=path), "水温")
                self.assertEqual(str(send.call_args.args[0].url), "https://example.org" + expected)
        with patch.object(service.upstream, "_client") as client:
            for path in ("//other.org", "/../x", "/%2e%2e/x", "/a?b", "/a#b", "https://other.org"):
                with self.assertRaises(service.NotConfigured):
                    service.stream(assistant_settings(responses_path=path), "水温")
            for base in ("https://example.org/wrong/action", "https://user@example.org/v1",
                         "https://example.org/v1?token=test", "https://example.org:999999/v1"):
                with self.assertRaises(service.NotConfigured):
                    service.chat(assistant_settings(base_url=base), "水温")
            client.assert_not_called()

    @patch("server.assistant.service.sleep")
    def test_transport_failure_is_retried_once(self, wait):
        ok = httpx.Response(200, json=completed("好"))
        with upstream(httpx.ConnectError("boom"), ok) as send:
            result = service.chat(assistant_settings(), "你好")
        self.assertEqual((send.call_count, result["reply"]), (2, "好"))
        wait.assert_called_once_with(2)

    def test_rejection_is_not_retried(self):
        for status, body in ((401, b"private"), (307, b""), (200, b"not json"), (200, b'{"output": []}')):
            with upstream(httpx.Response(status, content=body, headers={"Location": "https://other.invalid"})) as send:
                with self.assertRaises(service.UpstreamError) as exc:
                    service.chat(assistant_settings(), "你好")
                self.assertNotIn("private", str(exc.exception))
                self.assertEqual(send.call_count, 1)

    def test_proxy_policy_is_explicit_and_connections_are_reused(self):
        with patch.object(service.upstream, "_clients", {}), patch.object(httpx, "Client") as client:
            direct = service.upstream._client(False)
            self.assertFalse(client.call_args.kwargs["trust_env"])
            self.assertIs(service.upstream._client(False), direct)
            self.assertEqual(client.call_count, 1)
            service.upstream._client(True)
            self.assertTrue(client.call_args.kwargs["trust_env"])
            self.assertEqual(client.call_count, 2)
            service.upstream.close()

    def test_partial_json_cannot_be_replayed(self):
        def interrupted():
            yield b'{"status":'
            raise httpx.ReadTimeout("private")

        with upstream(httpx.Response(200, content=interrupted())) as send:
            with self.assertRaises(service.UpstreamError):
                service.chat(assistant_settings(), "海温")
            send.assert_called_once()

    def test_no_retry_after_partial_stream(self):
        def broken():
            yield wire({"type": "response.output_text.delta", "delta": "first"})
            raise httpx.ReadTimeout("private")

        with upstream(httpx.Response(200, content=broken())) as send:
            events = list(service.stream(assistant_settings(), "海温"))
        self.assertEqual([item["type"] for item in events], ["delta", "error"])
        self.assertEqual(send.call_count, 1)

    def test_fragmented_multiline_events_and_limits(self):
        raw = (': ping\r\n\r\ndata: {"type": "response.output_text.delta",\r\ndata: "delta": "海温"}\r\n\r\n'.encode()
               + wire(terminal("海温")))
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

    @patch("server.assistant.service.sleep")
    def test_shared_budget_survives_tool_round_and_never_replays_it(self, wait):
        first = frame(function_call("q"))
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
        with upstream(httpx.Response(429), frame("好")) as send:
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
    def test_intermediate_text_is_replaced_and_reasoning_is_private(self):
        first = wire(dict(type="response.output_text.delta", delta="查询中"))
        first += wire(dict(type="response.reasoning_summary_text.delta", delta="private"))
        first += wire(terminal("查询中", function_call("q")))
        last = wire(dict(type="response.output_text.delta", delta="临时"))
        last += wire(terminal("已", "完成"))
        with upstream(httpx.Response(200, content=first), httpx.Response(200, content=last)):
            events = list(service.stream(assistant_settings(), "海温"))
        self.assertNotIn("private", str(events))
        self.assertEqual([e["text"] for e in events if e["type"] == "replace"], ["", "已完成"])
        self.assertEqual([e["reply"] for e in events if e["type"] == "done"], ["已完成"])

    def test_refusal_never_commits_history_or_executes_a_tool(self):
        item = dict(type="message", role="assistant", content=[dict(type="refusal", refusal="无法回答")])
        session = uuid4().hex
        with upstream(frame(item), frame(item, function_call("q"))), patch.object(tools, "call") as call:
            end = list(service.stream(assistant_settings(), "海温", session_id=session))[-1]
            self.assertEqual(end["reply"], "无法回答")
            self.assertEqual(memory.sessions.history(session, 20, 1800), [])
            self.assertEqual(list(service.stream(assistant_settings(), "海温"))[-1]["type"], "error")
            call.assert_not_called()

    def test_cancelled_and_incomplete_streams_cannot_invoke_tools(self):
        first = wire(dict(type="response.output_text.delta", delta="查询"))
        first += wire(dict(type="response.output_item.done", item=function_call("q")))
        session = uuid4().hex
        stream = httpx.Response(200, content=first + wire(terminal(function_call("q"))))
        with upstream(stream, httpx.Response(200, content=first)), patch.object(tools, "call") as call:
            events = service.stream(assistant_settings(), "水温", session_id=session)
            self.assertEqual(next(events)["type"], "delta")
            events.close()
            self.assertTrue(stream.is_closed)
            self.assertEqual(list(service.stream(assistant_settings(), "水温"))[-1]["type"], "error")
            call.assert_not_called()
            self.assertEqual(memory.sessions.history(session, 20, 1800), [])


    def test_fragmented_tool_calls_only_execute_on_completion(self):
        item = function_call("call_1", "point_timeseries", '{"dataset_id": "global-temperature"}')
        rounds = [
            stream_events(dict(type="response.output_item.added", item=dict(item, arguments="")),
                          dict(type="response.function_call_arguments.delta", delta='{"dataset_id": '),
                          dict(type="response.function_call_arguments.delta", delta='"global-temperature"}'),
                          dict(type="response.function_call_arguments.done", arguments=item["arguments"]),
                          dict(type="response.output_item.done", item=item), terminal(item)),
            stream_events("答", "案", terminal("答案")),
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
            specs = {item["name"]: item for item in prompts.load().tools}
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
        partial = wire({"type": "response.output_text.delta", "delta": "partial"})
        for body in (partial, partial + b'data: not-json\n\n', wire({"type": "error", "message": "private"}),
                     wire(terminal(False)), wire({"type": "response.output_text.done"}),
                     wire({"type": "response.failed"}), wire({"type": "response.incomplete"})):
            session = uuid4().hex
            with self.subTest(body=body), upstream(httpx.Response(200, content=body)) as send:
                events = list(service.stream(assistant_settings(), "海温", session_id=session))
                self.assertEqual(events[-1]["type"], "error")
                self.assertNotIn("private", str(events))
                self.assertEqual(send.call_count, 1)
                self.assertEqual(memory.sessions.history(session, 20, 1800), [])

    def test_stream_round_trip_and_no_redirect_of_secret(self):
        body = wire(terminal("answer"))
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
        for body in (completed(None), completed({"type": "message", "role": "assistant", "content": [1]}),
                     completed({"type": "function_call"}), completed(), dict(completed("半截"), status="incomplete")):
            with patch.object(service.upstream, "complete", return_value=body):
                with self.assertRaises(service.UpstreamError):
                    service.chat(assistant_settings(), "水温")

    def test_history_survives_recovery_and_respects_disabled_memory(self):
        history = [{"role": "user", "content": "old"}]
        session = uuid4().hex
        with patch.object(service.upstream, "complete", return_value=MemoryTests.answer) as complete:
            service.chat(assistant_settings(), "first", history, session)
            service.chat(assistant_settings(), "second", session_id=session)
            self.assertEqual(complete.call_args.args[2][0], history[0])
            service.chat(assistant_settings(memory_messages=0), "third", history, session)
            self.assertEqual(len(complete.call_args.args[2]), 1)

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
        first = frame(function_call("q", "point_timeseries", json.dumps(arguments)))
        grid = Mock(selected_time="2026-12-28T00:00:00Z", depths=(0.494, 186))
        with (
            upstream(first, httpx.Response(429), frame("已查询")) as send,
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

    async def test_view_action_requires_current_map_and_available_button(self):
        self.app.state.settings = self.app.state.settings.model_copy(update={"assistant": assistant_settings()})
        context = dict(version=1, request_id="b"*32, revision=2, view="globe",
                       providers=["copernicus", "model", "algorithm"])
        cases = [
            (context, {"view": "flat"}, True),
            (context | {"datasets": ["global-salinity"]}, {"dataset_id": "global-salinity"}, True),
            (context, {"dataset_id": "global-temperature"}, False),
            (context, {"lines": False, "contours": False, "names": True}, True),
            (context | {"can_play": True, "playing": False, "speed": 1, "loop": False},
             {"playing": True, "loop": True, "speed": 0.25}, True),
            (context | {"can_play": False}, {"playing": True}, False),
            (context, {"playing": False, "loop": False, "speed": 5}, True),
            (context, {"loop": "false"}, False),
            (context, {"speed": True}, False),
            (context, {"speed": 3}, False),
            (context, {"speed": "1"}, False),
            (context, {"longitude": -145, "latitude": 0}, True),
            (context, {"longitude": 13, "latitude": 20, "view": "globe"}, False),
            (context, {"longitude": 13}, False),
            (context, {"longitude": 181, "latitude": 0}, False),
            (context, {"names": "false"}, False),
            (context, {"view": "globe", "provider": "model"}, True),
            (context, {"provider": "algorithm"}, True),
            (context, {"provider": "copernicus"}, True),
            (context | {"providers": []}, {"provider": "algorithm"}, False),
            (context, {"view": "script"}, False),
            (context, {"provider": "model", "day": "2026-12-01"}, False),
            (context, {}, False),
            (None, {"view": "globe"}, False),
        ]
        for state, args, valid in cases:
            with self.subTest(state=state, args=args):
                call = frame(function_call("v", "set_map_view", json.dumps(args)))
                with upstream(call, frame("收到")):
                    status, _, text = await self.call_stream(dict(map_context=state, message="调整地图显示"))
                frames = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
                self.assertEqual(status, 200)
                self.assertIs(next(f for f in frames if f["type"] == "tool_end")["ok"], valid)
                actions = frames[-1].get("attachments", [])
                expected = dict(type="set_map_view", version=1, call_id="1", id="1-set_map_view", **args)
                self.assertEqual(actions, [expected] if valid else [])

    async def test_map_protocol_binds_region_and_snapshot_to_request(self):
        self.app.state.settings = self.app.state.settings.model_copy(update={"assistant": assistant_settings()})
        context = dict(version=1, request_id="f"*32, revision=3, dataset_id="global-temperature",
                       day="2026-12-28", base_date="2026-12-28", depth_m=0.494)
        args = dict(dataset_id="global-temperature", longitude=115, latitude=15,
                    base_date="2026-12-28", depth_m=0.494, card="series", start_offset=-6, end_offset=0)
        first = frame(function_call("q", "point_timeseries", json.dumps(args)))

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

        lookup = dict(region_id="南海")
        area = frame(function_call("r", "region_info", json.dumps(lookup)))
        with upstream(area, first, frame("已查询")), patch.object(tools, "point_series", sample):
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
        with upstream(first, frame("查询结果")), patch.object(tools, "point_series", sample):
            _, _, text = await self.call_stream(dict(map_context=context, message="查一下这个点"))
        frames = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
        card, point = frames[-1]["attachments"]
        self.assertTrue(frames[1]["arguments"]["show_on_map"])
        self.assertEqual(point["data_version"], "daily2-v")
        self.assertEqual(point["call_id"], card["call_id"])
        for auto in (True, False):
            no_card = frame(function_call("p", "point_timeseries", json.dumps(
                args | {"show_on_map": auto, "card": "none"})))
            with upstream(no_card, frame("已读取")), patch.object(tools, "point_series", sample):
                _, _, text = await self.call_stream(dict(map_context=context, message="读取格点"))
            frames = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
            self.assertEqual([item["type"] for item in frames[-1]["attachments"]],
                             ["inspect_point"] if auto else [])
        with upstream(frame("请确认海域")):
            _, _, text = await self.call_stream(dict(map_context=context, message="定位东海或南海"))
        self.assertIn('"attachments":[]', text.replace(" ", ""))
        for bad in ({"point": [999, 1]}, {"script": "test"}, {"version": 2}, {"depth_m": -1},
                    {"depth_m": None}, {"view": "globe", "point": [50, 10]}, {"selected_provider": "model"}):
            status, _, _ = await self.call_stream(dict(map_context=context | bad, message="定位南海"))
            self.assertEqual(status, 422)

    async def test_region_lookup_metadata_and_multiple_point_calls(self):
        self.app.state.settings = self.app.state.settings.model_copy(update={"assistant": assistant_settings()})
        context = dict(version=1, request_id="c"*32, revision=7, dataset_id="global-temperature",
                       day="2026-12-28", base_date="2026-12-28", depth_m=0.494)

        def request(name, key, **args):
            return frame(function_call(key, name, json.dumps(args)))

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
                    show_on_map=False, card="statistics", start_offset=-2, end_offset=0),
            request("point_timeseries", "d", **args, longitude=-73, latitude=15,
                    show_on_map=True, card="series", start_offset=1, end_offset=5),
            frame("这两个位置的表层盐度接近。"),
        ]
        with upstream(*calls) as model, patch.object(tools, "point_series", sample), \
                patch.object(tools.forecast_catalog, "select_grid") as grid:
            grid.return_value.metadata.return_value = dict(times=[context["day"]], depths_m=[0.494])
            _, _, text = await self.call_stream(dict(map_context=context, message="比较加勒比海两处的盐度，选中第二处"))
        frames = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
        first, second, target = frames[-1]["attachments"]
        self.assertEqual((first["presentation"], second["presentation"]), ("statistics", "series"))
        self.assertEqual((first["span"], second["span"], target["center"]), (3, 5, [-73, 15]))
        self.assertEqual(target["call_id"], second["call_id"])
        self.assertEqual(model.call_count, 5)
        final = json.loads(model.call_args.args[0].content)
        self.assertEqual(sum(m.get("type") == "function_call_output" for m in final["input"]), 4)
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
