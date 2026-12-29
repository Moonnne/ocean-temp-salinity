# Ocean Temperature and Salinity Field Monitoring and Forecasting Platform (OTSFP)

轻量级海洋温盐分析平台，支持从 NetCDF 导入全球海水位温和盐度，在地图上按日期和深度查看，并选取格点对比历史数据与多来源预报。

## 快速启动

准备 `uv`、Node.js 22.12+ 和 npm，在仓库根目录选择对应命令。

| 环境 | 命令 |
| --- | --- |
| Windows | `.\start.cmd` |
| Linux、macOS 或 Git Bash | `sh ./start.sh` |

启动脚本会准备 Python 3.12 虚拟环境并按[版本约束](requirements.lock)安装[后端依赖](requirements.txt)。首次读取时原样复制[配置模板](server/config.example.yaml)生成 `config.yaml`。已有文件仅在缺少模板字段时修复：按模板的顺序、注释和排版补齐默认值，保留已设值及深度列表。模板以外的字段保留在文件中，运行时忽略。删除单个变量映射也会在下次读取时补回。

**地图与点值缓存**在各服务进程的内存中按需分配。`config.yaml` 的 `cache` 段可设置空闲目标 `min_mib`（默认 32）、上限 `max_mib`（256）和空闲秒数 `idle_seconds`（60）。超过上限时优先淘汰最久未用的块，空闲超过一个周期后向目标收缩，五个周期未访问的块全部释放。两个容量都设为 0 可禁用。配置修改后重启生效。

FastAPI 成功监听后，启动脚本会检查 Node.js 和 npm，按前端依赖清单及锁文件补装依赖，执行类型检查和 Vite 构建。打开服务地址下的 `/dashboard` 即可使用地图，例如 [本地地图](http://127.0.0.1:8000/dashboard)。端口以 `config.yaml` 为准，模板默认 8000。构建中页面自动刷新，失败时请查看终端日志，数据接口仍可用。

顶部星光按钮打开助手，支持隐藏、换边和调宽。调色板可切换明暗模式、预设或自定义主题及面板背景，玻璃效果默认关闭。详见[前端使用与发布](web/README.md)。

地图可连续播放源场与所选预报，拖动或暂停只落在真实时次。切换至“仅预报”可回看历史序列，也可独立浏览只有预报的数据集。选点可查看历史、分来源预报和所选序列相对源场的误差。

客户端统一请求 `/api/v1/` 下的接口。首页 `/` 跳转到 `/dashboard`。健康检查 `/api/v1/health` 通过 `SELECT 1` 检查 PostgreSQL 可用性。成功返回 HTTP 200，配置或连接异常返回 HTTP 503。完整请求示例见 [API 文档](API.md)，机器可读的接口描述见 [OpenAPI JSON](http://127.0.0.1:8000/api/v1/openapi.json)。

## 前端开发

需要热更新时可单独运行 Vite。日常使用根目录启动脚本即可。

```sh
cd web
npm ci
npm run dev
```

启动后端并打开前端终端显示的地址。开发时由 `web/vite.config.ts` 将 `/api/v1` 代理到后端，默认目标为 `http://127.0.0.1:8000`。如端口不同，在 `web/.env.local` 设置 `VITE_API_TARGET`。数据目录为空时可上传 NetCDF。按 F 切换全屏，Esc 退出。全屏不改变播放状态。左侧循环开关默认关闭，倍速菜单支持 0.25×、0.5×、1×、2× 和 5×。

- 在图层工作台切换等值线、地名和经纬网，调整变量、色表、范围和分级。首次访问显示三维地球。拖动旋转，滚轮向上或双指放大展开二维地图，点击左下角地球返回。在管理面板调整自转。
- 平滑流场在四邻格有效时先插值再着色。切到原生格点可关闭空间平滑。两种模式均按视野自动选择 1×1 或 3×3，点击图层标题旁的信息按钮查看采样档位。播放时悬停和选点读数可平滑过渡，插值会标注。
- 点击底部独立的深度按钮，在同一列刻度上点选、拖动或按 ↑ / ↓ 换层。底部日历选择 UTC 基准日，默认今天。时间轴展示前后各七天及当天可用的帧。步进、拖动和播放同步更新地图、卡片读数及图表指示器。时间轴为每个可用日期保留刻度。收起 Dock 后仍可换层，刷新后保留 Dock 折叠状态。点选海面可查看时间序列与预测，或查看该有效时次的原生格垂向剖面。历史预报以虚线和空心点表示，未来预报以实线表示。窗口内按有效日对齐源场和各来源预报。误差按当前日期及前七天的有效配对计算。插值不写入曲线、统计和导出。导出 CSV 使用当前页签的数据，缺测留空。
- 使用 Natural Earth 分级底图、可选 OSM 近海分块、六套 cmocean 色表和 OpenLayers。首次构建缺少 OSM 分块时自动下载并制图，原料约 891 MiB。设置 `OTS_OSM=local` 可跳过下载。部署时可携带完整 `web/dist/`，缺少 Node.js 或 npm 时直接使用。海域和洋流优先显示中英双语，城市仅保留首都和核心城市。温盐数据由后端提供。

在 `web/` 运行 `npm run check` 检查类型、格式和回归测试。运行 `npm run build` 生成独立的 `web/dist/`，用 `npm run preview` 预览。详见[前端开发与离线制图](web/README.md)。

## 数据导入

使用 CMEMS 全球 1/12° 网格的 NetCDF 文件，可在地图页上传，也可将完整文件放入对应目录。文件名和扩展名可自定。

| 数据 | NC 变量 | 本地目录 |
| --- | --- | --- |
| 实用盐度 | `so` | `data/raw/global-salinity/` |
| 海水位温 | `thetao` | `data/raw/global-temperature/` |

启动及后台扫描按 UTC 日发布到 `data/source/`，允许同日补层，未来日期走预报目录。全部日期成功归档后移除 raw 副本，失败保留原件。上传返回任务 ID，可在地图页查看进度。`config.yaml` 的 `upload` 段控制请求大小、预留空间、并发数和超时。共享部署时应在网关限制上传权限。

## 开发指引

**自动同步。** 在 `config.yaml` 的 `copernicus` 段填写账户，设置 `auto_sync: true` 后重启。启动时检查一次，此后默认每小时检查 UTC 当天及此前六天的全球温盐源场，选取最接近 0、200、1200 m 的原生层。`depths_m` 可混用指定深度和闭区间，例如 `[0, {min_m: 100, max_m: 300}, 1200]` 选取表层、100–300 m 内的全部原生层及最接近 1200 m 的一层，重叠层只下载一次。仅同步源场时，同一进程在当日首次核对远端时间与层深后，若本地窗口已完整，后续检查会跳过联网。已读到但全为空值的缺层默认 6 小时后再查，手动补录可立即复核。

源场和官方预报统一使用 `geoseries` 原生块，逐层读取缺失数据。每层由 Dask 并行读取，`copernicus.download_workers` 默认 8，可设为 1–10。NetCDF 写入保持串行。

额外设置 `sync_forecasts: true` 后才会自动下载未来七天的预报。`history_lookback_days` 可设为 0–7。启用温盐联合模型的任一输出时，预测要求同层连续七天温盐数据。自动同步默认至少回查配置中温盐变量的前六天。只同步当天需设为 0 并关闭 `forecasting.backfill_model_history`。运行 `python -m server.datasets.sync --date YYYY-MM-DD` 可单独补一天。[API 文档](API.md)

**本地预测。** 通过 `forecasting.models` 为各变量选择 `server/forecasting/models/releases/` 下的模型 ID，默认 `zlb-v2`。默认在地图数据、点位查询或上传请求结束 10 秒后进入调度。前台页面每 5 分钟按 ETag 检查源场和预报目录，后台标签页和播放期间暂停轮询。目录、精简元数据探测和上传进度查询不重置计时。CPU 繁忙时降速，可用内存不足时暂停。模型要求同一深度连续七天、UTC 时次和单位一致且有有效海格。共享部署可将 `forecasting.allowed_sources` 设为 `[copernicus]`。设置 `forecasting.enabled: false` 可关闭本地预测。[预报接口与点位对比](API.md)

**预报存储。** `data/forecasts/` 下按来源分为 `copernicusmarine/`（官方同步）、`algorithm/`（算法预测）和 `model/`（模型预测）。各来源使用 `<温盐分类>/<方法>/` 目录。算法和模型将完整的 `.nc` 放入对应序列目录，可一次提交多日。服务按有效日归档。每天只替换未来的同日预报，已进入当天的预报保留用于对比。三类预报保留 UTC 前七天、当天及后七天，启动及每小时清理更早的已归档预报。

源场和预报都按 `cmems_mod_glo_phy-<变量>_anfc_0.083deg_P1D-m_YYYY_MM_DD.nc` 命名，温盐变量使用 `zlib + shuffle` 一级无损压缩。算法和模型沿用源场的网格、深度、单位和缺测掩膜，更新数值及预测有效日。[预测日文件格式](API.md)

**智能问答。** `POST /api/v1/assistant/chat` 把自然语言问题交给 `assistant.model`，上游使用 OpenAI Responses API。配置 `assistant.base_url`、`assistant.model` 和 `assistant.api_key`，选择支持函数调用和流式输出的服务。可用 `assistant.responses_path` 覆盖同源请求路径。`POST /api/v1/assistant/chat/stream` 提供逐字推送。模型只能调用 `server/assistant/tools.py` 注册的工具查询海域、已发布源场和预报或请求切换地图显示，不能上传、同步、触发预测或修改配置。词表拦截明显越界的请求。启用助手后，上游服务会收到问题、相关对话历史、只读工具结果和可用的地图上下文（含选点及按需发送的视野）。助手查询单个海域或坐标时同步定位，可要求保持视野。切换预报来源等同于点击底部来源按钮。共享部署时请在网关配置鉴权和限流。助手使用 IndexedDB 保存多会话历史和可展开的工具记录。后端按需恢复上下文，进程内问答缓存预算约 8 MiB，`assistant.memory_messages` 控制每会话条数，`assistant.session_ttl_seconds` 控制空闲回收；`api_key` 为空时接口返回 503。请求与响应示例见 [API 文档](API.md)，分层与实现细节见[智能问答助手](docs/智能问答助手.md)。

后端接口在 `server/api/`，数据处理在 `server/datasets/`，对话助手在 `server/assistant/`，前端在 `web/`。在项目虚拟环境中运行 `python -m unittest discover -s tests` 执行测试。参见[协作规范](AGENT.md)。
