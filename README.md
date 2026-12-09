# Ocean Temperature and Salinity Field Monitoring and Forecasting Platform (OTSFP)

轻量级海洋温盐分析平台，目标是从 NetCDF 文件导入温度和盐度，按原生深度层查看、分析并短期预测。目前可通过 FastAPI 分块读取全球海域盐度，在测试地图上切换深度，缩放时自动调整采样精度。

## 启动后端

项目使用 `uv` 作为包管理器，需要先安装 uv 才可允许！

准备好 uv 后，在仓库根目录运行对应命令：

| 环境 | 命令 |
| --- | --- |
| Windows | `.\start.cmd` |
| Linux、macOS 或 Git Bash | `sh ./start.sh` |

启动脚本会创建或复用 Python 3.12 虚拟环境，安装并检查 [后端依赖](requirements.txt)。首次启动会从[配置模板](server/config.example.yaml)生成根目录的 `config.yaml`。在其中填写数据库连接信息；修改 `server.host` 或 `server.port` 后重启生效。

客户端统一请求 `/api/v1/` 下的接口。首页 `/` 跳转到 `/api/v1/health`，通过 `SELECT 1` 检查 PostgreSQL 可用性。成功返回 HTTP 200，配置或连接异常返回 HTTP 503。完整请求示例见 [API 文档](API.md)，机器可读的接口描述见 [OpenAPI JSON](http://127.0.0.1:8000/api/v1/openapi.json)。

业务接口统一返回 JSON。例如，服务健康检查成功时返回 `{"code":0,"message":"Success","data":{"status":"ok"}}`。客户端通过 `code` 判断业务结果，从 `data` 读取数据；无数据时该字段为 `null`。错误响应保留对应的 HTTP 状态码。

## 全球盐度测试页

将 `cmems_mod_glo_phy-so_anfc_0.083deg_P1D-m_1796779997291.nc` 放入 `data/raw/`，运行根目录的启动脚本，打开 [全球盐度测试页](http://127.0.0.1:8000/api/gui)。自定义监听地址时使用同一服务的 `/api/gui`。页面通过 CDN 加载 OpenLayers。首次打开显示全球表层，缩放时后端自动选择采样精度。放大已有画面可观察目标精度与块加载进度，点击海面可固定读数，查看该处当前使用的采样范围。日期、深度和色标可单独调整，重置恢复全球表层。

后端只发布 `global-salinity`。首次读元数据时准备每个日期和深度的 3×3 面积加权概览，按源版本写入 `data/derived/`；重启可复用。1×1 原生块从全球 NC 直接读取。当前全球网格的自动选级以度/CSS 像素计：从 3×3 放大至低于 0.15 时切到 1×1，从 1×1 缩小至 11/60（约 0.18333）及以上时切回 3×3。本地单数据集模式可独立测试。需要登记到已配置的 PostgreSQL 时，在项目虚拟环境中执行 `python -m server.datasets.register`，它会准备概览并在 `salinity_datasets` 表更新该数据集的元数据。

| 请求 | 返回 |
| --- | --- |
| `GET /api/v1/datasets/global-salinity/metadata` | 日期、原生深度、经纬度边界、分辨率和版本 |
| `GET /api/v1/field` | 提交版本、日期、深度、视野 `bbox` 和 `degrees_per_pixel`（每 CSS 像素的经纬度跨度），返回选定精度及块清单 |
| `GET /api/v1/field/block` | 使用清单中的 URL 下载小端 Float32 数值块 |

全球样本在位时，运行 `python -m unittest discover -s tests` 可检查原生值、加权值、极区边缘和经度接缝。

## 开发指引

后端 Controller 放在 `server/api/`，业务 Service 按数据、分析、预测和智能体模块组织。前端在 `web/` 下独立开发，自行决定目录结构。开发前请阅读 [AI 协作约定](AGENT.md)；功能范围与验收标准见[项目技术方案](docs/ocean-temperature-salinity-platform-plan.md)。
