# Ocean Temperature and Salinity Field Monitoring and Forecasting Platform (OTSFP)

轻量级海洋温盐分析平台，目标是从 NetCDF 文件导入温度和盐度，按原生深度层查看、分析并短期预测。目前可通过 FastAPI 分块读取全球海域盐度，在测试地图上切换深度，缩放时自动调整采样精度。

## 快速启动

项目使用 `uv` 作为包管理器，需要先安装 uv 才可运行

准备好 uv 后，在仓库根目录运行对应命令：

| 环境 | 命令 |
| --- | --- |
| Windows | `.\start.cmd` |
| Linux、macOS 或 Git Bash | `sh ./start.sh` |

启动脚本会创建或复用 Python 3.12 虚拟环境，安装并检查 [后端依赖](requirements.txt)。首次启动会从[配置模板](server/config.example.yaml)生成根目录的 `config.yaml`。

首次启动会生成 `config.yaml`。按其中的 `server.host` 和 `server.port` 访问服务，打开 `/api/gui` 查看地图，或访问 `/api/v1/health` 检查 PostgreSQL 连接。

客户端统一请求 `/api/v1/` 下的接口。首页 `/` 跳转到 `/api/v1/health`，通过 `SELECT 1` 检查 PostgreSQL 可用性。成功返回 HTTP 200，配置或连接异常返回 HTTP 503。完整请求示例见 [API 文档](API.md)，机器可读的接口描述见 [OpenAPI JSON](http://127.0.0.1:8000/api/v1/openapi.json)。

业务接口统一返回 JSON。例如，服务健康检查成功时返回 `{"code":0,"message":"Success","data":{"status":"ok"}}`。客户端通过 `code` 判断业务结果，从 `data` 读取数据；无数据时该字段为 `null`。错误响应保留对应的 HTTP 状态码。

## 数据导入

使用 CMEMS 全球 1/12° 网格的 `.nc` 文件，可在地图页上传，也可放入对应目录：

| 数据 | NC 变量 | 本地目录 |
| --- | --- | --- |
| 实用盐度 | `so` | `data/raw/global-salinity/` |
| 海水位温 | `thetao` | `data/raw/global-temperature/` |

服务在启动和空闲时直接处理本地文件，按 UTC 日期发布到 `data/source/`。同一天可补充缺失深度层。

## 开发指引

后端接口在 `server/api/`，数据处理在 `server/datasets/`，前端在 `web/`。在项目虚拟环境中运行 `python -m unittest discover -s tests` 执行测试。参见[接口文档](API.md)和[协作规范](AGENT.md)。
