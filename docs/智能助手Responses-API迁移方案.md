# 智能助手接入 OpenAI Responses API

实施设计 · `agent` 分支 · 基线 `8575d5c`

## 1. 范围与决定

仅替换 FastAPI 智能助手到模型服务的请求、响应和工具调用协议。保留现有服务商、模型及密钥，按服务商提供的 Responses 路径配置基址。本次不选定供应商，不调整海洋预报模型、数据接口或前端布局。先用模拟上游验证契约，再做授权联调。

现有实现使用 Chat Completions。迁移的主要收益是把文本、函数调用和终态分开处理，给多轮工具调用提供明确的关联标识。延迟、请求量和限流情况需在同一模型和测试集上测量。[OpenAI 迁移指南](https://developers.openai.com/api/docs/guides/migrate-to-responses)

## 2. 地址与配置

`server/assistant/upstream.py` 目前直接给 `base_url` 追加固定路径。若配置已包含完整接口路径，就会重复拼接。建议保留原字段，给 `assistant` 增加一个可选字段 `responses_path`，模板默认空字符串。示例仅展示新增项。

```yaml
assistant:
  responses_path: ""
```

| 配置情况 | 请求地址规则 |
| --- | --- |
| `base_url` 为服务根地址，路径为空或以版本目录结尾（如 `/v1`），`responses_path` 为空 | 去除结尾斜杠后追加 `/responses`，保留既有路径前缀 |
| `base_url` 已指向 `/responses`，`responses_path` 为空 | 直接使用该地址 |
| 已明确填写 `responses_path` | 使用 `base_url` 的协议、主机和端口，路径取完整的站内绝对路径，需包含网关前缀和版本号 |
| `base_url` 已带其他操作路径，且未明确配置新路径 | 在助手首次使用时提示配置不完整，阻止发送密钥，地图和其他服务照常运行 |

OpenAI 标准路径示例为 `/v1/responses`。此示例只说明协议，不设为所有网关的默认路径。[OpenAI 迁移指南](https://developers.openai.com/api/docs/guides/migrate-to-responses)

- 配置修复只补缺项，不改写现有 `base_url`。已有配置若包含其他操作路径，可更新基址或填写 `responses_path`。不探测多个地址，不自动换域名或切换套餐。
- 同源路径必须以单个 `/` 开头，禁止外部 URL、反斜杠、路径穿越、查询串和片段。构造后再次比对源，保持禁用重定向。仅管理员可配置上游地址。
- `trust_env` 控制助手是否继承系统代理及环境证书设置，默认开启。保留 `api_key`、`model`、超时、重试、工具轮数、历史长度和会话过期配置。只支持 Responses 一种模型协议，取消旧协议解析与厂商专用文本修补逻辑。

## 3. 代码边界

| 模块 | 计划 |
| --- | --- |
| `server/config.py`、`server/config.example.yaml` | 声明并校验路径配置，保留原有模板补齐机制 |
| `server/assistant/upstream.py` | 复用 HTTPX 连接池、限流处理和 SSE 分帧，替换请求构造及流结束判断 |
| `server/assistant/responses.py`（新增） | 集中处理 Responses 输入项、工具规格、输出校验和事件转换，供同步与流式调用共用 |
| `server/assistant/service.py` | 负责用户轮次、工具预算、执行与结果回填、重试及会话提交，删除 `choices` 和旧分片拼接代码 |
| `server/assistant/prompts.py`、`prompts.yaml` | 保留自然语言提示和工具描述，删除旧格式纠错提示，工具参数继续来源于注册表 |
| `tools.py`、`attachments.py`、`memory.py` | 复用现有只读工具、地图意图校验、卡片生成和有界会话存储 |

沿用现有 HTTPX 和本地工具调度，避免引入第二套重试、会话管理或 Agent 框架。无需新增数据库与前端依赖。

## 4. 一次用户提问的处理流程

1. 读取有效会话历史和本次地图上下文。每轮请求携带 `model`、`instructions`、`input`、`store: false` 和流式标志。系统指令由已有模板生成，浏览器输入只取白名单字段，按数据处理。
2. 工具规格扁平化为 `type`、`name`、`description`、`parameters`、`strict`。首版显式使用 `strict: false`，保留省略可选参数的语义。后端继续按注册表和参数模型校验，拒绝未知工具、额外参数、越界坐标及非法数值。[函数调用规范](https://developers.openai.com/api/docs/guides/function-calling)
3. 从完成响应的 `output` 中按序读取消息和全部 `function_call`。先检查整个调用集合的标识、数量及结构，再逐项执行。只对完整参数执行工具，禁止根据文本或未完成的参数片段执行。重复调用标识不得再次执行。
4. 在当前提问内按顺序追加完整的 `output` 项，包括模型要求回传的推理项，再为每个调用追加一个 `function_call_output`。使用上游 `call_id` 关联结果，`output` 为序列化后的受限 JSON 字符串。浏览器沿用本地调用编号。可恢复的参数错误回传给模型修正。[推理项与工具上下文](https://developers.openai.com/api/docs/guides/reasoning)
5. 继续请求直至得到无工具调用的最终答复。保留默认 4 轮工具请求、单次提问最多 12 次工具执行、预算用尽后最多 1 轮纯文本收尾。收尾轮仍要求调用工具则结束并提示异常。
6. 最终答复成功后只提交一次问答历史。地图定位、撤销和时间序列卡片继续使用已验证的工具结果与当前地图版本。取消、过期或失败的请求不得触发定位或写入半截回答。

会话延续沿用浏览器 IndexedDB 和服务端有界内存。下一次提问只带有限问答记录和最新地图上下文，不跨提问回放工具原文，不依赖 `previous_response_id` 或远端会话。推理项只在当前调用链内传递，不展示、不记录、不持久化。`store: false` 控制响应存储，供应商的日志与保留策略需另行核实。[OpenAI 数据控制说明](https://developers.openai.com/api/docs/guides/your-data)

## 5. 流式和同步接口

维持 `POST /api/v1/assistant/chat`、`POST /api/v1/assistant/chat/stream` 和 `POST /api/v1/assistant/sessions/clear`。前端继续消费项目事件。同步和流式均从最终 `output` 提取结果，逐项读取消息中的 `output_text`，不假定首项就是回答。

| 上游状态或事件 | 项目处理 |
| --- | --- |
| `response.created`、`response.in_progress` | 标记该轮开始，继续等待 |
| `response.output_text.delta` | 发送 `delta`。中间轮文本与最终正文不一致时用 `replace` 校正，避免重复 |
| `response.output_item.*`、`response.function_call_arguments.*` | 跟踪进度，避免重复缓存参数，等待完整输出 |
| `response.completed` 且包含工具 | 校验后执行，发送 `tool_start`、`tool_end`，进入下一轮 |
| `response.completed` 且无工具 | 校验状态与正文，最终只发一次 `done`。明确拒答按拒答内容展示，不执行地图操作 |
| `response.failed`、`response.incomplete`、`error`、意外断流或响应超限 | 终止当前请求并发送安全的 `error`，不提交临时结果 |

单条文本完成、输出项完成或连接关闭都不足以确认整轮成功。移除对 `[DONE]` 的依赖。上游 `error: null` 属于正常响应，不能仅因包含 `error` 字段就拒绝。[流式事件规范](https://developers.openai.com/api/docs/guides/streaming-responses)

同步接口的 `usage` 维持最后一轮上游用量透传，缺失则为 `null`。字段示例改为 `input_tokens`、`output_tokens`、`total_tokens`。这是外部调用方需注意的字段变化。性能测试须另计每次提问的所有轮次用量。

## 6. 稳定性和验收

- 沿用每次提问共享最多 5 次延迟重试。仅在本轮尚未收到上游事件且属于可重试错误时重试当前请求。沿用 2、4、8、16、32 秒退避，尊重 `Retry-After` 和既有等待上限。继续发送 `retry`，等待可取消。已完成的工具结果原样复用。
- 保留单轮上游响应 1 MiB 上限，按实际解码字节累计。流式终态可能再次携带完整输出，压测记录峰值内存与响应大小。禁止记录密钥、原始错误体、完整推理项及工具原文。
- 记录相同测试集的首字延迟、整次耗时、请求次数、工具执行次数、累计 token 和峰值内存。区分模拟协议开销与供应商实测数据。

| 阶段 | 验收条件 |
| --- | --- |
| 1. 离线契约测试 | 模拟 HTTPX 上游，验证路径不重复、凭据不跨域、普通文本、中文跨分片、多个函数、空错误字段及异常终态。无需真实密钥 |
| 2. 替换并清理 | 同步和流式得到一致结果。覆盖多轮追问、参数纠正、重复调用、拒答、429、取消与超限。删除旧请求、解析、纠错和旧协议测试夹具 |
| 3. 业务回归 | 使用不同海区与变量验证定位、只查不移动、选点、换层、缺测、时序卡片和历史恢复。每次提问最多提交一次结果，同步更新 `API.md`、助手文档及配置说明 |
| 4. 真实上游验收 | 服务商及接口路径确认后，验证鉴权、非流式、流式、多轮工具回填与无远程会话模式。未通过前不宣布可部署，不回退旧协议 |

建议将协议实现、测试与文档作为一次可独立回退的变更交付。发现阻断性问题时整体回退该变更，避免长期维护双协议。
