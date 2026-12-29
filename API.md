# 海洋温盐平台 HTTP API · v1

当前服务提供数据库检查、NetCDF 上传、全球温盐数据读取和自然语言对话，共 13 个业务接口。上传和对话使用 POST，其余使用 GET。业务路径以 `/api/v1` 开头。主机和端口取自根目录 `config.yaml` 的 `server` 配置。以下示例使用测试地址 `http://127.0.0.1:7891`，模板默认端口为 8000。

## 接口索引

| 方法 | 完整路径 | 成功结果 |
| --- | --- | --- |
| GET | `/api/v1/health` | PostgreSQL 可用性检查结果 |
| GET | `/api/v1/datasets` | 已发布的源场数据集列表 |
| GET | `/api/v1/forecasts` | 预报来源、方法、有效时次和分时版本 |
| GET | `/api/v1/datasets/types` | 可上传的数据集 ID 及其 NC 变量名 |
| POST | `/api/v1/datasets/uploads` | HTTP 202，已接收并排队的文件名和任务 ID |
| GET | `/api/v1/datasets/uploads/{upload_id}` | 查询预处理进度和结果 |
| GET | `/api/v1/datasets/{dataset_id}/metadata` | 数据集版本、时间、层深、坐标和编码 |
| GET | `/api/v1/field` | 视野对应的采样档位与数值块下载清单 |
| GET | `/api/v1/field/block` | 一个块的小端 Float32 二进制数据 |
| GET | `/api/v1/field/timeseries` | 原生格点前后各七天及基准日的源场和分来源预报 |
| POST | `/api/v1/assistant/chat` | 自然语言回答、会话标识、模型名与本次工具调用记录 |
| POST | `/api/v1/assistant/chat/stream` | 同一对话的流式版本，`text/event-stream` 逐帧推送 |
| POST | `/api/v1/assistant/sessions/clear` | 清除指定会话的服务端上下文 |

`/docs`、`/redoc` 和 `/docs/oauth2-redirect` 均已关闭。服务另提供 `GET /api/v1/openapi.json`（OpenAPI 描述）。`GET /` 返回 HTTP 307，跳转到 `/dashboard`。

### 地图页面

`GET /dashboard` 和 `GET /dashboard/` 返回编译后的 HTML，支持 HEAD。脚本启动期间返回可自动刷新的 HTTP 503 准备页，构建成功后返回 HTTP 200。缺少构建产物或构建失败时返回 HTTP 503，请检查服务终端输出。

`/dashboard/assets/`、`/dashboard/osm/` 和 `/dashboard/land-10m.json.gz` 提供本地静态资源。页面和静态文件不采用业务 JSON 封装，不列入 OpenAPI。温盐数据请求仍使用 `/api/v1`。

## 响应约定

JSON 使用 `application/json`。查询成功返回 HTTP 200，上传已接收返回 HTTP 202；业务成功码为 0，`message` 为 `"Success"`，`data` 的类型随接口而定。失败时通过 HTTP 状态和业务码判断原因，`data` 为 `null`。块下载成功直接返回 `application/octet-stream`，下载失败仍返回 JSON。

| HTTP | 业务码 | 含义和处理 |
| ---: | ---: | --- |
| 400 | 1000 | 上传表单格式错误、字段重复或传输不完整。 |
| 404 | 1000 | 未知或已过期的上传 ID、未知数据集、块坐标越界或路径不存在。检查 ID 或使用最新清单中的块 URL。 |
| 405 | 1000 | 请求方法不受支持。 |
| 408 | 1000 | 上传空闲或超过传输总时限。 |
| 409 | 1000 | 源版本已变化。重新读取元数据，重新选择有效日期和深度并获取清单。 |
| 413 | 1000 | 上传请求或表单文本超过限额。 |
| 415 | 1000 | 上传需要 multipart/form-data。 |
| 422 | 1001 | 缺少必填参数、类型错误，或违反数值约束，例如负的块行号。 |
| 422 | 1000 | 参数通过类型校验，但日期、层索引、变量、聚合因子或 bbox 不可用。 |
| 429 | 1000 | 上传并发已满，请稍后重试。 |
| 503 | 2001 | 数据库或数据文件不可用，上传暂存区不可写或可用空间不足。具体原因见 `message`。 |
| 500 | 2000 | 未处理的服务端异常。 |

## 预报目录与地图

`GET /api/v1/forecasts` 按数据集、来源、方法各返回一条滚动预报序列，时次按 UTC 升序。以下查询参数均可省略，多个条件同时生效。

| 参数 | 类型 | 含义 |
| --- | --- | --- |
| `dataset_id` | string | 已注册的温盐分类。未知分类返回 404 |
| `provider` | string | `copernicus`、`algorithm` 或 `model` |
| `method` | string | 方法目录名，区分大小写，例如 `operational` |

首次请求保留响应头 `ETag`。用同一组查询参数再次请求时，可通过 `If-None-Match` 原样回传该值。目录未变返回 HTTP 304，无正文，客户端继续使用上一次结果。进程内发布主动刷新目录，外部变动通常在下一次 5 秒检查时可见。

没有匹配项时返回空数组。仅有预报的分类也会列出，前端可对两个目录的 `dataset_id` 取并集。以下展示一个只有一天可用的序列，ID 和版本为示意值。

```json
{
  "code": 0,
  "message": "Success",
  "data": [{
    "dataset_id": "global-salinity", "variable": "so",
    "provider": "copernicus", "method": "operational",
    "forecast_id": "fc_123456789012345678900123",
    "times": ["2026-12-12T00:00:00Z"],
    "versions": {"2026-12-12T00:00:00Z": "fc_123456789012345678900123-daily2-2026_12_12-1234567890abcdef12345678"}
  }]
}
```

- `times` 只包含实际存在的预报有效时次。同一来源和方法对相同日期的更新替换原值，`forecast_id` 保持不变，变化的日文件使用新的 `versions[time]`。不同来源、方法或变量独立存储。
- `forecast_id` 是后端返回的不透明标识。元数据、视野清单和块请求均可带此参数。省略时只读源场。传入时仅访问对应数据集的指定序列。序列过期或与数据集不符返回 404，序列缺少指定时次返回 422，版本冲突返回 409。遇到更新应重新获取目录和元数据。
- 设 T 为 UTC 今天。预报目录覆盖 T−7 至 T+7。保留昨天对今天的预报，今天只更新 T+1 至 T+7。新文件未就绪时仍可读取旧值。启动、每小时及自动同步时清理早于 T−7 的已发布预报。源场独立保留。
- 地图默认将最近源场之后的预报接入同一条时间轴。重叠日期优先显示源场，切换“仅预报”可查看历史预测值。预报目录通过 ETag 轮询刷新。

### 读取一个预报块并对比原生格点

以下示例在浏览器的同源页面运行。它使用目录中的真实标识、有效时次和深度，并检查首个块的解码长度。

```javascript
async function readForecast() {
  const api = '/api/v1';
  async function get(path, params = {}) {
    const response = await fetch(api + path + '?' + new URLSearchParams(params));
    const result = await response.json();
    if (!response.ok || result.code !== 0) throw Error(result.message);
    return result.data;
  }
  const [series] = await get('/forecasts', {dataset_id: 'global-salinity'});
  if (!series) return '暂无盐度预报';
  const {dataset_id, forecast_id, times, versions} = series;
  const time = times[0];
  const frame = {dataset_id, forecast_id, time};
  const meta = await get('/datasets/' + dataset_id + '/metadata', {forecast_id, time});
  if (versions[time] !== meta.version) throw Error('请刷新序列目录');
  const manifest = await get('/field', {
    ...frame, version: meta.version, depth_index: 0,
    bbox: '149,14,151,16', degrees_per_pixel: 0.01
  });
  const block = manifest.blocks[0];
  const response = await fetch(block.url);
  if (!response.ok) throw Error((await response.json()).message);
  const bytes = await response.arrayBuffer();
  if (bytes.byteLength !== block.width * block.height * 4) throw Error('块长度错误');
  const point = await get('/field/timeseries', {
    dataset_id, forecast_id, base_date: new Date().toISOString().slice(0,10),
    longitude: 150, latitude: 15, depth_m: meta.depths_m[0]
  });
  return {firstCell: new DataView(bytes).getFloat32(0, true), comparison: point.comparison};
}
readForecast().then(console.log).catch(console.error);
```

## 点位时间序列

**地图测试入口**：在 [地图页面](web/README.md) 的 `/dashboard` 入口单击地图选点。悬停显示当前地图采样值；选点查询独立使用原生 1×1 格、所选 UTC 日期和实际层深。源场和预报各自成线，基准日也分别保留两者的数值，预报按来源和方法标识。缺测处断线；没有预测序列时显示空状态。再次点击可换点，“清除选点”关闭时间序列。

`GET /api/v1/field/timeseries` 需要五个参数，包括`dataset_id`、UTC 日期 `base_date`（YYYY-MM-DD）、`longitude`（−180～180）、`latitude`（−90～90，且在产品覆盖区内）、`depth_m`（从日元数据选择实际层深，匹配容差 0.0001 m）。即使地图显示 3×3 概览，响应也取点击位置所属的原生格。示例中的深度为表层实际深度。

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
  "source_after":{"dates":["2026-12-12","2026-12-13","2026-12-14","2026-12-15","2026-12-16","2026-12-17","2026-12-18"],"values":[27.1,27.5,27.6,null,null,null,null]},
  "forecast_history":{"dates":["2026-12-04","2026-12-05","2026-12-06","2026-12-07","2026-12-08","2026-12-09","2026-12-10","2026-12-11"],
    "series":[{"forecast_id":"fc_987654321098765432100123","provider":"copernicus","method":"operational","values":[null,null,null,null,null,27.06,27.18,27.14]}]},
  "forecast":{"dates":["2026-12-12","2026-12-13","2026-12-14","2026-12-15","2026-12-16","2026-12-17","2026-12-18"],
    "series":[{"forecast_id":"fc_987654321098765432100123","provider":"copernicus","method":"operational","values":[27.2,27.4,null,27.5,27.3,27.1,null]}]}
}}
```

`history`、`baseline` 与 `source_after` 分别为前七天、基准日和后七天已有的源场，`forecast_history` 为前七天及基准日的已保留预报，`forecast` 为基准日后七天的预报。两个预报窗口按 `forecast_id` 匹配，每个窗口的 `dates` 与 `values` 按下标对应。历史预报只展示在有效时刻前发布的层，缺失时不以源场代填。历史与未来窗口的来源列表可能不同。误差明细仍保留迟发记录供核查。一天有多个时次时取 UTC 00:00，缺日、缺层、陆地或单位不一致返回 `null`。每个来源和方法按有效日期取最新保留值。基准日用于选择时间窗口。预报曲线使用查询时已经发布且早于各自有效时刻的最新保留值，可包含基准日以后发布的预报。不能据此重建当时的预报快照。某个窗口没有合格时次的序列在该窗口中省略。未知分类返回 404，无效参数或越界返回 422。

### 可选的历史序列对比

传入 `forecast_id` 后，`data.comparison.daily` 一次返回 15 个 UTC 日期对应的统计。每个日期使用该日和此前七天的有效配对。播放时按当前实际日期查表，插值只用于数值过渡，不计入曲线、误差或 CSV。为覆盖首帧的回溯期，`rows` 包含基准日前 14 天至后 7 天内所选序列的可用时次，受文件保留范围限制。

| 字段 | 说明 |
| --- | --- |
| `forecast_id`、`provider`、`method`、`dataset_id`、`variable` | 与预报目录中的标识一致 |
| `daily[YYYY-MM-DD]` | 含统计起始日 `start`、`count`、`units`、`mae`、`rmse`。日期键即截止日，首尾均包含。顶层同名字段为基准日的汇总 |
| `rows[]` | 按有效时次升序，含 `time`、`version`、`units`、预测值 `prediction`、同一时次的源场值 `reference`、该层的发布时间 `available_at`（缺层为 `null`）、是否提前发布 `on_time` 与有符号误差 `error` |
| `count`、`units`、`mae`、`rmse` | 有效配对数、统计单位、平均绝对误差和均方根误差。零配对时后三项均为 `null` |

仅使用同网格、同一原生层深、相同 UTC 时次且单位一致的配对。未来时次的源场值留空。`available_at` 必须严格早于有效时刻才参与统计。误差等于预报值减去源场值，缺测、迟发行的误差为 `null`。各日统计只纳入与相应窗口内首个有效配对单位一致的行。源场可能包含模式分析值，这些指标衡量与源场的一致性。

**接入预测结果。** 日文件放在 `data/forecasts/<来源目录>/<dataset_id>/<method>/`。每个来源目录均包含 `global-temperature` 和 `global-salinity`。

| 来源目录 | 响应中的 `provider` | `method` 示例 |
| --- | --- | --- |
| `copernicusmarine` | `copernicus` | 官方同步固定为 `operational` |
| `algorithm` | `algorithm` | `persistence` |
| `model` | `model` | 发布 ID，例如 `zlb-v2` |

**预测日文件格式。** 三类来源发布的预测日文件均使用 NetCDF（`.nc`），科学数据结构与对应温盐分类的 `data/source/` 日文件一致。算法和模型以本次输入的源日文件为模板，按以下约定写入结果。

| 内容 | 写入约定 |
| --- | --- |
| 数据变量 | 温度使用海水位温 `thetao`，盐度使用 `so`。沿用源变量的数据类型、物理单位和变量属性，只替换有效格点上的温度或盐度数值。 |
| 维度与坐标 | 保留 `(time, depth, latitude, longitude)` 的维度顺序和形状。经纬度、深度的坐标值、顺序、单位与输入一致。层数随本次输入确定。 |
| 缺测 | 保留源场的陆地和海底掩膜，沿用源变量的 `_FillValue` 与缺测编码。 |
| 时间与发布 | `time` 记录预报有效日。内部属性 `available_at` 和可选的 `run_time` 用于发布时间检查与防止旧输入覆盖新结果，不参与目录分组。 |

例如 `data/forecasts/model/global-salinity/zlb-v2/cmems_mod_glo_phy-so_anfc_0.083deg_P1D-m_2026_12_12.nc` 是 12 月 12 日有效的盐度预报。文件名与源场同日同变量文件一致，采用 NetCDF4、zlib 一级无损压缩和 shuffle。

本地模型使用 `provider=model`，`method` 为实际发布 ID。前端从预报目录读取可选项。以默认配置为例，可用 `GET /api/v1/forecasts?provider=model&method=zlb-v2` 查找序列。每个深度独立判断。温度和盐度必须在连续七天的同一 UTC 时次均有该原生层，且两者每天在该层均有有效海格。模型保留目标变量起报日的掩码，另一变量使用独立掩码。每个有效日一次发布本次就绪的所有层。缺层以后可补齐，客户端应按日读取实际可用层。盐度下限为零。模型与算法共用预报读取接口，无训练或推理触发接口。

算法和模型将临时文件写完后原子改名为方法目录中的 `.nc`（如 `result.nc`）。预处理按文件内的 UTC 有效日拆分，保留补层的原有发布时间。内部生成的较新起报时刻会替换旧日文件，相同起报时刻可补层。官方刷新缺少原已请求的有效层时保留旧文件。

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

成功为 HTTP 202，例如 `{"code":0,"message":"Success","data":{"dataset_id":"global-temperature","upload_id":"f39cbbcd8a44462c8562430254ff03ac","original_filename":"temperature.nc","filename":"f39cbbcd8a44462c8562430254ff03ac.nc","status":"queued"}}`。响应中的 `original_filename` 回显原名，`filename` 是 raw 中的临时存储名。服务按内容校验并按 UTC 日期归档，成功后删除对应 raw 文件。202 只表示已入队。`forecasting.allowed_sources` 单独控制源场参与自动预测的资格。上传成功不保证触发模型推理。

普通上传和本地 raw 接收 UTC 当天及以前的全球 1/12° 文件。若文件包含未来日期，整份拒绝，预报应走序列目录。深度必须有实际坐标，非负、向下、以米计，层间距须大于 0.0001 m。声明的变量单位须符合[温盐变量定义](server/datasets/field_types/)，例如位温使用 `degrees_C`，不自动将 K 换算为摄氏度。未提供变量单位的本地数据不参与点值序列或误差计算。

默认 `upload.max_mib=2048` 限制整个 multipart 请求体，文本字段各限 4096 字节。`reserve_mib=512` 为暂存盘预留空间，`max_concurrent=2` 限制每进程并发，`timeout_seconds=1800` 为传输总时限，连续 60 秒没有新数据也会超时。各字段只提交一次。

### 查询上传结果

`GET /api/v1/datasets/uploads/{upload_id}` 接收上传响应中的 UUID。保留返回的 32 位十六进制字符串即可。

```powershell
curl.exe "$api/datasets/uploads/f39cbbcd8a44462c8562430254ff03ac"
```

```json
{"code":0,"message":"Success","data":{"upload_id":"f39cbbcd8a44462c8562430254ff03ac","dataset_id":"global-temperature","status":"published","reason":null}}
```

`queued` 表示等待处理，`processing` 表示正在预处理。`published` 和 `failed` 为终态，成功后可刷新数据集目录，失败时读取 `reason`，例如 `Conflicting data`。任务查询成功均返回 HTTP 200。状态保存在当前服务进程，保留待处理任务和最近 1024 条终态，重启后原 ID 可能返回 404，留在 raw 的文件会继续参与扫描。无效 UUID 返回 422。

### 类型与已发布源场

**`GET /api/v1/datasets/types`** 无参数。即使尚未发布任何日期，也返回已注册类型。上传表单使用 `dataset_id` 指定分类，`variable` 是对应的 NC 数据变量名。显示名称和色标由前端决定，物理单位取自当天的元数据。

```powershell
curl.exe "$api/datasets/types"
```

```json
{"code":0,"message":"Success","data":[{"dataset_id":"global-salinity","variable":"so"},{"dataset_id":"global-temperature","variable":"thetao"}]}
```

**`GET /api/v1/datasets`** 无参数。返回至少有一份通过校验的源场按日 NC 的分类。均为空时返回空数组。源场目录支持 `ETag` 与 `If-None-Match`，未变返回 HTTP 304，无正文。日文件新增、替换或移除会更新标签，即使分类名称不变。

```powershell
curl.exe "$api/datasets"
curl.exe "$api/datasets/global-salinity/metadata"
```

```json
{"code":0,"message":"Success","data":[{"dataset_id":"global-salinity","variable":"so"},{"dataset_id":"global-temperature","variable":"thetao"}]}
```

**`GET /api/v1/datasets/{dataset_id}/metadata`** 可传 `forecast_id` 和 `time`（`times` 中的 UTC 字符串）。省略 `time` 时，源场默认最新时次，预报默认该序列最早可用时次。例如 `GET /api/v1/datasets/global-temperature/metadata?time=2026-12-01T00:00:00Z`。未知 ID 返回 404，不存在的时间返回 422。首次获取完整元数据，换日时可加 `include_grid=false` 省略两个边界数组。仅在 `grid_id` 相同时复用已缓存的边界，否则重新请求完整元数据。日期、版本和层深仍应逐次读取。

| 字段 | JSON 类型 | 含义或当前样本值 |
| --- | --- | --- |
| `dataset_id`、`variable` | string | `global-salinity` / `so`（实用盐度）或 `global-temperature` / `thetao`（位温） |
| `data_type` | string | `source` 或 `forecast`。预报另含目录中的身份字段及所选时次各层中最早的发布时间 `available_at` |
| `layer_available_at` | (string 或 null)[] | 仅预报，所选时次每层的发布时间，与 `depths_m` 对齐，无对应层时为 `null` |
| `grid_id` | string | 标识规范化后的全球网格，地图与点查共用格边界 |
| `version` | string | 不透明的日文件版本。后续请求原样回传，文件替换后可能变化。 |
| `times` | string[] | 源场或所选预报序列的 UTC 有效时间，升序 |
| `selected_time` | string | 本次元数据对应的时次 |
| `depths_m` | number[] | 向下为正的原生层深，每个日期独立；2026-12-09 本地温盐样本约 0.494025、186.125595、1245.291016 m；数组下标即 `depth_index` |
| `units` | string | 盐度 `1e-3`，位温 `degrees_C`。保留源文件数值与单位，显示时无需再乘 0.001。 |
| `width`、`height` | integer | 原生格列数 4320、行数 2041 |
| `longitude_edges`、`latitude_edges` | number[] | 仅 `include_grid=true`（默认）返回。经度西→东递增，共 4321 项；纬度北→南递减，共 2042 项。全球经度接缝处的外沿可略小于 −180°。 |
| `available_factors`、`block_size` | integer[]、integer | `[1,3]`；标准块边长为 256 个**输出格**，边缘块可更小 |
| `crs` | string | `EPSG:4326`，地理坐标按经度、纬度使用 |
| `dtype`、`byte_order`、`nodata` | string | `float32`、`little`、`NaN`。元数据中的 `"NaN"` 是字符串，块内的缺测值是浮点 NaN。 |
| `row_order`、`col_order` | string | `north_to_south`、`west_to_east` |

## 温盐场清单与下载参数

以下参数均位于查询字符串。两个接口共用前六项，其余参数按表中接口传入。

| 接口 | 参数 | 类型与必填性 | 取值、默认与单位 |
| --- | --- | --- | --- |
| 两者 | `dataset_id` | string，必填 | 列表返回的 ID |
| 两者 | `forecast_id` | string，可选 | 原样传入预报目录中的标识。预报清单及其块 URL 已包含该参数 |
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

若传入 `max_native_blocks`，当比例尺选中 1×1 且原生块数**超过**该值时，服务返回同一视野的 3×3 清单。`scale_factor` 是应用预算前按比例尺选出的档位。仅在它变化时更新下一次请求的 `previous_scale`，避免把预览降档当作缩放。响应中的 `factor` 和 `aggregation` 表示实际结果。测试页自动播放时传入 `max_native_blocks=32`，暂停和拖动到真实时次时恢复正常比例尺选级。选点时间序列始终读取原生值。

以下是一份局部请求的完整响应示例。示例版本来自本地样本，实际请求应从元数据获取。请求使用 `bbox=-16.51,11.40,-16.49,11.42`、`degrees_per_pixel=0.05`、表层和样本唯一时次。

```json
{
  "code": 0,
  "message": "Success",
  "data": {
    "dataset_id": "global-salinity",
    "version": "daily2-2026_12_09-99e3f428f292f24d4dd92e28",
    "variable": "so",
    "time": "2026-12-09T00:00:00Z",
    "depth_index": 0,
    "factor": 1,
    "scale_factor": 1,
    "depth_m": 0.49402499198913574,
    "aggregation": "native",
    "blocks": [{
      "block_row": 3, "block_col": 7,
      "source_row_start": 768, "source_col_start": 1792,
      "source_width": 256, "source_height": 256,
      "width": 256, "height": 256,
      "bbox": [-30.70833333333333, 4.708333333333336, -9.375, 26.041666666666664],
      "url": "/api/v1/field/block?dataset_id=global-salinity&version=daily2-2026_12_09-99e3f428f292f24d4dd92e28&variable=so&time=2026-12-09T00%3A00%3A00Z&depth_index=0&factor=1&row=3&col=7"
    }]
  }
}
```

`depth_m` 是选中层的实际米数。`aggregation` 为 `native` 或 `area_weighted_mean`；后者在每个 3×3 分组内按球面格面积对有限值加权，整组缺测输出 NaN。`source_*` 以原生网格计数，表示起始行列及覆盖宽高；`width/height` 以输出格计数。块的 `bbox` 给出实际外沿，`url` 相对于服务源地址，可直接下载。

### GET /api/v1/field/block

按清单中的 `url` 请求。客户端通过 `Accept-Encoding: gzip` 接受无损压缩，服务返回 `Content-Encoding: gzip`。省略该请求头或指定 `gzip;q=0` 时返回未压缩数据。两种响应均包含 `Vary: Accept-Encoding`。浏览器 `fetch().arrayBuffer()` 自动解压，命令行可用 `curl --compressed`。HTTP 200 解压后的正文为裸字节，无文件头，长度为 `width × height × 4`。局部输出格第 `r` 行、第 `c` 列的字节偏移为 `4 × (r × width + c)`。用小端 IEEE 754 Float32 解码，按行从北向南排列，NaN 代表缺测。压缩时不要使用传输层的 `Content-Length` 推断格点数。响应头为 `Cache-Control: private, max-age=31536000, immutable`，缓存应使用带版本、时次、深度与档位的完整 URL。

## 自然语言对话

`POST /api/v1/assistant/chat` 把问题交给 `assistant.model` 指定的模型，模型只能通过下列只读工具读取已发布数据。对话不写文件、不触发同步或预测，服务端仅在内存中保存最近的问答用于多轮衔接。

### 请求

| 字段 | 类型 | 必填 | 含义 |
| --- | --- | --- | --- |
| `message` | string | 是 | 本轮问题，去除首尾空白后 1 到 4000 字符 |
| `session_id` | string | 否 | 会话标识，32 位小写十六进制。不传则新建会话，响应会返回新的 `session_id` |
| `history` | array | 否 | 记忆开启且服务端没有该会话记录时使用，最多 20 条。元素为 `{role, content}`，`role` 取 `user` 或 `assistant`，`content` 为 1 到 4000 字符 |

请求体为 `application/json`，出现未声明字段时返回 HTTP 422。

### 响应

`data` 的结构如下。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `reply` | string | 模型的最终中文回答 |
| `model` | string | 本次使用的模型名 |
| `session_id` | string | 本次会话标识，后续请求带上它即可沿用上文 |
| `tool_calls` | array | 按执行顺序记录 `{call_id, name, arguments, ok, duration_ms, summary}`；`ok` 为 false 表示工具返回了错误，模型会据此改写回答 |
| `usage` | object \| null | 最后一次 Responses 请求的 token 用量，缺失为 null，不累计工具轮次 |
| `blocked` | boolean | 仅在与平台无关的请求被拦截时出现并取 true；此时 `tool_calls` 为空、`usage` 为 null |

与温盐数据无关的请求（写代码、翻译、写作、闲聊、其它领域知识）在调用上游模型前直接拦截，返回 `code` 为 0、`blocked` 为 true 和一段固定提示，不消耗 API 额度，也不写入会话记忆。拦截只覆盖明显越界的请求，其余问题由提示词约束模型说明能力边界。

### 会话记忆

同一 `session_id` 的连续提问会自动携带上文，客户端不必重复回传 `history`。记忆只存在当前进程内存：`assistant.memory_messages` 控制每个会话保留的消息条数（默认 20，设为 0 关闭记忆），`assistant.session_ttl_seconds` 控制空闲回收时间（默认 1800 秒）；进程最多保留 200 个会话，问答缓存预算约 8 MiB，触及任一上限时优先回收最久未用的会话。重启服务或换 `session_id` 即开始新对话，历史不落库。

```bash
# 第一轮：返回 session_id，记下它
curl.exe -s http://127.0.0.1:7891/api/v1/assistant/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"帮我看看南海的水温"}'

# 第二轮：带上 session_id，直接说“换成下面一层”即可，不必重复位置和日期
curl.exe -s http://127.0.0.1:7891/api/v1/assistant/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id":"9a1c2d3e4f5061728394a5b6c7d8e9f0","message":"换成下面一层，就看今天"}'
```

### 工具

| 工具 | 参数 | 返回 |
| --- | --- | --- |
| `list_datasets` | 无 | 数据集 ID、NC 变量名及源场发布状态 `published` |
| `dataset_metadata` | `dataset_id`，可选 `time`、`forecast_id` | 版本、单位、最近 20 个 UTC 时次、原生深度层、网格尺寸；预报序列附带来源、方法和发布时间 |
| `list_forecast_series` | 可选 `dataset_id`、`provider`、`method` | 最多 10 个有效序列的标识、来源、方法与有效时次 |
| `point_timeseries` | `dataset_id`、`longitude`、`latitude`，可选 `base_date`、`depth_m`、`forecast_id` | 基准日及前后各七天的源场和多来源预报。指定 `forecast_id` 时返回基准日及此前七天的误差统计和有效配对，省略播放用的其他日期统计 |

助手工具省略 `base_date` 时使用最新已发布源场日，省略 `depth_m` 时取所选日期最浅的原生层。显式传入 `depth_m` 时必须使用原生层实际米数。此规则仅用于助手工具，地图时序接口的必填参数不变。工具参数按白名单校验：未知参数、含路径字符的标识符和越界坐标直接拒绝。工具结果超过 6000 字符时返回带 `truncated: true` 的 JSON 错误，单轮最多执行 12 次工具调用（`assistant.max_rounds` 控制工具循环轮数），随后强制模型基于已有结果作答。

```bash
curl.exe -s http://127.0.0.1:7891/api/v1/assistant/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"2026-12-20 东经120度、北纬20度表层的温度和未来三天预报是多少？"}'
```

响应示例（`tool_calls` 与 `usage` 依实际调用而定）。

```json
{
  "code": 0,
  "message": "Success",
  "data": {
    "reply": "……",
    "model": "deepseek-ai/DeepSeek-V4.1-Flash",
    "session_id": "9a1c2d3e4f5061728394a5b6c7d8e9f0",
    "tool_calls": [{"call_id": "1", "name": "point_timeseries", "duration_ms": 47.21, "summary": "源场 8 天 · 3 条预报序列", "arguments": {"dataset_id": "global-temperature", "base_date": "2026-12-20", "longitude": 120.0, "latitude": 20.0, "depth_m": 0.494025}, "ok": true}],
    "usage": {"input_tokens": 1774, "output_tokens": 330, "total_tokens": 2104}
  }
}
```

助手密钥为空、Responses 路径无效、`server/assistant/prompts.yaml` 无法加载，或同步请求的上游不可达、拒绝请求时返回 HTTP 503 和业务码 `2001`；参数校验失败返回 HTTP 422 和业务码 `1001`。

### 流式对话

`POST /api/v1/assistant/chat/stream` 沿用 `/chat` 的请求体，额外接受可选布尔字段 `resume`（默认 false）。响应为 `text/event-stream`，业务帧形如 `data: {"type": ...}\n\n`。等待上游响应期间，FastAPI 可发送以 `:` 开头的 SSE 保活注释。客户端应按 SSE 协议解析事件，忽略保活注释。

| `type` | 含义 |
| --- | --- |
| `delta` | 回答增量，`text` 为本次新增文本，按顺序拼接即完整回答 |
| `history_required` | 当 `resume=true`、服务端记忆开启、没有可用上下文且请求未带历史时，单独发出此终止帧，不调用模型。客户端只重试一次，带上 `history` 并关闭 `resume` |
| `retry` | 正在等待重试。示例为 `{"type":"retry","attempt":1,"max_retries":5,"delay_seconds":2}`。次数从 1 开始，等待时间以秒计 |
| `tool_start` | 工具开始，包含本轮内唯一的 `call_id`、工具名 `name` 和筛选后的 `arguments` |
| `tool_end` | 按 `call_id` 更新对应步骤，附带 `ok`、执行耗时 `duration_ms` 和简要结果 `summary` |
| `replace` | 用 `text` 整体替换已显示的内容，用于校正流式文字或清空中间轮文字，允许空字符串 |
| `done` | 结束帧，含 `reply`、`model` 与 `session_id`，工具记录只从 `tool_end` 收集；越界拦截时 `blocked` 为 true |
| `error` | 上游故障，`message` 可直接展示。该帧终止对话，不再发送 `done`，已收到的片段不构成完整回答 |

收到 `retry` 后保持当前 SSE 连接，显示倒计时并等待下一帧，无须重新提交问题。服务端按每次提问共享的 `assistant.max_retries` 限额重试失败的模型请求，默认为 5 次。已执行的工具结果会保留。倒计时期间断开连接会取消等待。

流式接口是 JSON 信封的例外：参数校验失败仍在建流之前返回 HTTP 422 与 `{code, message, data}`；`api_key` 为空返回 HTTP 503。只有收到 `done` 才应保存本轮。上游阻塞读取可能持续至收到响应或超时。

```bash
curl.exe -sN http://127.0.0.1:7891/api/v1/assistant/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"message":"南海的水温怎么样"}'
```

一次工具操作的事件示例（省略后续回答帧）。

```text
data: {"type":"tool_start","call_id":"1","name":"list_datasets","arguments":{}}

data: {"type":"tool_end","call_id":"1","name":"list_datasets","arguments":{},"ok":true,"duration_ms":6.2,"summary":"已发布 2 个源场"}
```

### 清除会话

`POST /api/v1/assistant/sessions/clear` 的 JSON 请求体只接受必填的 `session_id`（32 位小写十六进制）。成功时返回 HTTP 200，重复清除结果相同，格式错误时返回 HTTP 422。此操作清理当前进程的记忆，使该会话在途结果失效。客户端自行删除 IndexedDB 中的记录。

```bash
curl.exe -s http://127.0.0.1:7891/api/v1/assistant/sessions/clear \
  -H "Content-Type: application/json" \
  -d '{"session_id":"9a1c2d3e4f5061728394a5b6c7d8e9f0"}'
```

```json
{"code":0,"message":"Success","data":null}
```

### 地图联动与图卡 v1

`POST /api/v1/assistant/chat/stream` 允许客户端增加 `map_context`。不传该字段时沿用纯文本和工具帧。同步接口不接收地图上下文。

```json
{
  "message": "把视角移到中国南海",
  "session_id": "04dd3fa918d8467386ed549ff6e74526",
  "map_context": {
    "version": 1,
    "request_id": "e626182743144e5bb0c0861b2b3afde9",
    "revision": 4,
    "view": "flat",
    "datasets": ["global-temperature", "global-salinity"],
    "contours": true,
    "names": true,
    "lines": true,
    "playing": false,
    "loop": false,
    "speed": 1,
    "can_play": true,
    "providers": ["copernicus", "algorithm", "model"],
    "selected_provider": "copernicus",
    "dataset_id": "global-temperature",
    "day": "2026-12-28",
    "base_date": "2026-12-23",
    "depth_m": 0.49402499198913574,
    "point": [115, 15]
  }
}
```

| 字段 | 约束 |
| --- | --- |
| `version`、`request_id`、`revision` | 版本固定为 1，每轮使用新生成的 32 位小写十六进制请求标识，视图修订号为非负安全整数 |
| `view` | `globe` 三维或 `flat` 二维。三维省略二维选点和矩形范围 |
| `datasets` | 当前可选数据集，最多两个，取 `global-temperature`、`global-salinity`。省略表示无可切换图层 |
| `contours`、`names`、`lines` | 等值线、地名和经纬网的当前可见状态，可选布尔值 |
| `playing`、`loop`、`speed`、`can_play` | 当前播放、循环、倍率及能否开始播放。倍率取 0.25、0.5、1、2、5，其余为布尔值。can_play 仅供读取 |
| `providers`、`selected_provider` | 可见的预报来源按钮和当前选择。仅源场时列表为空。来源取 `copernicus`、`algorithm`、`model` |
| `dataset_id`、`day`、`base_date`、`depth_m` | 无有效帧时一并省略。温度或盐度数据集、当前有效帧 UTC 日期、播放窗口中心 UTC 日期、原生米数。日期格式为 YYYY-MM-DD |
| `forecast_id` | 可选。当前预报帧的序列标识，源场省略 |
| `point`、`bounds` | 可选。经纬度及西南东北边界，单位为度。问题涉及视野时才发送边界 |

海域查询 `region_info` 接受中英文海域名称 `region_id` 和布尔值 `show_on_map`。点查 `point_timeseries` 也可携带此布尔值，并支持 `start_offset`、`end_offset`，图卡区间按基准日偏移 −7 到 +7 天计算，含首尾，默认覆盖整个窗口。点查可用 `card` 独立选择 `none`（默认，不附图卡）、`series`（折线图）或 `statistics`（统计摘要）。统计仅按所选日期和单一来源的非缺测值计算最低、算术平均和最高值。

海域定位的 SSE 帧示例如下。客户端保留连接并沿用原有重试和取消流程。

```text
data: {"type":"tool_start","call_id":"1","name":"region_info","arguments":{"region_id":"南海","show_on_map":true}}

data: {"type":"tool_end","call_id":"1","name":"region_info","arguments":{"region_id":"南海","show_on_map":true},"ok":true,"summary":"南海"}

data: {"type":"delta","text":"好，带你去南海。"}

data: {"type":"done","session_id":"04dd3fa918d8467386ed549ff6e74526","request_id":"e626182743144e5bb0c0861b2b3afde9","revision":4,"model":"example","reply":"好，带你去南海。","attachments":[{"version":1,"id":"1-focus_region","call_id":"1","type":"focus_region","region_id":"南海"}]}

```

仅在成功的 `done` 上识别附件。每个附件包含 `version=1`、`call_id`、`type` 和 `id`（调用 ID 拼接连字符与类型）。按会话、本轮请求、修订号和成功工具记录校验，忽略重复及未知附件。失败、拦截或未协商时可无附件。

| 类型 | 附加字段 |
| --- | --- |
| `set_map_view` | 可选 `view`、`provider`、`dataset_id`、布尔值 `contours`、`names`、`lines`、播放状态 `playing`、循环 `loop`、数值倍率 `speed` 和成对的 `longitude`、`latitude`，至少一项。值必须与同一成功调用一致。多次调用按字段取最后一次指定值。来源和数据集须在请求及执行时可用。图钉坐标为经度 ±180°、纬度 ±90° 范围内的海洋位置，同一调用不能同时指定 `globe` |
| `focus_region` | `region_id` 指向 [海域词典](server/assistant/regions.json)。这是服务端地名匹配记录，模型无法传入任意视图边界 |
| `series_card` | `presentation` 为 `series` 或 `statistics`。`series` 沿用格点时序响应中的变量、单位、深度、格点、源场和预报，不包含 `comparison`。日期按 7+1+7 排列，`start` 是从零开始的首日下标，`span` 是天数。空值为缺测。`versions` 以 source 或预报 ID 和日期两级索引有效样本版本，`saved_at` 是 UTC 快照时间 |
| `inspect_point` | `dataset_id`、`center`、`depth_m`、`day`、可空的 `forecast_id` 和 `data_version`，与点查工具记录绑定。可独立于图卡返回，定位时复核目标日的版本和格点 |

例如请求“切换到盐度、隐藏经纬网，在西经 74° 北纬 15° 放图钉”，`set_map_view` 的参数可为 `{"dataset_id":"global-salinity","lines":false,"longitude":-74,"latitude":15}`。坐标使地图展开到二维，替换当前图钉并打开格点分析面板。聊天卡片由点查工具的 card 参数独立控制。

例如 `{"playing":true,"loop":true,"speed":2}` 以 2 倍速循环播放。省略的播放参数保持原值，重复设置同一状态不会反转开关。开始播放至少需要两个可用时间帧。

例如请求“换成算法预报”，成功工具帧与最终附件如下。浏览器复用下方预报按钮，不自动改变时间轴模式。混合模式当前显示源场时，该帧仍显示源场。仅要求返回地球时参数为 `{"view":"globe"}`，展开则为 `{"view":"flat"}`。

```text
data: {"type":"tool_end","call_id":"1","name":"set_map_view","arguments":{"provider":"algorithm"},"ok":true,"summary":"地图显示请求"}

data: {"type":"done","session_id":"04dd3fa918d8467386ed549ff6e74526","request_id":"e626182743144e5bb0c0861b2b3afde9","revision":4,"model":"example","reply":"好的。","attachments":[{"version":1,"id":"1-set_map_view","call_id":"1","type":"set_map_view","provider":"algorithm"}]}
```

每轮至多两张图卡、一个定位目标和一个显示动作。仅当本轮成功调用指向唯一的地图目标并明确指定 `show_on_map=true`，且视图未被用户改动时自动平滑定位。同一海域与其标注点合并为一个目的地，优先展示海域。单一海域和格点查询默认定位，工具省略 `show_on_map` 时后端将 true 写入工具事件。明确要求保持视角或比较多个地点时设为 false。历史记录保留快照，不持久化可执行目标。模型文字、链接和中间事件都不触发地图操作。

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
meta = get_data(f"{api}/datasets/{dataset['dataset_id']}/metadata?time=2026-12-09T00:00:00Z")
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

当前样本预期输出为两行，分别是 `3×3  area_weighted_mean  32.172375` 和 `1×1  native  32.166519`。二进制块会将加权结果舍入为 Float32。

**错误用例。** 在已发布样本可用时，执行 `curl.exe -i "$api/datasets/unknown/metadata"`，返回 HTTP 404，正文为 `{"code":1000,"message":"Unknown dataset.","data":null}`。执行 `curl.exe -i "$api/field?dataset_id=global-salinity"` 可查看缺少清单参数时的 HTTP 422，正文为 `{"code":1001,"message":"Request validation failed.","data":null}`。
