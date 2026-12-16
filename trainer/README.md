# zlb 离线训练机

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

## 目录

| 路径 | 用途 |
|---|---|
| `src/` | 配置模板、命令入口、数据下载、训练、选模及导出 |
| `tests/` | 配置初始化、数据隔离、输入编码和断点恢复测试 |
| `datasets/` | 两个变量的训练、验证和测试日文件 |
| `work/download/` | 下载临时文件和写入锁 |
| `work/<run>/` | status.json、metrics.jsonl、锁和评估报告 |
| `output/<run>/` | 五份循环检查点、手动备份、冻结权重和导出文件 |

训练机复用服务的全球网格校验、原生层匹配、日文件命名、压缩发布和 zlb 输入编码。运行目录、模型产物、下载凭据与本地配置均不提交。

## 选模与导出

以下示例要求已保存对应轮次。每轮训练结束后，`pair-1.pt` 到 `pair-5.pt` 循环覆盖。需要长期保留时，在轮换前使用 `archive` 单独复制。建议先对比验证误差，再冻结权重，最后只测试选定的组合。

```powershell
.\trainer\train.cmd archive 22 23 24
.\trainer\train.cmd assess valid compare 22 23 24 22+23+24
.\trainer\train.cmd assess freeze selected 22+23+24 23
.\trainer\train.cmd assess test selected
.\trainer\train.cmd export selected
```

`freeze` 先指定温度再指定盐度，`+` 表示等权平均同一训练过程的网络参数。命令生成 `output/<run>/selected.pt`。导出时逐个对比 PyTorch 和 ONNX Runtime 输出，生成 `output/<run>/selected/global-temperature.onnx` 与 `global-salinity.onnx`。已有同名产物不会覆盖。导出不会自动替换服务的模型。

训练机测试可在已安装训练依赖的环境执行 `trainer\.venv\Scripts\python.exe -m unittest discover -s trainer/tests`。
