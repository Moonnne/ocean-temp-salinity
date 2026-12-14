# Ocean Temperature and Salinity Field Monitoring and Forecasting Platform (OTSFP)

轻量级海洋温盐分析平台，支持从 NetCDF 导入全球海水位温和盐度，在地图上按日期和深度查看，并选取格点对比历史数据与多来源预报。

## 快速启动

在 `/api/gui` 中，时间滑条的每一格对应一个已发布的 UTC 时次。至少有两个时次时可以播放；相隔不超过一天的相邻帧按格点数值线性插值，拖动或暂停会落到真实数据帧。跨缺日直接切换，缺测格点保持透明。

项目使用 `uv` 作为包管理器，需要先安装 uv 才可运行

准备好 uv 后，在仓库根目录运行对应命令：

| 环境 | 命令 |
| --- | --- |
| Windows | `.\start.cmd` |
| Linux、macOS 或 Git Bash | `sh ./start.sh` |

启动脚本会准备 Python 3.12 虚拟环境并安装[后端依赖](requirements.txt)。首次读取时原样复制[配置模板](server/config.example.yaml)生成 `config.yaml`。已有文件仅在缺少模板字段时修复：按模板的顺序、注释和排版补齐默认值，保留已设值及深度列表。模板以外的字段保留在文件中，运行时忽略。删除单个变量映射也会在下次读取时补回。

**地图缓存**在各服务进程的内存中按需分配。`config.yaml` 的 `cache` 段可设置空闲目标 `min_mib`（默认 32）、上限 `max_mib`（256）和空闲秒数 `idle_seconds`（60）。超过上限时优先淘汰最久未用的块，空闲超过一个周期后向目标收缩，五个周期未访问的块全部释放。两个容量都设为 0 可禁用。配置修改后重启生效。

按 `config.yaml` 中的地址和端口打开 `/api/gui`。选择数据集、日期和深度后，点击海域：地图下方会显示该原生格点的基准日值、前七天历史图和后七天分来源预测图。点击另一处可换点，换层会刷新同一位置；展开“查看每日数值”可核对具体读数。缺测日期保留空白。数据库连接状态见 `/api/v1/health`。

客户端统一请求 `/api/v1/` 下的接口。首页 `/` 跳转到 `/api/v1/health`，通过 `SELECT 1` 检查 PostgreSQL 可用性。成功返回 HTTP 200，配置或连接异常返回 HTTP 503。完整请求示例见 [API 文档](API.md)，机器可读的接口描述见 [OpenAPI JSON](http://127.0.0.1:8000/api/v1/openapi.json)。

业务接口统一返回 JSON。例如，服务健康检查成功时返回 `{"code":0,"message":"Success","data":{"status":"ok"}}`。客户端通过 `code` 判断业务结果，从 `data` 读取数据；无数据时该字段为 `null`。错误响应保留对应的 HTTP 状态码。

## 数据导入

使用 CMEMS 全球 1/12° 网格的 NetCDF 文件，可在地图页上传，也可将完整文件放入对应目录。文件名和扩展名可自定。

| 数据 | NC 变量 | 本地目录 |
| --- | --- | --- |
| 实用盐度 | `so` | `data/raw/global-salinity/` |
| 海水位温 | `thetao` | `data/raw/global-temperature/` |

服务在启动和空闲时校验文件内容，按文件内的 UTC 日期发布到 `data/source/`，同一天可补充缺失深度层。一个输入文件的全部日期成功归档后，服务删除该文件在 `raw` 中的副本。格式错误、数据冲突或写入失败时保留输入，并在日志中记录原因。

## 开发指引

**自动同步。** 在 `config.yaml` 的 `copernicus` 段填写账户，设置 `auto_sync: true` 后重启。默认每小时检查 UTC 当天的全球温盐源场，选取最接近 0、200、1200 m 的原生层。`depths_m` 可混用指定深度和闭区间，例如 `[0, {min_m: 100, max_m: 300}, 1200]` 选取表层、100–300 m 内的全部原生层及最接近 1200 m 的一层，重叠层只下载一次。仅同步源场时，同一进程在当日首次核对远端时间与层深后，若本地窗口已完整，后续检查会跳过联网。手动补录和预报刷新仍会核对远端。

额外设置 `sync_forecasts: true` 后才会自动下载未来七天的预报。`history_lookback_days` 默认 0，可设为 1–7 回补历史，或运行 `python -m server.datasets.sync --date YYYY-MM-DD` 单独补一天。格点查询始终返回 UTC 前七天、基准日及后七天的日期，缺测留空。[API 文档](API.md)

**预报存储。** `data/forecasts/` 下按来源分为 `copernicusmarine/`（官方同步）、`algorithm/`（算法预测）和 `model/`（模型预测）。各来源沿用 `<温盐分类>/<方法>/<UTC批次日期>/` 目录。算法和模型将完整的 `.nc` 放入对应批次目录，可一次提交多日。服务在启动和空闲时按有效日归档；官方预报下载完成后直接进入同一归档流程。

源场和预报都按 `cmems_mod_glo_phy-<变量>_anfc_0.083deg_P1D-m_YYYY_MM_DD.nc` 命名，温盐变量使用 `zlib + shuffle` 一级无损压缩。算法和模型沿用源场的网格、深度、单位和缺测掩膜，更新数值及预测有效日。[预测日文件格式](API.md)

后端接口在 `server/api/`，数据处理在 `server/datasets/`，前端在 `web/`。在项目虚拟环境中运行 `python -m unittest discover -s tests` 执行测试。参见[接口文档](API.md)和[协作规范](AGENT.md)。
