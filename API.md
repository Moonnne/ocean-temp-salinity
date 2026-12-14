# 海洋温盐平台 HTTP API · v1

当前服务提供数据库检查、NetCDF 上传和全球温盐数据读取，共 8 个业务接口。上传使用 POST，其余使用 GET。业务路径以 `/api/v1` 开头。主机和端口取自根目录 `config.yaml` 的 `server` 配置。以下示例使用测试地址 `http://127.0.0.1:7891`，模板默认端口为 8000。

## 接口索引

| 方法 | 完整路径 | 成功结果 |
| --- | --- | --- |
| GET | `/api/v1/health` | PostgreSQL 可用性检查结果 |
| GET | `/api/v1/datasets` | 已发布的数据集列表 |
| GET | `/api/v1/datasets/types` | 可上传的数据集 ID 及其 NC 变量名 |
| POST | `/api/v1/datasets/uploads` | HTTP 202，已接收并排队的文件名 |
| GET | `/api/v1/datasets/{dataset_id}/metadata` | 数据集版本、时间、层深、坐标和编码 |
| GET | `/api/v1/field` | 视野对应的采样档位与数值块下载清单 |
| GET | `/api/v1/field/block` | 一个块的小端 Float32 二进制数据 |
| GET | `/api/v1/field/timeseries` | 原生格点的历史七天、基准日及分来源的未来七天预报 |

服务另提供 `GET /api/gui`（温盐地图 HTML 页面）和 `GET /api/v1/openapi.json`（OpenAPI 描述）。`GET /` 返回 HTTP 307，跳转到 `/api/v1/health`。

## 响应约定

JSON 使用 `application/json`。查询成功返回 HTTP 200，上传已接收返回 HTTP 202；业务成功码为 0，`message` 为 `"Success"`，`data` 的类型随接口而定。失败时通过 HTTP 状态和业务码判断原因，`data` 为 `null`。块下载成功直接返回 `application/octet-stream`，下载失败仍返回 JSON。

| HTTP | 业务码 | 含义和处理 |
| ---: | ---: | --- |
| 404 | 1000 | 未知数据集、块坐标越界或路径不存在。检查 ID 或使用最新清单中的块 URL。 |
| 405 | 1000 | 请求方法不受支持。 |
| 409 | 1000 | 源版本已变化。重新读取元数据，重新选择有效日期和深度并获取清单。 |
| 422 | 1001 | 缺少必填参数、类型错误，或违反数值约束，例如负的块行号。 |
| 422 | 1000 | 参数通过类型校验，但日期、层索引、变量、聚合因子或 bbox 不可用。 |
| 503 | 2001 | 数据库配置或连接不可用，或数据源、概览存储不可读写。具体原因见 `message`。 |
| 500 | 2000 | 未处理的服务端异常。 |

## 点位时间序列

**地图测试入口**：在 `/api/gui` 单击地图选点。悬停显示当前地图采样值；选点查询独立使用原生 1×1 格、所选 UTC 日期和实际层深。历史与预测分别绘图，基准日单列，预测按来源、方法和批次标识。缺测处断线；没有预测批次时显示空状态。再次点击可换点，“清除选点”关闭时间序列。

`GET /api/v1/field/timeseries` 的五个查询参数均必填：`dataset_id`、UTC 日期 `base_date`（YYYY-MM-DD）、`longitude`（−180～180）、`latitude`（−90～90，且在产品覆盖区内）、`depth_m`（从日元数据选择实际层深，匹配容差 0.0001 m）。即使地图显示 3×3 概览，响应也取点击位置所属的原生格。示例中的深度为表层实际深度。

```powershell
curl.exe "http://127.0.0.1:7891/api/v1/field/timeseries?dataset_id=global-temperature&base_date=2026-12-11&longitude=150&latitude=15&depth_m=0.494025"
```

成功响应示例（数值为示意，坐标已取近似值）：

```json
{"code":0,"message":"Success","data":{
  "dataset_id":"global-temperature","variable":"thetao","units":"degrees_C","depth_m":0.494025,
  "cell":{"center":[150,15],"bbox":[149.958333,14.958333,150.041667,15.041667],"factor":1},
  "history":{"dates":["2026-12-04","2026-12-05","2026-12-06","2026-12-07","2026-12-08","2026-12-09","2026-12-10"],"values":[null,27.3,27.4,null,27.2,27.1,27.2]},
  "baseline":{"date":"2026-12-11","value":27.1},
  "forecast":{"dates":["2026-12-12","2026-12-13","2026-12-14","2026-12-15","2026-12-16","2026-12-17","2026-12-18"],
    "series":[{"provider":"copernicus","method":"operational","batch_date":"2026-12-11","run_time":null,"values":[27.2,27.4,null,27.5,27.3,27.1,null]}]}
}}
```

日期与数值按下标对应。历史和基准值来自本地已发布源场；一天有多个时次时取 UTC 00:00，缺少该时次则留空。缺日、缺层、陆地、单位缺失或与所用序列单位不一致均返回 `null`。查询只读取本地数据，`copernicus.sync_forecasts` 仅控制自动下载。基准日当时没有可用预报快照时，`forecast.dates` 仍包含七个日期，`forecast.series` 为 `[]`；已有批次缺某天则对应值为 `null`。绘图时各来源独立成线。过期预报清理后不保证历史预报回放。未知分类返回 404，无效参数或超出网格返回 422。

**接入预测结果。** 日文件放在 `data/forecasts/<来源目录>/<dataset_id>/<method>/<UTC批次日期>/`。每个来源目录均包含 `global-temperature` 和 `global-salinity`。

| 来源目录 | 响应中的 `provider` | `method` 示例 |
| --- | --- | --- |
| `copernicusmarine` | `copernicus` | 官方同步固定为 `operational` |
| `algorithm` | `algorithm` | `persistence` |
| `model` | `model` | `lstm` |

**预测日文件格式。** 三类来源发布的预测日文件均使用 NetCDF（`.nc`），科学数据结构与对应温盐分类的 `data/source/` 日文件一致。算法和模型以本次输入的源日文件为模板，按以下约定写入结果。

| 内容 | 写入约定 |
| --- | --- |
| 数据变量 | 温度使用海水位温 `thetao`，盐度使用 `so`。沿用源变量的数据类型、物理单位和变量属性，只替换有效格点上的温度或盐度数值。 |
| 维度与坐标 | 保留 `(time, depth, latitude, longitude)` 的维度顺序和形状。经纬度、深度的坐标值、顺序、单位与输入一致。层数随本次输入确定。 |
| 缺测 | 保留源场的陆地和海底掩膜，沿用源变量的 `_FillValue` 与缺测编码。 |
| 时间与批次 | 将 `time` 平移到预测有效日，保留日内时次和时间编码。批次信息用已有的 NetCDF 全局属性 `available_at`、`run_time` 表达，其中 `run_time` 可选。 |

例如 `data/forecasts/model/global-salinity/lstm/2026-12-11/cmems_mod_glo_phy-so_anfc_0.083deg_P1D-m_2026_12_12.nc` 表示 12 月 11 日批次对 12 月 12 日的盐度预测。文件名与 `source` 同日同变量的文件一致。每个批次按 D+1 至 D+7 的实际有效日切片，允许缺日和补层。源场及预报的温盐变量均采用 NetCDF4 内部的 zlib 一级无损压缩与 shuffle，按单时次、单深度和最大 256×256 空间网格分块。

算法和模型可先写入批次目录内的 `.part` 临时文件，关闭后原子改名为 `.nc`（如 `result.nc`）交给预处理。启动或空闲扫描会按文件内部的 UTC 时间拆分并发布；成功后移除对应的临时输入，冲突或越出七天窗口时保留输入并记录原因。输入可提供带时区的 ISO 全局属性 `available_at` 和已知的 `run_time`；省略 `available_at` 时由预处理记录当前 UTC 时间。点查询按来源、方法和批次读取当时可用的日文件，缺失起报时间返回 `null`。

## 数据库可用性检查

`GET /api/v1/health` 无参数。接口使用当前配置连接 PostgreSQL 并执行 `SELECT 1`。该查询无需任何业务表。

```powershell
$api = 'http://127.0.0.1:7891/api/v1'
curl.exe -i "$api/health"
```

| HTTP | 条件 | 响应示例 |
| ---: | --- | --- |
| 200 | 数据库可用 | `{"code":0,"message":"Success","data":{"status":"ok"}}` |
| 503 | 配置无效、数据库连接或查询失败；消息随原因变化 | `{"code":2001,"message":"PostgreSQL check failed. Check connectivity, credentials and database name.","data":null}` |

## 数据集与元数据

### 上传全球 NetCDF

`POST /api/v1/datasets/uploads` 使用 `multipart/form-data` 请求体，必填字段为 `dataset_id` 和 `file`。

| 字段 | 类型 | 取值 |
| --- | --- | --- |
| `dataset_id` | 文本 | `global-temperature` 或 `global-salinity` |
| `filename` | 文本，可选 | 用于回显。省略时使用文件部分自带的原名，允许任意扩展名或无扩展名。 |
| `file` | 文件 | 同一个 `File` 的二进制内容。浏览器使用 `FormData` 时会自行设置 multipart 边界。 |

```powershell
$api = 'http://127.0.0.1:7891/api/v1'
$file = Get-Item -LiteralPath '.\temperature.nc'
curl.exe -i -F "dataset_id=global-temperature" --form-string "filename=$($file.Name)" -F "file=@$($file.FullName)" "$api/datasets/uploads"
```

成功为 HTTP 202，例如 `{"code":0,"message":"Success","data":{"dataset_id":"global-temperature","original_filename":"temperature.nc","filename":"f39cbbcd8a44462c8562430254ff03ac.nc","status":"queued"}}`。响应中的 `original_filename` 回显原名，`filename` 是 raw 中的临时存储名。服务按 NetCDF 内容校验并按 UTC 日期归档，成功后删除该 raw 文件，可通过元数据接口查看已发布日期。缺少必填字段、内容无效、覆盖范围、分辨率或变量不符返回 422，未知分类返回 404，请求未使用 multipart/form-data 返回 415，传输不完整返回 400，连续 60 秒未收到数据返回 408。

**`GET /api/v1/datasets/types`** 无参数。即使尚未发布任何日期，也返回已注册类型。上传表单使用 `dataset_id` 指定分类，`variable` 是对应的 NC 数据变量名。显示名称和色标由前端决定，物理单位取自当天的元数据。

```powershell
curl.exe "$api/datasets/types"
```

```json
{"code":0,"message":"Success","data":[{"dataset_id":"global-salinity","variable":"so"},{"dataset_id":"global-temperature","variable":"thetao"}]}
```

**`GET /api/v1/datasets`** 无参数。返回至少有一份通过校验的按日 NC 的分类。均为空时返回空数组。

```powershell
curl.exe "$api/datasets"
curl.exe "$api/datasets/global-salinity/metadata"
```

```json
{"code":0,"message":"Success","data":[{"dataset_id":"global-salinity","variable":"so"},{"dataset_id":"global-temperature","variable":"thetao"}]}
```

**`GET /api/v1/datasets/{dataset_id}/metadata`** 接受可选查询参数 `time`（`times` 中的 UTC 字符串），默认选择最新时次。例如 `GET /api/v1/datasets/global-temperature/metadata?time=2026-12-01T00:00:00Z`。未知 ID 返回 404，不存在的时间返回 422。客户端换日期时重新获取当日版本、深度和坐标，供后续清单与下载使用。

| 字段 | JSON 类型 | 含义或当前样本值 |
| --- | --- | --- |
| `dataset_id`、`variable` | string | `global-salinity` / `so`（实用盐度）或 `global-temperature` / `thetao`（位温） |
| `version` | string | 不透明的源版本。后续请求原样回传，文件替换后可能变化。 |
| `times` | string[] | 该目录所有日文件的 UTC 有效时间，升序 |
| `selected_time` | string | 本次元数据对应的时次 |
| `depths_m` | number[] | 向下为正的原生层深，每个日期独立；当前盐度样本约 0.494025、1.541375、2.645669 m，温度样本只有表层；数组下标即 `depth_index` |
| `units` | string | 盐度 `1e-3`，位温 `degrees_C`。保留源文件数值与单位，显示时无需再乘 0.001。 |
| `width`、`height` | integer | 原生格列数 4320、行数 2041 |
| `longitude_edges`、`latitude_edges` | number[] | 格的外沿。经度西→东递增，共 4321 项；纬度北→南递减，共 2042 项。全球经度接缝处的外沿可略小于 −180°。 |
| `available_factors`、`block_size` | integer[]、integer | `[1,3]`；标准块边长为 256 个**输出格**，边缘块可更小 |
| `crs` | string | `EPSG:4326`，地理坐标按经度、纬度使用 |
| `dtype`、`byte_order`、`nodata` | string | `float32`、`little`、`NaN`。元数据中的 `"NaN"` 是字符串，块内的缺测值是浮点 NaN。 |
| `row_order`、`col_order` | string | `north_to_south`、`west_to_east` |

## 盐度清单与下载参数

以下参数均位于查询字符串。两个接口共用前五项；另外的参数按表中接口传入。

| 接口 | 参数 | 类型与必填性 | 取值、默认与单位 |
| --- | --- | --- | --- |
| 两者 | `dataset_id` | string，必填 | 列表返回的 ID |
| 两者 | `version` | string，必填 | 当前元数据版本 |
| 两者 | `time` | string，必填 | 与 `times` 中某项完全相同，例如 `2026-12-09T00:00:00Z` |
| 两者 | `depth_index` | integer，必填 | 从 0 开始，小于 `depths_m` 长度。传索引，不传米数。 |
| 两者 | `variable` | string，可选 | 默认取数据集变量，显式指定时须匹配 `so` 或 `thetao` |
| `/field` | `bbox` | string，可选 | `west,south,east,north`，默认 `-180,-90,180,90`。经度界于 ±180°，纬度界于 ±90°，south < north。west > east 表示跨日期变更线，例如 `178,-2,-179,2`。拒绝东西相等及 west=180、east=−180。 |
| `/field` | `degrees_per_pixel` | number，必填 | 有限正数，EPSG:4326 视野每个 CSS 像素对应的度数 |
| `/field` | `previous_scale` | number，可选 | 有限正数，取上一次**目标档位改变时**的度/像素。首次请求省略。 |
| `/field` | `max_native_blocks` | integer，可选 | 正整数，限制播放预览的原生块数。省略时只按比例尺选级。 |
| `/field/block` | `factor` | integer，必填 | 清单选出的 1 或 3 |
| `/field/block` | `row`、`col` | integer，均必填 | 从 0 起的块行、块列，非负且在该档网格内 |

### GET /api/v1/field

后端根据比例尺选级。首次请求在 `degrees_per_pixel < 1/6` 时选 1×1，否则选 3×3。提供历史比例尺时，从 3×3 放大到低于 0.15 才切至 1×1；从 1×1 缩小到达到 11/60（约 0.18333）才切回 3×3。相同切片、档位和块坐标具有稳定的下载 URL。块按整块返回，可以超出请求范围；无交集时 `blocks` 为 `[]`。

若传入 `max_native_blocks`，当比例尺选中 1×1 且原生块数**超过**该值时，服务返回同一视野的 3×3 清单。预算仅针对原生块，响应中的 `factor` 和 `aggregation` 表示实际结果。测试页自动播放时传入 `max_native_blocks=32`，暂停和拖动到真实时次时恢复正常比例尺选级。选点时间序列始终读取原生值。

以下是一份局部请求的完整响应示例。示例版本来自本地样本，实际请求应从元数据获取。请求使用 `bbox=-16.51,11.40,-16.49,11.42`、`degrees_per_pixel=0.05`、表层和样本唯一时次。

```json
{
  "code": 0,
  "message": "Success",
  "data": {
    "dataset_id": "global-salinity",
    "version": "daily1-2026_12_09-64f179b-18ef71e367c966b0",
    "variable": "so",
    "time": "2026-12-09T00:00:00Z",
    "depth_index": 0,
    "factor": 1,
    "depth_m": 0.49402499198913574,
    "aggregation": "native",
    "blocks": [{
      "block_row": 3, "block_col": 7,
      "source_row_start": 768, "source_col_start": 1792,
      "source_width": 256, "source_height": 256,
      "width": 256, "height": 256,
      "bbox": [-30.708325386047363, 4.708333253860474, -9.374990463256836, 26.041666984558105],
      "url": "/api/v1/field/block?dataset_id=global-salinity&version=daily1-2026_12_09-64f179b-18ef71e367c966b0&variable=so&time=2026-12-09T00%3A00%3A00Z&depth_index=0&factor=1&row=3&col=7"
    }]
  }
}
```

`depth_m` 是选中层的实际米数。`aggregation` 为 `native` 或 `area_weighted_mean`；后者在每个 3×3 分组内按球面格面积对有限值加权，整组缺测输出 NaN。`source_*` 以原生网格计数，表示起始行列及覆盖宽高；`width/height` 以输出格计数。块的 `bbox` 给出实际外沿，`url` 相对于服务源地址，可直接下载。

### GET /api/v1/field/block

按清单中的 `url` 请求。客户端通过 `Accept-Encoding: gzip` 接受无损压缩，服务返回 `Content-Encoding: gzip`。省略该请求头或指定 `gzip;q=0` 时返回未压缩数据。两种响应均包含 `Vary: Accept-Encoding`。浏览器 `fetch().arrayBuffer()` 自动解压，命令行可用 `curl --compressed`。HTTP 200 解压后的正文为裸字节，无文件头，长度为 `width × height × 4`。局部输出格第 `r` 行、第 `c` 列的字节偏移为 `4 × (r × width + c)`。用小端 IEEE 754 Float32 解码，按行从北向南排列，NaN 代表缺测。压缩时不要使用传输层的 `Content-Length` 推断格点数。响应头为 `Cache-Control: private, max-age=31536000, immutable`，缓存应使用带版本、时次、深度与档位的完整 URL。

## 预测批次（前后端对接）

预测算法位于 `server/forecasting/`，三个模型：`persistence`（持续性基线）、`damped_trend`（阻尼趋势）、`ar1`（逐格一阶自回归）。预测结果作为**只读网格源**发布，与标准 CMEMS 日文件走相同的元数据 → 清单 → 分块链路。

> **集成现状（重要）**：`/api/v1/forecast/runs` 系列接口由 `server/api/forecasts.py` 提供，当前 main 的 `server/api/router.py` 尚未挂载该路由，需补回后前端才能查询批次列表；批次详情仍可直接读 `run.json`。
>
> 另外 main 新增的 `server/datasets/forecast_storage.py` 期望预测文件位于 `data/forecasts/{copernicus|algorithm|model}/<dataset>/<method>/<date>/*.nc`，与本模块当前输出的 `data/forecasts/<run_id>/field.nc` 布局不同，接入点位时间序列前需要对齐目录规范或做一层转换。

### 链路总览

```
NetCDF 源文件
  │  forecasting/service.py :: load_history(path)
  ▼
FieldHistory (time, depth, lat 北→南, lon 西→东, float32, NaN=缺测)
  │  persistence.predict() / damped_trend.predict() / ar1.predict()
  ▼
Forecast (horizon, depth, lat, lon)
  │  forecasting/publish.py :: _write_field() + run.json
  ▼
data/forecasts/<run_id>/field.nc  +  run.json
  │  api/datasets.py :: published_grid()  识别 run_id 不在 FIELD_TYPES 中
  ▼
/api/v1/datasets/{run_id}/metadata  →  与标准场同结构
/api/v1/field?dataset_id={run_id}&... →  与标准场同结构
```

### 批次 ID 格式

`fc-{variable}-{model}-{起报日期}-{发布时间}`，例：`fc-so-damped_trend-20261208-20261210T021156`。

这个字符串同时作为 `run_id`、`dataset_id` 和 `version` 传入所有后续接口。同一起报日期可以反复生成不同时效或不同模型的批次，互不覆盖。

### 发布命令（后端/算法侧）

```powershell
.\.venv\Scripts\python.exe -m server.forecasting.publish --nc data/raw/regional-so-2026-11-19-2026-12-08.nc --model damped_trend --horizon 3
.\.venv\Scripts\python.exe -m server.forecasting.publish --nc data/raw/regional-so-2026-11-19-2026-12-08.nc --model damped_trend --horizon 3 --register
```

第一条只写 `data/forecasts/<run_id>/`，第二条额外登记 PostgreSQL 的 `forecast_runs` 表。**未登记数据库的批次前端一样能读**，接口以 `run.json` 为准。

### run.json 结构

前端可以直接 `GET /api/v1/forecast/runs/{run_id}` 拿到这份 JSON（路由挂载后），同时也作为文件落在批次目录里。关键字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `run_id` | string | 批次 ID，前端调用时的主键 |
| `dataset_id` | string | 同 `run_id`，直接作为 `/datasets/{id}` 和 `/field` 的 `dataset_id` 参数 |
| `variable` | string | `so` 或 `thetao` |
| `model` | string | `persistence` / `damped_trend` / `ar1` |
| `params` | object | 模型超参数，例如 `{"window":10,"phi":0.5,"smooth_cells":8}` |
| `init_time` | string | 起报时刻（UTC），历史场的最后一个有效时次 |
| `horizon` | integer | 预报时效天数 |
| `times` | string[] | 各预报时效的有效时刻，长度 = `horizon`，依次为起报 + 1 至 + `horizon` 天 |
| `depths_m` | number[] | 层深数组，下标即 `depth_index` |
| `width` / `height` | integer | 网格列数、行数 |
| `created_at` | string | 发布时间（ISO 8601） |
| `metrics` | object | 按模型 → 时效（`"0"` 表示汇总）→ `{rmse, mae, bias, n, weight}` 的面积加权误差 |
| `skill` | object | 相对持续性的技能分数，正数表示优于基线，`null` 表示不可比 |
| `fallback_cells` | object | 按模型累计的 fallback 格点数，即模型拟合失败退回持续性的格点总数 |
| `origins` | integer | 回测的起报点数量 |

### 与标准场的差异（前端注意）

| 维度 | 标准 CMEMS 日文件 | 预测批次 |
| --- | --- | --- |
| `available_factors` | `[1, 3]` | **固定 `[1]`**，不生成 3×3 概览 |
| `times` 含义 | 该目录下所有日文件的有效时间 | 各预报时效的有效时间，**不包含初始场** |
| `selected_time` 取最新时 | 最新发布日期 | `times[0]`（起报 + 1 天，第 1 个预报时效） |
| `degrees_per_pixel` 行为 | 影响档位选择（factor 1 或 3） | **不影响档位**，只影响取块范围 |
| `version` | 含 `daily1-` 前缀的不透明版本号 | 与 `run_id` 相同 |
| 前端渲染 | 同上 | 同上，但可以结合 `run.json.metrics` 展示置信度 |

### 前后端契约要点（按对接时容易踩坑的顺序排列）

#### 1. 初始场不在预测输出里

`forecast.values[0]` 是起报 + **1 天**的预测，不是起报当天的观测值。如果前端要画对比图（预测 vs 初始场），初始场需要从历史 CMEMS 日文件读取，使用相同的 `dataset_id`（`global-temperature` 或 `global-salinity`）并指定 `time=init_time`。

#### 2. 纬度方向：元数据里北在前

`metadata()` 返回的 `latitude_edges` 是**北 → 南递减**，块内字节按 `row_order=north_to_south` 排列，前端渲染 `row=0` 时对应最北那一行。**不要直接读取 field.nc**，publish 写盘时把纬度翻成了升序（内部实现），但通过 API 读出来已经统一成降序了。

#### 3. NaN 代表缺测

块内 float32 NaN 是合法值，前端渲染时必须跳过 NaN 格点，不要把缺测当 0 画出来。`dtype` 字段为 `"float32"`，`nodata` 为 `"NaN"` 字符串。

#### 4. run_id 不能包含路径穿越

`load_run()` 内部会检查 `Path(run_id).name != run_id`，含 `../` 的请求直接返回 `null`，不会落盘也不会报错。前端不需要自己处理，但调试时如果 404 要先确认 ID 格式是否干净。

#### 5. fallback 格点不写入 field.nc

模型拟合失败退回持续性的格点只在 `run.json` 的 `fallback_cells` 里以**汇总计数**形式出现，不单独写回 field.nc。如果未来前端需要画"哪些格点用了 fallback"的热图，需要后端扩展 publish.py 把 `fallback` 数组也写入 NetCDF。

#### 6. field.nc 不参与 git 版本管理

`data/forecasts/` 目录在 `.gitignore` 里，所有批次都是本地生成的运行时产物，前端演示环境需要后端先 `python -m server.forecasting.publish` 生成批次。

### 前端对接示例

```powershell
$api = 'http://127.0.0.1:7891/api/v1'

# 1. 拿到批次列表（需先挂载 forecast 路由）
curl.exe "$api/forecast/runs"

# 2. 批次详情（含指标和技能分数）
curl.exe "$api/forecast/runs/fc-so-damped_trend-20261208-20261210T021156"

# 3. 把 run_id 直接当 dataset_id 取元数据（times, depths_m, 坐标）
curl.exe "$api/datasets/fc-so-damped_trend-20261208-20261210T021156/metadata"

# 4. 取分块清单；注意 available_factors 固定只有 [1]
curl.exe "$api/field?dataset_id=fc-so-damped_trend-20261208-20261210T021156&version=fc-so-damped_trend-20261208-20261210T021156&time=2026-12-09T00:00:00Z&depth_index=0&degrees_per_pixel=0.1&bbox=100,0,125,25"
```

### 算法输入/输出契约（后端内部，前端可跳过）

```python
# 输入契约：FieldHistory
FieldHistory(
    values: np.ndarray,   # shape (time, depth, lat, lon), float32, NaN=缺测
    times:  np.ndarray,   # 严格逐日递增 datetime64[s]，至少 2 天
    depths_m: np.ndarray, # 向下为正的层深
    latitude: np.ndarray, # 北 → 南严格递减
    longitude: np.ndarray,# 西 → 东严格递增
    variable: str,        # "so" 或 "thetao"
    units: str,
)

# 输出契约：Forecast
Forecast(
    values: np.ndarray,   # shape (horizon, depth, lat, lon), float32
    lead_days: np.ndarray,# [1, 2, 3, ..., horizon]
    init_time: np.datetime64,
    variable: str,
    units: str,
    model: str,
    params: dict,
    fallback: np.ndarray | None,  # shape (depth, lat, lon), True=退回持续性
)
```

入口函数 `server.forecasting.service.load_history(path)` 自动纠正坐标顺序，但调用方可通过 `bbox`、`depth_indices`、`max_days` 做裁剪。

## 完整用例：同一位置的概览与原生盐度

在服务可访问时，以下 Python 3 示例仅使用标准库。它从数据集列表获取 ID，读取元数据，模拟放大后重复查询同一位置，按清单下载块并解码。示例选择 2026-12-09 表层的 **16.5°W、11.41667°N**，不需要预先知道版本、块行列或块内偏移。

```python
import json
import struct
from urllib.parse import urlencode
from urllib.request import urlopen

origin = "http://127.0.0.1:7891"
api = "/api/v1"

def get_data(path):
    with urlopen(origin + path, timeout=60) as response:
        return json.load(response)["data"]

datasets = get_data(api + "/datasets")
dataset = next(item for item in datasets if item["variable"] == "so")
meta = get_data(f"{api}/datasets/{dataset['dataset_id']}/metadata")
lon, lat = -16.5, 11.41667
xs, ys = meta["longitude_edges"], meta["latitude_edges"]
col = next(i for i in range(meta["width"]) if xs[i] <= lon < xs[i + 1])
row = next(i for i in range(meta["height"]) if ys[i] >= lat > ys[i + 1])

query = dict(dataset_id=meta["dataset_id"], version=meta["version"],
             time=meta["selected_time"], depth_index=0, variable="so",
             bbox="-16.51,11.40,-16.49,11.42")
for scale in (0.25, 0.05):
    query["degrees_per_pixel"] = scale
    field = get_data(api + "/field?" + urlencode(query))
    factor = field["factor"]
    block = next(b for b in field["blocks"]
                 if b["source_col_start"] <= col < b["source_col_start"] + b["source_width"]
                 and b["source_row_start"] <= row < b["source_row_start"] + b["source_height"])
    with urlopen(origin + block["url"], timeout=60) as response:
        raw = response.read()
    assert len(raw) == block["width"] * block["height"] * 4
    r = (row - block["source_row_start"]) // factor
    c = (col - block["source_col_start"]) // factor
    value, = struct.unpack_from("<f", raw, 4 * (r * block["width"] + c))
    print(f"{factor}×{factor}  {field['aggregation']}  {value:.6f}")
    query["previous_scale"] = scale  # 本例的两次请求分别选中不同档位
```

当前样本预期输出为两行，分别是 `3×3  area_weighted_mean  32.174614` 和 `1×1  native  32.150967`。二进制块会将加权结果舍入为 Float32。

**错误用例。** 在已发布样本可用时，执行 `curl.exe -i "$api/datasets/unknown/metadata"`，返回 HTTP 404，正文为 `{"code":1000,"message":"Unknown dataset.","data":null}`。执行 `curl.exe -i "$api/field?dataset_id=global-salinity"` 可查看缺少清单参数时的 HTTP 422，正文为 `{"code":1001,"message":"Request validation failed.","data":null}`。
