# 海洋温盐平台 HTTP API · v1

当前服务提供数据库可用性检查和全球实用盐度数据读取，共 5 个业务接口。所有接口均使用 `GET`，无需请求体或认证头。业务路径以 `/api/v1` 开头。主机和端口取自根目录 `config.yaml` 的 `server` 配置。以下示例使用本项目测试地址 `http://127.0.0.1:7891`，模板默认端口为 8000。

## 接口索引

| 方法 | 完整路径 | 成功结果 |
| --- | --- | --- |
| GET | `/api/v1/health` | PostgreSQL 可用性检查结果 |
| GET | `/api/v1/datasets` | 已发布的数据集列表 |
| GET | `/api/v1/datasets/{dataset_id}/metadata` | 数据集版本、时间、层深、坐标和编码 |
| GET | `/api/v1/field` | 视野对应的采样档位与数值块下载清单 |
| GET | `/api/v1/field/block` | 一个块的小端 Float32 二进制数据 |

服务另提供 `GET /api/gui`（盐度地图 HTML 页面）和 `GET /api/v1/openapi.json`（OpenAPI 描述）。`GET /` 返回 HTTP 307，跳转到 `/api/v1/health`。

## 响应约定

JSON 使用 `application/json`。成功时 HTTP 200，`code` 为整数 0，`message` 为 `"Success"`，`data` 的类型随接口而定。失败时通过 HTTP 状态和业务码判断原因，`data` 为 `null`。块下载成功直接返回 `application/octet-stream`，下载失败仍返回 JSON。

| HTTP | 业务码 | 含义和处理 |
| ---: | ---: | --- |
| 404 | 1000 | 未知数据集、块坐标越界或路径不存在。检查 ID 或使用最新清单中的块 URL。 |
| 405 | 1000 | 请求方法不受支持。 |
| 409 | 1000 | 源版本已变化。重新读取元数据，重新选择有效日期和深度并获取清单。 |
| 422 | 1001 | 缺少必填参数、类型错误，或违反数值约束，例如负的块行号。 |
| 422 | 1000 | 参数通过类型校验，但日期、层索引、变量、聚合因子或 bbox 不可用。 |
| 503 | 2001 | 数据库配置或连接不可用，或数据源、概览存储不可读写。具体原因见 `message`。 |
| 500 | 2000 | 未处理的服务端异常。 |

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

**`GET /api/v1/datasets`** 无参数。指定全球 NC 文件存在时，返回下例；文件不存在时，成功返回空数组。列表仅表示源文件存在，首次读取元数据才会检查并准备概览。

```powershell
curl.exe "$api/datasets"
curl.exe "$api/datasets/global-salinity/metadata"
```

```json
{"code":0,"message":"Success","data":[{"dataset_id":"global-salinity","variable":"so"}]}
```

**`GET /api/v1/datasets/{dataset_id}/metadata`** 只接受一个必填字符串路径参数 `dataset_id`，当前已知值为 `global-salinity`。未知 ID 返回 404。首次读取时可能需要为各切片准备 3×3 概览。下表列出成功响应 `data` 的全部字段。

| 字段 | JSON 类型 | 含义或当前样本值 |
| --- | --- | --- |
| `dataset_id`、`variable` | string | `global-salinity`、`so`（实用盐度） |
| `version` | string | 不透明的源版本。后续请求原样回传，文件替换后可能变化。 |
| `times` | string[] | UTC 有效时间，当前为 `["2026-12-09T00:00:00Z"]` |
| `depths_m` | number[] | 向下为正的原生层深，约 0.494025、1.541375、2.645669 m；数组下标即 `depth_index` |
| `units` | string | `1e-3`。保留源文件数值与单位，显示时无需再乘 0.001。 |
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
| 两者 | `variable` | string，可选 | 默认且仅支持 `so` |
| `/field` | `bbox` | string，可选 | `west,south,east,north`，默认 `-180,-90,180,90`。经度界于 ±180°，纬度界于 ±90°，south < north。west > east 表示跨日期变更线，例如 `178,-2,-179,2`。拒绝东西相等及 west=180、east=−180。 |
| `/field` | `degrees_per_pixel` | number，必填 | 有限正数，EPSG:4326 视野每个 CSS 像素对应的度数 |
| `/field` | `previous_scale` | number，可选 | 有限正数，取上一次**目标档位改变时**的度/像素。首次请求省略。 |
| `/field/block` | `factor` | integer，必填 | 清单选出的 1 或 3 |
| `/field/block` | `row`、`col` | integer，均必填 | 从 0 起的块行、块列，非负且在该档网格内 |

### GET /api/v1/field

后端根据比例尺选级。首次请求在 `degrees_per_pixel < 1/6` 时选 1×1，否则选 3×3。提供历史比例尺时，从 3×3 放大到低于 0.15 才切至 1×1；从 1×1 缩小到达到 11/60（约 0.18333）才切回 3×3。相同切片、档位和块坐标具有稳定的下载 URL。块按整块返回，可以超出请求范围；无交集时 `blocks` 为 `[]`。

以下是一份局部请求的完整响应示例。示例版本来自本地样本，实际请求应从元数据获取。请求使用 `bbox=-16.51,11.40,-16.49,11.42`、`degrees_per_pixel=0.05`、表层和样本唯一时次。

```json
{
  "code": 0,
  "message": "Success",
  "data": {
    "dataset_id": "global-salinity",
    "version": "area1-64f179b-18ef71e367c966b0",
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
      "url": "/api/v1/field/block?dataset_id=global-salinity&version=area1-64f179b-18ef71e367c966b0&variable=so&time=2026-12-09T00%3A00%3A00Z&depth_index=0&factor=1&row=3&col=7"
    }]
  }
}
```

`depth_m` 是选中层的实际米数。`aggregation` 为 `native` 或 `area_weighted_mean`；后者在每个 3×3 分组内按球面格面积对有限值加权，整组缺测输出 NaN。`source_*` 以原生网格计数，表示起始行列及覆盖宽高；`width/height` 以输出格计数。块的 `bbox` 给出实际外沿，`url` 相对于服务源地址，可直接下载。

### GET /api/v1/field/block

按清单中的 `url` 请求。HTTP 200 时正文为裸字节，无文件头，长度为 `width × height × 4`。局部输出格第 `r` 行、第 `c` 列的字节偏移为 `4 × (r × width + c)`。用小端 IEEE 754 Float32 解码，按行从北向南排列，NaN 代表缺测。响应头为 `Cache-Control: private, max-age=31536000, immutable`，缓存应使用带版本、时次、深度与档位的完整 URL。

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
             time=meta["times"][0], depth_index=0, variable="so",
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
