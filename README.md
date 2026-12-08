# Ocean Temperature and Salinity Field Monitoring and Forecasting Platform (OTSFP)

轻量级海洋温盐分析平台，目标是从 NetCDF 文件导入温度和盐度，按原生深度层查看、分析并短期预测。目前已提供 FastAPI 服务、YAML 配置和 PostgreSQL 环境检查。

## 启动后端

项目使用 `uv` 作为包管理器，需要先安装 uv 才可允许！

准备好 uv 后，在仓库根目录运行对应命令：

| 环境 | 命令 |
| --- | --- |
| Windows | `.\start.cmd` |
| Linux、macOS 或 Git Bash | `sh ./start.sh` |

启动脚本会创建或复用 Python 3.12 虚拟环境，安装并检查 [后端依赖](requirements.txt)。首次启动会从[配置模板](server/config.example.yaml)生成根目录的 `config.yaml`。在其中填写数据库连接信息；修改 `server.host` 或 `server.port` 后重启生效。

客户端统一请求 `/api/v1/` 下的接口。默认可打开 [Swagger 文档](http://127.0.0.1:8000/docs) 在线调试，或访问[状态接口](http://127.0.0.1:8000/api/v1/status)。首页 `/` 会跳转到该状态接口。

| 请求 | 用途 |
| --- | --- |
| `GET /api/v1/health` | 检查 FastAPI 服务 |
| `GET /api/v1/health/database` | 检查 PostgreSQL 连通性 |
| `GET /api/v1/status` | 返回服务状态和 `test_table` 中 `id = 1` 的样本值；数据库检查异常时显示 `Fail` |

业务接口统一返回 JSON。例如，服务健康检查成功时返回 `{"code":0,"message":"Success","data":{"status":"ok"}}`。客户端通过 `code` 判断业务结果，从 `data` 读取数据；无数据时该字段为 `null`。错误响应保留对应的 HTTP 状态码。

## 开发指引

后端 Controller 放在 `server/api/`，业务 Service 按数据、分析、预测和智能体模块组织。前端在 `web/` 下独立开发，自行决定目录结构。开发前请阅读 [AI 协作约定](AGENT.md)；功能范围与验收标准见[项目技术方案](docs/ocean-temperature-salinity-platform-plan.md)。
