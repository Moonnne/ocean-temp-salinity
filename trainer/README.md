# 模型训练机

在项目根目录执行。Windows 使用 `trainer\train.cmd`，Linux 和 macOS 将示例中的入口改为 `./trainer/train.sh`。需要 uv 和 Python 3.12。启动后端不运行这些脚本，也不安装 PyTorch 或 ONNX 导出工具。

## 首次使用

```powershell
.\trainer\train.cmd init
.\trainer\train.cmd download --plan
```

`init` 创建独立的 `.venv`，从 `src/` 下的[训练配置模板](src/config.example.yaml)和[动态调参模板](src/control.example.yaml)生成缺失的 `trainer/config.yaml` 和 `trainer/control.yaml`，已有配置保持不变。编辑 `trainer/config.yaml` 中的下载账号、日期区间、实验名和训练参数。训练机不读写服务的 config.yaml。已有符合标准的日文件可放入 `trainer/datasets/<dataset_id>/`，无需填写下载凭据。检查缺项后按需下载。

```powershell
.\trainer\train.cmd download
.\trainer\train.cmd train
```

- 下载只安装数据处理依赖，可用 `--start 2026-11-01 --end 2026-11-30` 限定历史区间。下载和训练之间不要并行改写日文件。
- 训练、选模与导出命令按需安装训练依赖。uv 自动选择 PyTorch 后端。需要手动选择时可设置 `UV_TORCH_BACKEND`，例如 `cpu` 或 `cu130`。计算设备由 `device` 控制，默认优先 CUDA。
- 每个划分至少 14 天，按训练、验证、测试顺序排列，日期不得交叉。默认 730 天，约 53 GiB。训练使用完整的三层日场，深度约 0.49、186.13 和 1245.29 米。每次输入同层连续七天，直接预测未来七天。归一化统计仅来自训练期。
- 新实验请修改 `run`，训练中调整 `control.yaml` 的学习率、梯度裁剪或微批量。设置 `pause: true` 可暂停，改回 false 恢复。设置 `review_epoch` 可在指定轮保存后退出。用相同命令续训，`epochs` 是总轮数。请保留原数据、日期划分、设备、批量及步数。

## 温盐联合训练

新配置默认使用 `run: zlb-v2`，只依赖现有温盐日文件。已有配置不会自动刷新，可参照 [config.example.yaml](src/config.example.yaml) 添加以下字段。改变实验配置后请换用新的 `run`，避免混用检查点。

```yaml
run: zlb-v2
experiment:
  joint: true
  auxiliary: []
  gradient_weight: 0.15
  focus_fraction: 0.4
```

- 温度和盐度各自训练一个模型，两者都使用温盐联合输入（`joint: true`）。目标变量提供 20 个基础通道，另一变量提供 7 天数值和 7 天掩码，共 34 通道。只读取起报日及之前的辅助输入，归一化只使用训练期。各变量须按日、UTC 时次、原生网格对齐。
- 在面积加权 Smooth L1 上增加相邻有效海格的梯度误差，东西向网格间距随纬度修正并限制极区放大。训练抽样默认 60% 随机、20% 偏向锋面、15% 偏向过去一天变化大、5% 偏向海岸。定向抽样从四个候选块择优，缺少候选时回退随机。验证、测试不做定向采样。
- 可分别设置 `gradient_weight: 0`、`focus_fraction: 0` 关闭梯度损失和定向采样。验证日志和选模报告记录逐层逐日的梯度绝对误差和温盐变化相关系数。变化无方差时相关系数为 `null`。
- 新模板默认 40 轮，每变量每轮 625 步，批量 16，微批量 8。第 5 轮保存后暂停，复核后用同一命令继续。建议启动前先用 `download --plan` 检查缺项。训练日志见 `work/<run>/metrics.jsonl`。

## 海流与海面高度

仅训练机使用 [Copernicus 全球物理产品](https://data.marine.copernicus.eu/product/GLOBAL_ANALYSISFORECAST_PHY_001_024/services) 日均场。下载前在本地 `trainer/config.yaml` 配置账号。以下命令分别检查整个区间、下载一天及复查这一天。

```powershell
.\trainer\train.cmd download --plan --variables uo vo zos
.\trainer\train.cmd download --variables uo vo zos --start 2024-12-01 --end 2024-12-01
.\trainer\train.cmd download --plan --variables uo vo zos --start 2024-12-01 --end 2024-12-01
```

| 变量 | 目录 | 日文件 |
|---|---|---|
| `uo`、`vo` | `datasets/global-currents/` | 每分量单独存储，单位 m/s，按温盐的三个原生深度读取 |
| `zos` | `datasets/global-sea-level/` | 单位 m，使用一个 0 m 海面索引，各层共用，不复制为三层 |

日文件按变量和日期命名，使用 NetCDF4、zlib 和 shuffle 无损压缩。检查单位、全球网格、时间、深度、有效值及写入布局后原子发布。重复执行跳过完整日文件。计划按本地样本估算体积，实测可能随日期改变。剩余容量不足 5 GiB 时停止派发下载任务。

下载和启用是两个独立操作。未指定 `--variables` 时只检查温盐和当前实验启用的辅助变量。补齐完整日期后换一个 `run`，将 `experiment.auxiliary` 改为 `[uo, vo, zos]`。每个变量按配置顺序增加 7 个值通道和 7 个独立掩码通道，联合温盐共 76 通道。启用后缺文件或日期不齐会停止训练，不会将缺失日当作静止海水。

训练机支持多通道权重冻结和 ONNX 导出。生产服务和 `backtest` 使用同一套 34 通道温盐联合推理。

## 目录

| 路径 | 用途 |
|---|---|
| `src/` | 配置模板、命令入口、数据下载、训练、选模及导出 |
| `tests/` | 配置初始化、数据隔离、输入编码和断点恢复测试 |
| `datasets/` | 温盐与可选辅助变量的训练、验证和测试日文件 |
| `work/download/` | 下载临时文件和写入锁 |
| `work/<run>/` | status.json、metrics.jsonl、锁和评估报告 |
| `output/<run>/` | 五份循环检查点、手动备份、冻结权重和导出文件 |

训练机复用服务的全球网格校验、原生层匹配、日文件命名、压缩发布和模型输入编码。运行目录、模型产物、下载凭据与本地配置均不提交。

## 选模与导出

以下示例要求已保存对应轮次。每轮训练结束后，`pair-1.pt` 到 `pair-5.pt` 循环覆盖。需要长期保留时，在轮换前使用 `archive` 单独复制。建议先对比验证误差，再冻结权重，最后只测试选定的组合。

```powershell
.\trainer\train.cmd archive 22 23 24
.\trainer\train.cmd assess valid compare 22 23 24 22+23+24
.\trainer\train.cmd assess freeze selected 22+23+24 23
.\trainer\train.cmd assess test selected
.\trainer\train.cmd export selected --model-id ocean-demo
```

`freeze` 先指定温度再指定盐度，`+` 表示等权平均同一训练过程的网络参数。命令生成 `output/<run>/selected.pt`。导出时逐个对比 PyTorch 和 ONNX Runtime 输出，生成 `output/<run>/ocean-demo/` 下的两个 ONNX 文件和 `manifest.json`。清单记录版本、训练签名、层深、单位、入选轮次和 SHA-256。已有同名发布或导出目录时拒绝覆盖。

`--model-id` 指定完整发布 ID，省略时使用训练配置的 `run`。ID 为 1–64 位小写字母、数字、连字符或下划线，首字符为字母或数字。将符合 34 通道输入约定的完整目录部署到 `server/forecasting/models/releases/<model_id>/`，再在根配置的 `forecasting.models` 中选用该 ID，重启服务。导出带额外辅助场的实验模型不会自动增加服务的输入通道。

选模仅接受 `resunet-7-v2` 检查点。测试和导出只接受 `resunet-7-inference-v2` 冻结权重，并校验温盐权重摘要。评估以持续性预报为基准。

训练机测试可在已安装训练依赖的环境执行 `trainer\.venv\Scripts\python.exe -m unittest discover -s trainer/tests`。

## 数据核验与全场回测

训练启动时逐日核对 UTC 时次、单位、目标层和有效海格，并对日文件内容计算 SHA-256。签名包含划分日期和内容指纹，复制到其他机器时文件内容必须一致。第一次全量核验需要读取整个数据集。

`assess valid`、`freeze` 和 `test` 均核验训练时的数据划分与文件签名。独立裁块指标用于选模，按深度及时效记录 RMSE、MAE、偏差、样本数及持续性误差，持续性误差为零时技能提升记为 `null`。新冻结文件包含两组权重指纹。

回测默认按 `run` 选择已部署模型，也可以用 `--model-id` 指定。以下命令使用选定模型、默认算法和持续性基线，执行重叠融合、海陆掩膜和盐度非负约束。每个起报日向前九天到向后七天都必须在清单的测试期内。可传多个不重复日期。

```powershell
.\trainer\train.cmd backtest global-check 2026-10-15 2026-11-23
.\trainer\train.cmd backtest pacific-check 2026-11-23 --bbox 170 -30 -170 30
```

`--bbox` 按西、南、东、北指定计分区域，西经界大于东经界表示跨日期变更线。区域限制只影响计分，推理仍使用全球场。报告写入 `work/<run>/<名称>-backtest.json`，按变量、层深、时效和方法汇总。每组按纬度余弦加权，`n` 是有效格点时次数。空样本指标为 `null`。该命令使用服务推理依赖，不需要 PyTorch。

下载沿用服务的原生分块参数。若 Toolbox 的内部测速接口发生变化，可用 `$env:TRAINER_S3_METER = "0"` 关闭 S3 字节统计，日期进度仍然可用。
