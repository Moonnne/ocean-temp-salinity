# AI 协作开发约定

项目根目录是后端的启动目录。新增功能前，先确认它属于哪个业务模块；涉及温盐变量定义、原生深度、缺测值或预测结果格式时，查阅[项目技术方案](docs/ocean-temperature-salinity-platform-plan.md)。业务目录按需实现，仅在有实际任务时添加源文件。

## 项目结构

下面是完整的协作示例。「规划」文件在对应功能开始时创建；未标注的后端源文件已存在。前端部分可自由调整 `web/` 的示例布局和工具链。

```text
ocean-temp-salinity/
├── AGENT.md
├── README.md
├── .gitignore
├── requirements.txt
├── requirements.lock              # 启动脚本使用的依赖版本约束
├── start.cmd
├── start.sh
├── config.yaml                     # 首次启动生成，本地配置
├── .venv/                          # 本地 Python 3.12 环境
├── docs/
│   ├── ocean-temperature-salinity-platform-plan.md
│   └── 智能问答助手.md             # 对话功能的分层、流程、配置与安全边界
├── server/
│   ├── __init__.py
│   ├── main.py                     # 应用入口、挂载路由、首页跳转
│   ├── dashboard.py                # 前端构建任务与 /dashboard 静态页面
│   ├── workers.py                  # 后台扫描、预报清理、同步和缓存回收
│   ├── config.py
│   ├── config.example.yaml         # 首次启动时复制的模板
│   ├── db.py                       # PostgreSQL 连接与环境检查
│   ├── api/
│   │   ├── __init__.py
│   │   ├── router.py               # 声明版本前缀，注册各 Controller
│   │   ├── dependencies.py
│   │   ├── schemas.py              # 业务响应结构
│   │   ├── uploads.py              # 流式接收、请求限额、查询上传状态
│   │   ├── responses.py            # 统一 JSON 响应模型与成功响应
│   │   ├── errors.py               # 异常到 HTTP 和业务错误的映射
│   │   ├── health.py               # PostgreSQL 可用性检查
│   │   ├── datasets.py             # 类型、源场与预报目录、地图与点位查询
│   │   ├── analysis.py             # 规划：统计分析
│   │   └── assistant.py            # 对话、流式输出与会话清理入口
│   ├── datasets/
│   │   ├── field_types/
│   │   │   ├── base.py            # FieldType 类型定义
│   │   │   ├── salinity.py        # 实用盐度
│   │   │   ├── temperature.py     # 海水位温
│   │   │   └── __init__.py        # 显式导入并注册各类型
│   │   ├── service.py              # 全球网格校验、目录索引、空间切片与采样
│   │   ├── cache.py                # 进程内数值块、gzip 与点值缓存
│   │   ├── uploads.py              # 本地暂存、入队、任务回执
│   │   ├── repository.py           # 可选 PostgreSQL 日文件索引 SQL
│   │   ├── import_raw.py           # 本地 NC 导入命令
│   │   ├── preprocess.py           # 按日拆分、同日补层与发布
│   │   ├── forecast_storage.py     # 预报分类目录与序列定位
│   │   ├── forecast_catalog.py     # 已发布预报的目录、序列标识、版本与有效日清理
│   │   ├── sync.py                 # Copernicus 源场和官方预报同步
│   │   ├── timeseries.py           # 逐日原生格点、多来源预报和同序列误差统计
│   │   └── register.py             # 本地预处理命令、可选的已发布日文件索引
│   ├── analysis/
│   │   ├── service.py              # 规划：分析流程
│   │   └── statistics.py           # 规划：统计函数
│   ├── forecasting/                # 内部预测服务，无 HTTP 路由
│   │   ├── __init__.py
│   │   ├── service.py              # 轮转、单次工作预算与失败重试
│   │   ├── load.py                 # 主机负载采样与预测线程让步
│   │   ├── repository.py           # 已发布日文件与序列缺层检查
│   │   ├── contract.py             # 原生网格历史与内部算法约定
│   │   ├── publish.py              # 分带计算、临时文件与发布
│   │   ├── evaluation.py           # 离线面积加权误差
│   │   ├── models/                 # 内部推理模型注册，按需加载 ONNX Runtime
│   │   │   ├── features.py         # 训练与服务共用的输入编码
│   │   │   ├── inference.py        # 温盐联合 ONNX 推理
│   │   │   └── releases/<model_id>/ # 清单和两个 ONNX 权重
│   │   └── algorithms/
│   │       ├── __init__.py         # 显式注册内部算法
│   │       ├── persistence.py      # 持续性基线
│   │       ├── damped_trend.py     # 温度默认算法
│   │       ├── recent_change.py    # 盐度默认算法
│   │       └── spatial.py          # 对变化量进行掩膜邻域平均
│   └── assistant/
│       ├── service.py              # 对话编排、工具预算与记忆读写
│       ├── attachments.py          # 地图上下文、海域查询与图卡快照
│       ├── regions.json            # 地图和助手共用的海域标注
│       ├── prompts.yaml            # 系统指令、地图上下文和只读工具说明
│       ├── prompts.py              # 校验提示词并按 UTC 日期组装请求
│       ├── responses.py            # Responses API 请求、输出校验与事件转换
│       ├── upstream.py             # 上游 HTTP 请求与 SSE 解析
│       ├── memory.py               # 有界内存会话历史，服务重启即清空
│       ├── scope.py                # 越界请求拦截与固定提示
│       └── tools.py                # 只读数据工具，复用现有业务服务
├── web/                            # Vue 3 + Vite + TypeScript，依赖独立管理
│   ├── index.html                  # 页面模板
│   ├── maps/                       # Vite 静态地图资源
│   ├── tools/build_atlas.py        # 独立离线制图工具
│   ├── tests/                      # 前端回归测试
│   └── src/
│       ├── main.ts                 # 前端入口
│       ├── App.vue                 # Vue 页面根组件
│       ├── components/             # 地图分区、主题菜单与助手组件
│       ├── stores/                 # Pinia 目录缓存与会话状态
│       ├── app.ts                  # 应用协调
│       ├── data/                   # API、数据契约、目录和时间轴
│       ├── analysis/               # 选点、曲线、剖面和 CSV
│       ├── map/                    # 视野、数值块、海岸和等值线
│       ├── ui/                     # 控件、交互和格式化
│       ├── styles/                 # 页面样式
│       └── palettes/               # 本地科学色表
├── trainer/                        # 独立训练机，服务不安装 PyTorch
│   ├── src/                        # 训练、配置模板、选模、全场回测、版本导出
│   ├── tests/                      # 训练隔离及恢复测试
│   ├── datasets/                   # 训练日文件，本地生成
│   ├── work/                       # 训练状态与回测报告
│   └── output/                     # 检查点、冻结权重与发布包
├── tests/
│   ├── test_contracts.py           # ASGI 接口与索引隔离测试
│   ├── test_forecasting.py         # 后台预测、时效、掩膜与发布测试
│   ├── benchmark_forecasting.py    # 离线算法滚动回测
│   ├── benchmark_forecasts.py      # 临时合成预报目录基准
│   ├── fixtures/
│   ├── datasets/
│   ├── analysis/
│   ├── forecasting/
│   ├── test_assistant.py           # 智能问答、只读工具与流式接口测试
│   └── integration/
└── data/
    ├── downloading/                # 上传、同步和模型序列各自独立的暂存文件
    ├── raw/                        # 按温度、盐度分类的外部原件
    ├── source/                     # 通过全球网格校验、按 UTC 日发布的 NC
    └── forecasts/                  # 每个分类下按 <方法>/ 存放日文件
        ├── copernicusmarine/       # 官方预报，方法为 operational
        │   ├── global-temperature/
        │   └── global-salinity/
        ├── algorithm/              # 预测算法的输出
        │   ├── global-temperature/
        │   └── global-salinity/
        └── model/                  # 预测模型的输出
            ├── global-temperature/
            └── global-salinity/
```

## API URI 约定

- 业务接口使用 `/api/v1/<资源路径>`。`server/api/router.py` 统一定义版本前缀，Controller 声明相对路径，例如 `/health`。前端由 Vite 编译，FastAPI 在 `/dashboard` 提供页面和静态资源。开发与发布方式见 [web/README.md](web/README.md)。
- 新增接口经总路由注册，在 `/api/v1/openapi.json` 核对请求路径，并同步更新 [API 文档](API.md)里的调用示例。

## 后端必须分离 Controller 与 Service

所有业务接口的 JSON 响应必须包含 `code`（整数业务码）、`message`（业务消息）和 `data`（业务数据，无数据时为 `null`）。Controller 声明返回类型 `ApiResponse[T]` 并用 `success(data)` 构造成功响应；无数据时调用 `success(None)`。Service 直接返回领域数据，响应只在 Controller 组装一次。

成功码为 `0`。HTTP 状态码仍表达请求结果；异常由 `server/api/errors.py` 处理。当前业务错误码为 `1000`（一般 HTTP 请求错误）、`1001`（参数校验失败）、`2000`（服务端错误）、`2001`（服务暂不可用）。新增业务错误时在该模块明确映射并在路由的 `responses` 中声明错误模型。OpenAPI 描述文件遵循 OpenAPI 规范，二进制下载使用相应媒体类型。对话流式接口 `POST /api/v1/assistant/chat/stream` 以 `text/event-stream` 逐帧推送，是 JSON 信封的例外：帧类型为 `history_required`、`retry`、`delta`、`tool_start`、`tool_end`、`replace`、`done`、`error`，`done` 下发 `session_id` 与完整回答，越界拦截在流内以 `blocked` 返回；参数校验和未配置密钥仍在建流前返回 JSON 错误。

- **Controller** 负责接收和校验 HTTP 参数、注入依赖、调用 Service、返回响应及 HTTP 状态码。新增业务路由放在 `server/api/<模块>.py`，并在 `server/api/router.py` 注册。
- **Service** 放在对应业务目录的 `service.py`，负责业务规则和流程。Service 接收普通 Python 参数或数据对象，供 Controller 和智能体直接调用。HTTP 请求对象和 HTTP 异常留在 Controller 层。
- 新增同一全球网格上的标量数据时，在 `server/datasets/field_types/` 定义数据集 ID、NC 变量名与支持的物理单位，并在该包的 `__init__.py` 注册。显示名称和默认色标范围由前端维护。
- **数据访问与算法**按职责放置。有元数据读写时，在所属模块的 `repository.py` 中组织 SQL，复用 `server/db.py` 的连接逻辑。预测算法接收带坐标的温盐数据及预测时效，返回预测结果；读取输入文件和登记序列由预测 Service 负责。
- **内部预测**由 `server/workers.py` 在空闲时调用 `ForecastService.run_once`。新增算法在 `server/forecasting/algorithms/` 单独实现并显式注册，配置仅引用注册名。禁止新增算法 HTTP 路由、启动时训练或在请求路径触发预测。只读取已发布源场，不从 raw、预测结果或未来日期取训练值。发布走公共预处理。见[预测服务说明](API.md)。
- **预报地图**复用元数据、清单与分块接口，携带 `/api/v1/forecasts` 返回的 `forecast_id`。按 UTC 有效日保留前七天、当天及后七天。清理范围只包括已归档的过期预报。
- **预测文件**由预处理按有效日输出为 `.nc`，与 `source` 共用日文件名和 zlib 一级加 shuffle 的无损编码。算法和模型将完整 NetCDF 交付到对应的方法目录，沿用源场的变量、坐标、数据类型、单位与缺测掩膜，只更新预测值、有效日期和序列属性。[预测日文件格式](API.md)

例如，新增区域均值功能时，请求参数校验放在 `server/api/analysis.py`，统计逻辑放在 `server/analysis/`。侧栏请求同一统计量时，直接复用分析 Service。变更接口时，用同一个样本核对 API 响应中的单位、实际深度及缺测值与源数据一致。

## 智能体安全边界

- 大模型只能通过 `server/assistant/tools.py` 的只读白名单调用业务能力，每个工具对应一个既有 Service 或接口语义，不直接访问文件系统、数据库、配置和进程。模型不持有凭据，上游地址、模型与密钥只来自配置。
- 上传、同步、预处理发布、预测调度、缓存裁剪、过期清理、配置读写与模型加载等影响系统安全或正常运行的入口禁止注册为工具；新增工具前先确认只读且无副作用。
- 工具参数逐项白名单校验：数据集 ID 取 `FIELD_TYPES`，预报 ID 与方法名只允许字母数字和 `._-`，来源限定注册标签，时间按 ISO 解析，经纬度与深度校验范围，未知参数直接拒绝。工具失败以数据形式回给模型，不向模型暴露路径、栈或配置。
- 单轮对话最多执行 12 次工具调用，工具结果限制在 6000 字符以内，超限返回完整 JSON 错误，避免上下文膨胀和批量读取。浏览器通过 IndexedDB 保存会话与工具摘要，后端上下文只存进程内存，按 `assistant.memory_messages`（默认 20 条）、`assistant.session_ttl_seconds`（默认 1800 秒）及 200 个会话、约 8 MiB 的上限回收，重启即清空，不落库。
- **不得谎报数据**。没有对应时次、深度层、格点或数据集时直接说明缺失和原因，不能用邻近日期、邻近深度、邻近格点或区域平均值替代，不能把预报值表述为实测值，也不能确认用户给出的未核实数值。回答中的每个数值都必须能在工具返回结果中找到出处。
- **只答本平台的问题**。与温盐数据无关的请求（写代码、翻译、写作、闲聊、其它领域知识）在 `server/assistant/scope.py` 于调用模型前拦截，返回固定提示并标记 `blocked`，不消耗上游额度、不写入会话记忆；提示词同样要求模型拒绝并提供可问的数据问题。新增越界词表时同步补测试，避免误伤数据提问。分层、工具协议、会话记忆与流式实现见[智能问答助手](docs/智能问答助手.md)。

## 智能体交互约定

- 用自然语言直接回答，能查询时先分步查证。按用户指定的地点、日期和深度查询，缺少关键信息才追问。海域标注坐标仅供点查，不能据此报告区域平均值。
- 单一海域或格点的数据查询也要平滑定位。用户明确拒绝移动、多个目标未选定、过期响应和历史回放不自动移动。`set_map_view` 仅提交显示请求。预报来源复用 Dock 的 `chooseProvider`，不另改时间轴模式。只有本轮成功工具记录与最终附件匹配时才能执行。流式工具摘要只发送一次。
- 多轮上下文由服务端按 `session_id` 在内存中保存，客户端保存响应里的 `session_id` 即可沿用上文；记忆开启且会话不存在时才使用请求中的 `history`。用户改口（换位置、换深度、换日期）时沿用上文其余条件，不做整轮重新追问。

## 依赖与配置

本地模型按 `forecasting.models` 指定的发布 ID 调度。目录名、清单和 ONNX 元数据中的 ID 必须一致。业务代码、前端和训练机禁止硬编码模型品牌、版本前缀或固定发布路径。当前推理实现 使用连续七天同一 UTC 时次、同层的温度和盐度联合预测随后七天。34 个通道顺序为目标变量的 20 个基础特征、另一变量的七天标准化值和七天有效掩码。支持约 0.49、186.13、1245.29 米。缺日或缺层时跳过该层，保留独立的算法结果。经度循环拼接，重叠块边缘加权融合，盐度下限为零。服务只安装 ONNX Runtime，禁止从用户上传路径加载模型。部署新权重时使用新版本名，随两个 ONNX 文件提交 `manifest.json` 并核对 SHA-256，防止混用旧序列。训练、选模和测试使用独立日期区间，核验日文件签名。空层判断复用 `service.wet_layer`，只发布有有效海格的层。不得绕开 `forecasting.allowed_sources` 或 `upload.reserve_mib`。

- 后端使用 Python 3.12、uv 和根目录的 `.venv/`。变更依赖时同步维护 [requirements.txt](requirements.txt) 和 [requirements.lock](requirements.lock)，在干净的 Python 3.12 环境验证 `uv pip check` 和测试。HTTP 服务使用 FastAPI/Uvicorn，助手上游请求使用 HTTPX，流式响应使用 FastAPI 原生 SSE，配置和工具参数使用 PyYAML/Pydantic，科学计算使用 Xarray、NumPy、netCDF4、h5netcdf 和 h5py，访问 PostgreSQL 使用 SQLAlchemy 和 Psycopg。前端依赖由 `web/` 独立管理。
- 配置读取统一经过 `server/config.py`，按 [server/config.example.yaml](server/config.example.yaml) 补齐本地缺失项。新增配置键时同步更新模板和配置模型，模板中的密码和 API Key 留空。本地配置、虚拟环境和运行数据不提交到 Git。

- 已发布的标准日文件通过 h5netcdf 校验坐标、通过 h5py 读取数值窗口。外部原件继续经过 netCDF4 解码和预处理。发布时在 `PUBLISH_LOCK` 下原子替换，成功后使源目录索引失效。不能持有发布锁等待写入锁。
- 原生点值、原生块、面积加权块及其 gzip 表示共用 `cache.max_mib` 的内存预算。缓存键包含文件路径、版本、时次、层、采样档和块坐标。禁止跨版本复用或缓存已打开的文件句柄。元数据索引、处理中间数组、并发响应和运行时对象另计。

- 本地预处理不依赖数据库。仅显式调用 `python -m server.datasets.register --index-source` 更新已发布源场索引，可用 `--dataset global-salinity` 限定分类。扫描失败或分类为空时保留既有索引。
- 采用单进程部署。配置在启动时读取，修改后重启服务。预报按时次和深度记录发布时间。不得用补层时间重写未修改层的历史时间，也不得跨起报时刻拼接单条曲线。

## 文件操作

- 文本文件默认统一使用 UTF-8 和 LF。Python 文件和函数采用 `snake_case`，类采用 `PascalCase`。
- 使用补丁或编辑器修改文件。禁止使用 PowerShell 替换、编辑、写入或转码文件。
- 删除时一次只操作一个明确的文件路径。需要批量删除文件或目录时，先停止并取得用户许可。禁止擅自使用递归删除命令。
- 用户仅要求提供命令时，只给命令，由用户执行。仅要求创建目录时，保留空目录，不添加占位文件。
