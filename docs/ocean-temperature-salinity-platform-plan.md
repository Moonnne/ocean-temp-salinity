# 全球海洋温盐场可视化与短期预测平台技术方案

> 文档定位：项目技术选型、系统架构与实施路线参考，可作为后续开发、技术评审或 AI 编程助手的项目上下文。
>
> 版本：v1.1 · 2026-12-07
>
> 本次按轻量化需求修订实施路线。第 3 章及第 16 章保留前序调研供查阅。分辨率、层数与预测周期均为工程示例，最终以导入文件及样本验证为准。

---

## 目录

1. [项目背景与需求](#1-项目背景与需求)
2. [总体技术路线](#2-总体技术路线)
3. [公开海洋预测模型调研](#3-公开海洋预测模型调研)
4. [轻量级本地预测算法](#4-轻量级本地预测算法)
5. [全球海洋数据源](#5-全球海洋数据源)
6. [整体系统架构](#6-整体系统架构)
7. [前端地图与科学可视化](#7-前端地图与科学可视化)
8. [科学数据存储与数据量估算](#8-科学数据存储与数据量估算)
9. [导入更新与预测发布](#9-导入更新与预测发布)
10. [FastAPI 接口设计](#10-fastapi-接口设计)
11. [项目目录与预测模块抽象](#11-项目目录与预测模块抽象)
12. [技术选型清单](#12-技术选型清单)
13. [部署与预测方案决策](#13-部署与预测方案决策)
14. [预测验证与工程风险](#14-预测验证与工程风险)
15. [实施路线与验收建议](#15-实施路线与验收建议)
16. [参考资源](#16-参考资源)

---

## 1. 项目背景与需求

### 1.1 项目定位

本项目面向全球或区域海洋温盐场。用户导入已有数据后，可以在 Web 地图上查看不同时间、位置和深度的温盐值，完成基础统计，并用同一份数据生成短期预测。

预测模块以工程实用性、成熟度、维护成本和可集成性为首要考虑。

### 1.2 已明确需求

- 用户从 Web 导入温盐文件，FastAPI 负责解析、校验、查询及本地预测。导入自备样本即可完成全流程。
- 前端按变量、有效时间和实际深度显示二维温盐场。支持全球或区域规则经纬网格，显示范围取自文件。
- 基础分析提供单点查询、时间序列及当前层的有效值统计，预测使用 CPU 可运行的持续性和阻尼趋势算法。

### 1.3 建议实现的功能

| 类别 | 功能 |
| --- | --- |
| 地图 | 二维温盐栅格、缩放、平移、经纬度定位、陆地及海底缺测透明显示 |
| 温盐场 | 温度/盐度切换、原生深度层选择、色带、单位和有效时间 |
| 科学查询 | 单点数值和同点时间序列；当前切片的极值、有效格点数和面积加权均值 |
| 预测 | 基于导入历史生成短期统计预测，区分输入场与预测场 |
| 质量 | 来源、物理量定义、掩膜、实际深度、预测起报时间和回测误差 |

### 1.4 需求边界与工程默认值

- 首版支持规则、等间距经纬网格 NetCDF。导入时从文件列出的深度中选取所需层，例如表层及一至两个较深层。选择项直接使用文件中的实际深度值。
- 单层文件也可使用。无深度轴的文件仅在元数据明确为表层时标为“表层”，深度不明时提示补充说明。各层独立分析和预测。
- 建议以逐日输入预测未来 1～3 天。历史较短时使用持续性基线，并显示所用方法。
- 全球覆盖不代表所有极区、陆地和海底以下均有有效数据。有效范围取决于来源数据网格和海陆掩膜。
- 服务器 CPU、内存和磁盘预算尚未确定，导入规模按本地样本实测设置。

## 2. 总体技术路线

### 2.1 推荐方案总览

| 模块 | 推荐技术 | 说明 |
| --- | --- | --- |
| 后端框架 | FastAPI + Uvicorn | REST API、查询、数据分发 |
| 数据输入 | 本地 NetCDF 文件 | 用户导入，Copernicus 子集可作为样本 |
| 轻量本地算法 | Persistence、阻尼趋势 | 普通 CPU，仅需已有温盐数据 |
| 科学计算 | Xarray + NumPy | 解析坐标和单位、按层切片、统计、回测 |
| 存储 | 本地文件 + PostgreSQL | 文件保存数组，数据库登记来源、路径和预测批次 |
| 前端 | Vue 3 + TypeScript + Vite | Web 客户端 |
| 地图与图表 | OpenLayers + Canvas、ECharts | 二维经纬度栅格和单点时间序列 |

### 2.2 关键决策

一次导入生成一个可查询的数据集。地图、统计和预测共用同一套变量、坐标及缺测解码逻辑。预测完成后通过同一切片接口查看结果。主流程只需应用、已有 PostgreSQL 和本地磁盘。

## 3. 公开海洋预测模型调研

本章保留原有模型比较及运行示例，供日后需求变化时查阅。当前实施与验收仅采用第 4 章的两种轻量算法。

### 3.1 横向比较

下表为前序调研所整理的公开模型配置，深度、时间步长和预测时长对应相关公开版本或示例，实际接入以下载的具体 checkpoint、网格和文档为准。空间距离为赤道附近近似值。

| 指标 | GLONET | XiHe（羲和） | WenHai（问海） | Samudra |
| --- | --- | --- | --- | --- |
| 地理范围 | 全球 | 全球 | 全球 | 全球 |
| 水平分辨率 | 0.25° | 1/12° | 1/12° | 1° |
| 约合赤道距离 | 28 km | 9 km | 9 km | 111 km |
| 标称垂直层数 | 21 | 23 | 23 | 19 |
| 标称最大深度 | 约 5274 m | 约 644 m | 约 644 m | 全深度配置 |
| 温度/盐度 | 支持 | 支持 | 支持 | 支持 |
| 海流 | 支持 | 支持 | 支持 | 支持 |
| 预测/模拟时间 | 10 天 | 1～10、20、30 天相关模型 | 10 天 | 长期模拟 |
| 时间步长 | 1 天 | 短期模型约 1 天 | 1 天 | 5 天 |
| 公开权重或模型资源 | 有 | 有 | 有 | 有 |
| 公开推理框架 | PyTorch | ONNX | ONNX | PyTorch |
| 工程接入难度 | 中等 | 较高 | 较高 | 较高 |
| 项目适用性 | 深层预报研究参考 | 上层海洋高分辨率场景较高 | 中等 | 较低 |

注意：公开模型资源不等于小模型，不保证普通 CPU 或任意消费级 GPU 能高效运行；ONNX 格式也不等于低显存。各模型一般需要固定网格、特定输入变量、归一化参数及历史时间步。不同模型的训练目标、海域覆盖及评估条件不同，不应仅凭表格认定准确性排名。

### 3.2 GLONET（Global Ocean Neural Network）

- 开发机构：Mercator Ocean International。
- 模型仓库：[Hugging Face – GLONET](https://huggingface.co/mercator-ocean/GLONET)
- 项目网站：[GLONET](https://glonet.lab.dive.edito.eu/)
- 论文：[DOI: 10.1029/2025JH000686](https://doi.org/10.1029/2025JH000686)

GLONET 是数据驱动的全球海洋预测模型，利用神经网络学习海洋状态演变规律，以较低推理成本近似传统数值模型的预测过程。支持全球三维温度、盐度、海流速度及海面高度，提供未来约 10 天的逐日结果。

**深层预测的适用条件：** 0.25° 网格与全球可视化需求匹配，标称 21 层可覆盖约 5274 m 的深海，相比前述 XiHe/WenHai 公开配置，更适合深层温盐预测。官方提供模型权重、归一化参数、网格转换资源及推理流程，可降低模型开发工作量。

前序调研记录的模型资源目录总量约 3.46 GB（包含辅助资源，不是显存用量）；权重及相关统计资源采用 CC BY 4.0，代码采用 EUPL 1.2。实际分发、修改和再部署前应核实所使用版本的许可文件。

#### 运行流程示例

下载官方资源后，在仓库根目录参考其推理说明创建环境：

```bash
micromamba create -f inference/environment.yml
micromamba activate Glonet-Inference
```

配置 Copernicus Marine 账户（仅为前序调研记录的示例，具体环境变量及认证方式需以当前脚本和 SDK 文档为准）：

```bash
export COPERNICUSMARINE_SERVICE_USERNAME="username"
export COPERNICUSMARINE_SERVICE_PASSWORD="password"
```

执行预测示例：

```bash
python inference/run_glonet_inference.py \
    --forecast-date 2026-12-01
```

官方流程通常包含两个初始化日期的数据获取、网格转换、多个深度分组的模型运行以及 NetCDF 结果输出。上述命令尚未在本项目环境执行，应核实仓库路径、CLI 参数、CUDA 和数据版本后使用。

#### 限制与待验证事项

1. 官方推理流程主要面向 CUDA/NVIDIA GPU，未确认开箱即用的 CPU 推理能力和最低显存。
2. 需要海流、海面高度等额外初始变量，不能直接仅输入温度和盐度运行。
3. 前序调研发现官方代码的深层数据列表可能重复出现 4405 m；应对照当前源码、原始网格、模型权重及输出元数据核实。这是待验证的疑点，不是已证实的模型缺陷。
4. 必须检查各深度组的输入/输出对齐、数据归一化、陆地和海底掩膜以及再网格化误差。
5. 在实际服务器上测量峰值显存、内存、单次推理时间、模型资源体积和结果质量，才能判断是否适合日常自动运行。

### 3.3 XiHe（羲和）

- 仓库：[XiHe-GlobalOceanForecasting](https://github.com/Ocean-Intelligent-Forecasting/XiHe-GlobalOceanForecasting)
- 论文：[arXiv:2402.02995](https://arxiv.org/abs/2402.02995)

XiHe 的主要优势为高分辨率全球海洋预测，公开配置约 1/12°，模型原生网格约 2041 × 4320，23 个深度层，标称最大深度约 643.57 m。公开 ONNX 资源可以通过 ONNX Runtime 或 GPU Execution Provider 推理，TensorRT 需另行确认算子支持。

适用情况：重点展示上层海洋、需要高分辨率涡旋或局部空间结构，并具有足够硬件及数据准备能力。

限制：网格大、输入输出数据量高，且上述公开配置不覆盖 1000～5000 m 深海。不同预测时长可能需要不同模型文件，需按模型说明准备相应变量和时间步。

### 3.4 WenHai（问海）

- 仓库：[WenHai](https://github.com/Cuiyingzhe/WenHai)
- 论文：[Nature Communications](https://www.nature.com/articles/s41467-025-57389-2)

WenHai 采用 Swin Transformer 等深度学习技术，并融合海气交换相关物理过程。其公开示例需额外准备大气驱动数据（前序调研记录为 8 个大气变量及 5 类海洋变量），例如风速、气温等，并提供 ONNX 推理资源。

优势是显式考虑海气相互作用及高分辨率海洋变化；不足是数据依赖更多、自动化流程更复杂，公开深度配置约 644 m。对于以可视化为核心的本项目，暂不优先接入。

### 3.5 Samudra

- 仓库：[m2lines/Samudra1](https://github.com/m2lines/Samudra1)
- 文档：[Samudra Docs](https://m2lines.github.io/Samudra/docs/)

Samudra 采用 ConvNeXt U-Net 等架构，约 1° 空间分辨率、19 个垂直层，支持全深度海洋温度、盐度、海流及海面高度模拟。其公开方案主要面向长期海洋/气候模拟，时间步长约 5 天，不是专门用于每日更新的短期业务预报。

虽然网格规模较小、深度覆盖较好，但仍需检查具体模型的强迫变量和初始化条件；不宜直接作为本项目逐日短期预测的首选。

### 3.6 模型适用条件（历史调研）

- 需要深海、全球、多日预报且可获得完整输入与 GPU：优先验证 GLONET。
- 仅需上层海洋高分辨率预报：评估 XiHe。
- 具有完整大气驱动数据且关注海气作用：评估 WenHai。
- 关注较粗网格长期模拟：评估 Samudra。
- 仅有温盐历史数据或预算有限：优先采用下一章统计方法，而不是强行修改预训练模型的输入。

## 4. 轻量级本地预测算法

### 4.1 算法对比

下表沿用原调研范围。本期实施前两项。

| 算法 | 是否需要训练/拟合 | 资源消耗（相对） | 空间关联 | 推荐定位 |
| --- | --- | --- | --- | --- |
| Persistence（持续性） | 否 | 极低 | 无 | 必须保留的基线 |
| 阻尼趋势外推 | 否，需估计近期趋势 | 极低 | 无（逐网格） | 第一版轻量预测 |
| 指数平滑 ETS | 轻量拟合 | 低 | 无（标准单序列） | 局部时间序列 |
| ARIMA | 拟合 | 中 | 无（标准单序列） | 局部分析，不宜逐全球网格拟合 |
| EOF/PCA + VAR | 拟合 | 中 | 有 | 空间相关预测研究参考 |
| EOF/PCA + Ridge | 拟合 | 中 | 有 | 正则化替代方案 |
| XGBoost | 训练 | 中 | 需构造特征 | 进阶可选 |
| ConvLSTM | 训练 | 较高 | 有 | 时空神经网络备选 |
| PredRNN | 训练 | 较高 | 有 | 时空神经网络备选 |
| SimVP | 训练 | 较高 | 有 | 时空神经网络备选 |

资源消耗取决于数据规模、分块方法、拟合次数、模型参数和硬件；表中不代表实际测量结果。后三种神经网络通常还需要自行训练或获得适用权重，不是直接可用的全球温盐预训练模型。

### 4.2 Persistence（持续性预测）

假设未来短时间内海洋状态与当前状态相同：

$$
\hat S_{t+h}(x,y,z)=S_t(x,y,z)
$$

温度预测同理。深海温盐变化通常较表层缓慢，因此持续性预测是有意义的基准；它无需训练、极低成本，可在高级模型不可用时作为回退，但不能表示海流输运、锋面移动或新出现的变化。

OceanBench 等评测体系将持续性作为重要参考。任何复杂预测算法都应与它对比，而不是只展示看起来合理的动画。

### 4.3 阻尼趋势外推

由近期数天估计每个网格的每日变化趋势，并随预测步长增加逐渐减弱趋势影响，避免无限线性外推：

$$
\hat S_{t+h}=S_t+b\sum_{i=1}^{h}\phi^i,\qquad 0<\phi\leq1
$$

- $S_t$：最新有效盐度场。
- $b$：最近若干天的日变化趋势，可用线性回归或稳健差分估计。
- $\phi$：阻尼系数，通过历史回测确定；当 $\phi=1$ 时退化为线性趋势外推。
- $h$：未来第几天。

例如当前盐度 34.800、每日趋势 +0.025、阻尼系数 0.8 时：

| 预测天数 | 预测盐度（示例） |
| --- | ---: |
| +1 | 34.820 |
| +2 | 34.836 |
| +3 | 34.849 |
| +4 | 34.859 |
| +5 | 34.867 |
| +6 | 34.874 |
| +7 | 34.879 |

以上仅为模拟输入的算法演示，并非真实海洋盐度预报。深海盐度需按数据源标注实际定义与单位。

可以使用 NumPy 或 Xarray 对整个网格批量计算。保持 NaN/海陆掩膜，不跨陆地或海底填充值，并按不同深度进行参数验证。必要时对异常趋势进行稳健处理，不应任意裁剪掉真实极值。

### 4.4 EOF/PCA + VAR/Ridge（调研备查）

EOF（Empirical Orthogonal Function，经验正交函数）是海洋学和气象学常用的空间降维方法，一般可以通过 PCA 或 SVD 实现。将高维温盐场转换为少量空间模式及其时间系数，再以 VAR（向量自回归）或带正则化的回归模型预测系数。

```mermaid
flowchart TD
    A[历史全球温盐场] --> B[掩膜、季节异常、纬度面积加权]
    B --> C[EOF / PCA 空间降维]
    C --> D[低维时间系数]
    D --> E[VAR / Ridge 预测未来系数]
    E --> F[逆变换并重建空间温盐场]
    F --> G[恢复背景场与掩膜、质量校验]
    G --> H[输出未来 1 至 7 天预测]
```

原调研记录的拟合流程如下。

1. 获取规则网格、连续时间的历史温盐场，建立固定有效海洋掩膜。
2. 按深度或海盆分组，扣除适当的季节平均背景；若联合分析温盐，需对变量尺度进行标准化。
3. 对规则经纬网格进行面积加权（例如 EOF 输入采用与纬度相关的平方根面积权重）。
4. 通过随机 SVD、分块或降采样等方式拟合 EOF，初始可尝试保留 20～50 个模式，最终数量由验证误差确定。
5. 训练低维时间系数的 VAR 或 Ridge 模型，选择滞后阶数和正则化强度。
6. 新数据到达时投影到已有模式上，使用最新系数预测未来数天，无需每次重新拟合 EOF。
7. 逆变换，恢复背景场、单位和掩膜，保存预测结果。
8. 周期性评估是否需要重新拟合，防止数据分布变化导致误差增大。

依赖示例：

```bash
pip install numpy scipy scikit-learn statsmodels xarray dask
```

此方案比逐网格趋势外推更能利用空间相关性；但它是经典方法的工程组合，并非已经预训练好的通用全球海洋预测模型，需要一定量历史数据拟合，也不保证满足真实海洋动力学、盐量守恒或海气交换约束。高分辨率全球 EOF 的首次拟合也可能消耗大量内存，应先使用粗网格和有限深度层进行验证。

### 4.5 推荐实现顺序

先用 Persistence 验证输入和输出的时间、深度及掩膜，再对同一原生层的连续逐日样本估计阻尼趋势。起报格点缺测时输出缺测；窗口内有效历史不足时采用该点的持续性结果，并记录回退情况。第 4.4 节仅保留方法背景。

## 5. 全球海洋数据源

### 5.1 Copernicus Marine Service（样本来源）

- [官方数据中心](https://data.marine.copernicus.eu/)
- [Copernicus Marine Toolbox 文档](https://toolbox-docs.marine.copernicus.eu/)

Copernicus Marine 提供全球温度、盐度、海流、海面高度等规则网格产品，支持 Python SDK、CLI 以及科学数据的按需访问。

#### Global Ocean Physics Analysis and Forecast

- 产品：[GLOBAL_ANALYSISFORECAST_PHY_001_024](https://data.marine.copernicus.eu/product/GLOBAL_ANALYSISFORECAST_PHY_001_024/description)
- 全球约 1/12° 分辨率，50 个标准深度层，每日更新，并提供未来约 10 天三维海洋预报。
- 用途：最新分析场、日常可视化、模型初始化、官方预报展示和对照。
- 分析场并非纯传感器测量，而是海洋模式与观测资料同化的网格结果；应与真正的观测数据、未来预报分别标识。

#### Global Ocean Physics Reanalysis（GLORYS12）

- 产品：[GLOBAL_MULTIYEAR_PHY_001_030](https://data.marine.copernicus.eu/product/GLOBAL_MULTIYEAR_PHY_001_030/description)
- 从 1993 年开始的长期历史再分析产品，约 1/12° 分辨率、50 个垂直层。最新可用日期受产品发布周期影响，不能假设与实时分析场同步。
- 用途：历史可视化、EOF/VAR 等模型拟合、回测、气候平均场及误差评估。
- 许多公开 AI 海洋模型使用这类数据训练，但不同版本、网格和变量不一定能直接互换。

### 5.2 Argo（辅助观测来源）

- [Argo 官方网站](https://argo.ucsd.edu/)
- [Copernicus 全球现场观测产品](https://data.marine.copernicus.eu/product/INSITU_GLO_PHYBGCWAV_DISCRETE_MYNRT_013_030/description)

Argo 剖面浮标提供实际温度、盐度和深度相关观测。常规 Argo 通常覆盖约 2000 m，Deep Argo 的覆盖范围更深，但并非处处都有观测。可用于前端观测点、温盐剖面展示及模型独立验证（注意资料可能已被同化到分析场，不一定完全独立）。

由于浮标分布不均、观测时间不连续，不能直接替代完整全球规则网格；如需从离散观测重建场，需要额外客观分析或同化方法，不属于本项目第一版范围。

### 5.3 样本下载示例（可选，独立于导入流程）

```bash
pip install copernicusmarine
```

```python
import copernicusmarine

copernicusmarine.subset(
    dataset_id="cmems_mod_glo_phy-so_anfc_0.083deg_P1D-m",
    variables=["so"],
    minimum_depth=0,
    maximum_depth=2000,
    start_datetime="2026-12-01",
    end_datetime="2026-12-02",
    output_filename="salinity.nc",
    output_directory="./data/raw",
)
```

前序调研记录的对应温度数据集 ID：

```text
cmems_mod_glo_phy-thetao_anfc_0.083deg_P1D-m
```

示例使用固定日期和特定深度范围，不能覆盖全部深海。正式运行时应通过数据集元数据获取最新有效数据、变量名称、数据版本、时间覆盖和原生深度；上述 ID 和 SDK 参数尚未联调，可能随产品升级而变化。

### 5.4 数据规范化建议

- 经纬度：统一经度范围（如 `[-180, 180)`），处理跨日期变更线、网格重复端点和纬度方向。
- 深度：识别长度单位及正方向，转换为向下为正的米数，保留原生层及原始坐标。
- 时间：统一 UTC，分别记录数据有效时间、发布时间、预测起报时间和预测时效。
- 温度与盐度：保留 CF 元数据、单位、物理量定义（例如位温、实用盐度或绝对盐度）；不要混用不同定义。
- 缺失值：识别 `_FillValue`、NaN、陆地及海底掩膜，严禁跨岸线无条件插值。
- 网格：验证一维经纬坐标、间距及维度顺序。经度重排、纬度翻转时同步重排数值和掩膜。遇到曲线网格等不支持的输入，指出具体坐标问题。
- 质量：检查坐标、时间、数值范围、缺失比例及版本完整性。

导入时先识别温度、盐度及其坐标，读取 CF 缺测标记后解码 `scale_factor` 和 `add_offset`。检查单位、时间顺序和重复时次，展示解析出的变量、日期及原生层供确认。允许只含一种变量的样本，按实际可用变量提供功能。变量含义、单位或坐标无法识别时返回字段名和原因，校验通过后才登记为可用。

## 6. 整体系统架构

前后端分离，解析、分析与预测作为同一 FastAPI 应用内的 Python 模块运行。浏览器按选择请求一个时间、一个变量、一个原生层。

```mermaid
flowchart LR
    U[用户上传 NetCDF] --> A[FastAPI 导入与校验]
    A --> F[本地 NetCDF]
    A --> P[PostgreSQL 元数据]
    F --> S[按层统计与 CPU 预测]
    S -->|预测结果| F
    S -->|批次状态| P
    P --> Q[FastAPI 查询]
    F --> Q
    Q --> W[二维地图和时间序列]
```

### 6.1 模块职责

| 模块 | 责任 |
| --- | --- |
| 导入与解析 | 检查变量、单位、时间、坐标和掩膜，登记有效输入 |
| 分析与预测 | 按原生层计算切片统计、点序列及逐日预测 |
| 存储与查询 | 通过 PG 定位本地文件，读取请求的切片或点值 |
| 智能问答 | 通过只读工具读取已发布数据回答自然语言问题，按会话保留上下文，不触达导入、同步与预测 |
| Web | 切换数据集、变量、时间和深度，绘图并显示来源 |

## 7. 前端地图与科学可视化

### 7.1 地图库选择

采用 Vue 3 + OpenLayers，在 EPSG:4326 的二维地图上叠加 Canvas 栅格。保持地图和规则网格使用同一经纬坐标系，缩放时使用最近邻显示。


### 7.2 温盐场正确渲染方式

温盐场本质是规则多维标量网格，不是散点密度数据。不应为数百万网格创建 Marker，也不应把整个规则场转换成大量 GeoJSON Feature 或普通点密度 Heatmap。

服务端返回当前二维切片及经纬网格元数据。前端按格点数值查色，将无效格点的 alpha 设为 0。第一行像素对应最北纬度，图像边界取最外侧格点中心加减半个网格间距，纬度边界限于两极。点选按同一网格定位并返回实际格点坐标、数值和单位。

经度统一到 `[-180°, 180°)`，同步移动数据列、移除重复端点。跨日期变更线的区域切片按实际覆盖拆成两段绘制。保留岸线、海底及原有缺测，不跨缺测格点平滑着色。


### 7.3 科学色带

推荐 [cmocean](https://github.com/matplotlib/cmocean) 的海洋科学专用颜色映射，避免使用随意的彩虹色带或导致视觉误判的配色。

| 色带 | 用途 |
| --- | --- |
| `thermal` | 海洋温度（低温至高温） |
| `haline` | 海洋盐度（低盐度至高盐度） |
| `deep` | 水深（浅海至深海） |
| `balance` | 温盐异常、预测差值（以零为中心的发散色带） |

将色带采样为前端查色表。比较同一变量的不同时间、深度或预测结果时固定色标范围，图例标明变量、单位、上下限、超范围颜色及缺测符号。

### 7.4 图表与交互

采用 ECharts 展示选中格点在同一深度的时间序列，缺测处断线，预测段标明起报时间。切片统计仅使用有效格点。规则等间距经纬网格的区域均值按格点面积加权，可用纬度余弦近似；同时列出有效格点数、最小值和最大值。整层缺测时显示“无有效数据”。

## 8. 科学数据存储与数据量估算

### 8.1 存储原则

温盐场天然是多维数组：

```text
temperature[time, depth, latitude, longitude]
salinity[time, depth, latitude, longitude]
```

不要把每个经纬度、深度、时间对应的温盐值逐行写入 PostgreSQL；会产生海量记录和索引，且不利于科学计算中的批量切片操作。

| 技术 | 主要职责 | 推荐级别 |
| --- | --- | --- |
| 本地文件系统 | 保存导入的 NetCDF 和按批次生成的预测 NetCDF，按需读取切片 | 默认 |
| PostgreSQL | 保存来源、变量、实际深度、有效时间、文件路径和批次状态 | 默认 |
| Redis（现有 Docker 实例） | 实测出现重复热点查询时，短暂缓存统计结果 | 可选 |
| MinIO（低带宽） | 按需在空闲时段备份完整文件，恢复到本地后使用 | 可选 |

导入文件保留一份，解析后直接按坐标读取。查询和预测均使用本地文件；Redis 缓存失效时由应用查询 PG 和本地文件，MinIO 离线时照常工作。

### 8.2 理论数据量

采用南纬 80° 至北纬 90°（170° 纬度跨度）的近似全球规则网格，经度 360°，不重复经度端点：

$$
N_x=\operatorname{round}(360/r),\quad N_y=\operatorname{round}(170/r)+1
$$

$$
B=N_xN_yN_zN_tN_vb
$$

其中 $r$ 为角度分辨率，$N_z$ 为深度层数，$N_t$ 为时间切片数，$N_v$ 为变量数，$b$ 为每个数值所占字节（Float32 为 4，Float64 为 8，16 位量化为 2）。以下使用十进制 MB/GB。

例如 0.5° 网格含 720 × 341 个格点。单变量、单层、一个时次的 Float32 切片约 0.98 MB；温盐两变量、三个可用层合计约 5.89 MB/天。层数取决于输入。整份导入文件的磁盘占用应按实测大小计算，另计预测结果和写入时的临时空间。

### 8.3 元数据设计建议

数据库只存储数据集描述和索引，不存储全部网格数值。可从以下逻辑实体开始：

| 表 | 建议字段 |
| --- | --- |
| `datasets` | ID、来源、数据类型、变量及单位、网格与深度、时间范围、本地路径、文件摘要 |
| `forecast_runs` | ID、输入数据集 ID、方法和参数、起报时间、时效、本地结果路径、状态及错误信息 |

数据集以 ID 查询，预测以批次 ID 查询。列表仅展示校验成功的文件，最近可用批次可按成功时间查询。

## 9. 导入更新与预测发布

1. 用户上传文件并确认变量和层。后端按第 5.4 节检查内容，标明失败原因；重复导入相同文件及选层时复用已有记录。
2. 用户选择已导入的数据、预测方法及时效，应用在本机串行计算。将结果写入同一磁盘的临时文件，重新打开核对坐标、单位、掩膜和预期时次。
3. 校验成功后将文件移至该批次的正式路径，随后在 PG 事务中登记为可用。失败时保留此前成功批次，页面显示失败原因并允许重试。

## 10. FastAPI 接口设计

### 10.1 核心接口

客户端统一请求 `/api/v1/` 下的资源。`GET /api/v1/health` 检查 PostgreSQL 可用性。已实现的数据接口见 [API 文档](../API.md)。下表为规划中的业务接口。

| 方法 | 路径 | 功能 |
| --- | --- | --- |
| POST | `/api/v1/datasets/import` | 上传 NetCDF，返回待确认的导入 ID、解析结果或字段错误 |
| POST | `/api/v1/datasets/import/{id}/confirm` | 确认变量及选层，登记可查询的数据集 |
| GET | `/api/v1/datasets` | 获取可用数据集及来源 |
| GET | `/api/v1/datasets/{id}/metadata` | 时间、深度、网格、变量、单位、掩膜信息 |
| GET | `/api/v1/field` | 查询时间、深度、变量对应的网格切片 |
| GET | `/api/v1/point` | 指定坐标的温盐值 |
| GET | `/api/v1/statistics` | 返回指定变量、时间、原生层的有效数、极值和面积加权均值 |
| GET | `/api/v1/timeseries` | 指定位置、深度的历史和预测时间序列 |
| GET | `/api/v1/forecast/runs` | 预测批次、来源、模型和起报时间 |
| GET | `/api/v1/forecast/runs/{id}` | 获取批次状态、输入及结果信息 |
| POST | `/api/v1/admin/forecast/run` | 管理员手动触发预测任务 |

智能问答已实现为 `POST /api/v1/assistant/chat`：请求 `message` 与可选 `session_id`，模型只能调用只读工具读取已发布数据，会话上下文按 `session_id` 存在进程内存，细节见 [API 文档](../API.md)。

### 10.2 网格查询示例

```http
GET /api/v1/field?run_id=example-run&variable=salinity&depth=100&time=2026-12-08
```

输入场以 `dataset_id` 定位，预测场以 `run_id` 定位。只接受选定的原生层，层值不存在时返回可用深度列表。服务端返回 Float32 二进制切片，配套元数据给出单元中心、步长、行序和缺测编码。点值、统计和时间序列使用 JSON。

业务接口的 JSON 响应遵循 [API 协作约定](../AGENT.md)，顶层固定包含 `code`、`message`、`data`。以下示例为元数据响应中的 `data`，深度和有效时间均为演示值。

```json
{
  "variable": "salinity",
  "source": "local_forecast",
  "model": "damped_trend",
  "run_id": "example-run",
  "init_time": "2026-12-07T00:00:00Z",
  "valid_time": "2026-12-08T00:00:00Z",
  "lead_days": 1,
  "depth_m": 100,
  "depth_sampling": "native",
  "grid": {
    "width": 1440,
    "height": 681,
    "longitude_start": -180,
    "latitude_start": -80,
    "longitude_step": 0.25,
    "latitude_step": 0.25,
    "crs": "EPSG:4326"
  },
  "encoding": {
    "dtype": "float32",
    "byte_order": "little",
    "dimension_order": ["latitude", "longitude"],
    "nodata": "NaN"
  }
}
```

元数据还应给出文件中的变量定义和单位，以及对应切片的 URL。二进制响应使用 `application/octet-stream`。导入和预测限制单次文件大小、时次数和层数，超过实测容量时提示用户选择较小子集。

## 11. 项目目录与预测模块抽象

### 11.1 参考目录结构

根目录是后端启动目录。`server/api/` 注册 HTTP Controller，解析、统计和预测分别放在 `server/datasets/`、`server/analysis/` 和 `server/forecasting/`。前端团队在 `web/` 内组织地图、图表和侧栏。完整示范文件树见 [AI 协作约定](../AGENT.md)。

本地导入文件进入 `data/raw/`，预处理后按日发布到 `data/source/`。预报保存到 `data/forecasts/<来源>/<温盐分类>/<方法>/<UTC批次日期>/`。来源分为 `copernicusmarine`、`algorithm` 和 `model`，每批按未来七个有效日切片。上传内容和数据库凭据不提交到 Git。

### 11.2 统一预测接口

```python
from abc import ABC, abstractmethod

import xarray as xr


class OceanForecastModel(ABC):
    @abstractmethod
    def predict(
        self,
        data: xr.Dataset,
        horizon: int = 3,
    ) -> xr.Dataset:
        """返回未来若干天的全球海洋预测数据。"""
        raise NotImplementedError
```

持续性和趋势函数共用上述输入输出约定。调用前校验输入的时间间隔、可用深度及历史长度。

建议统一输出至少包含 `time`、`depth`、`latitude`、`longitude` 坐标，温度、盐度变量及各自单位、掩膜、起报时间、模型版本和输入来源。

## 12. 技术选型清单

### 12.1 后端

| 技术 | 职责 |
| --- | --- |
| FastAPI + Uvicorn | 文件导入、参数校验、数据查询及预测入口 |
| SQLAlchemy + PostgreSQL 驱动 | 连接已有 PG，登记数据集和预测批次 |

### 12.2 科学数据处理与预测

| 技术 | 职责 |
| --- | --- |
| NumPy | 数值数组与向量化计算 |
| Xarray | 带坐标的多维海洋数据处理 |
| netCDF4 | NetCDF 文件读写 |

### 12.3 前端

| 技术 | 职责 |
| --- | --- |
| Vue 3 | Web 应用框架 |
| TypeScript | 类型安全 |
| Vite | 构建工具 |
| OpenLayers + Canvas | 二维经纬度地图及温盐切片 |
| Apache ECharts | 单点温盐时间序列 |

### 12.4 基础设施

| 技术 | 职责 |
| --- | --- |
| PostgreSQL | 元数据、文件定位、预测批次 |
| 本地文件系统 | 输入及预测 NetCDF |
| Redis / MinIO | 按需使用已有实例，分别用于短期缓存及低频备份 |
| Docker Compose | 容器部署时按需使用 |

## 13. 部署与预测方案决策

### 13.1 按数据条件选型

单台 CPU 主机运行 Web 静态资源和 FastAPI，后端连接已有 PG，数据目录挂载在本地持久磁盘。只有一个有效时次也可导入、查看并生成持续性预测；运行阻尼趋势需要同一格点有足够的连续日数据。缺少后续参考场时，只展示预测，不报告精度。

### 13.2 硬件与成本评估

用代表性样本实测导入耗时、单层切片大小、一次预测耗时、内存峰值及可用磁盘。优先缩短时间范围、选取少量原生层或导入区域子集。

## 14. 预测验证与工程风险

### 14.1 预测效果验证

参考 [OceanBench](https://oceanbench.edito.eu/) 的海洋预报评估思路，按变量、深度、地理区域和预测时效进行比较。

按时间顺序滚动回测，每次仅用起报时已知的样本估计趋势，预留后续日期用于检验。将各时效（如 +1～+3 天）的预测与同一变量、原生层、格点及有效时间的参考场配对，并在相同样本上与 Persistence 比较。

常用指标：

$$
\mathrm{MAE}=\frac{1}{n}\sum_{i=1}^{n}|\hat y_i-y_i|
$$

$$
\mathrm{RMSE}=\sqrt{\frac{1}{n}\sum_{i=1}^{n}(\hat y_i-y_i)^2}
$$

全球规则经纬度场建议使用面积加权，并仅统计共同有效海洋掩膜内的网格；如果计算深度综合指标，需要明确垂直权重。可增加平均偏差、相对 Persistence 的技能分数等。温度和盐度应分别评估，避免混合不同单位的数值。

参考数据优先使用一致的再分析/分析场，条件允许时对照 Argo 观测。比较时应区分“相对于参考分析场的误差”和“相对于实际观测的误差”，不能将官方预报直接当成真值。

### 14.2 主要风险和缓解措施

| 风险 | 影响 | 建议措施 |
| --- | --- | --- |
| 文件元数据缺失或网格不支持 | 图层可能定位错误 | 导入前显示具体字段或坐标错误 |
| 有效历史过短 | 趋势估计不可靠 | 回退至持续性并注明方法 |
| 大文件超出内存 | 导入或预测失败 | 按时次、选定层读取，并依据实测限制单批规模 |
| 海岸或海底插值错误 | 生成虚假海洋值 | 固定掩膜、掩膜感知重映射、质量检查 |
| 极区及日期变更线渲染问题 | 全球地图显示不完整 | 验证地图投影、经度环绕和纹理映射 |
| 预测、分析、观测混淆 | 用户误判数据真实性 | 明确来源、起报时间、有效时间及预测标识 |
| 模型许可及数据使用条款 | 分发或署名不合规 | 核实对应版本许可，保留数据来源和署名 |
| 结果写入中断 | 查询到残缺切片 | 校验文件后再登记，失败批次显示错误 |

### 14.3 本次调研的验证边界

本文继承前序调研中的模型配置与链接，未重新访问全部网页核实 2026-12-07 当天的仓库和产品变化。模型深度、资源大小、许可、脚本路径、数据集 ID 及依赖版本均应在开发时再次核对。本文没有实际运行任何海洋模型或完成精度测试，不能证明 GLONET 或 EOF + VAR 在本项目的数据和硬件环境下已经达到可部署水平。

## 15. 实施路线与验收建议

### 阶段一：导入、解析与基础分析

- 从浏览器导入一份包含温盐、多个时次、至少两个实际深度和缺测格点的 NetCDF 样本。解析后选择两个原生层，分别检查显示的深度、单位和时间。
- 对照原文件核查指定格点的温盐序列。用小切片手工核算有效数、极值及面积加权均值；整层缺测时应提示无有效数据。用单层文件验证导入和查询，用坐标缺失的文件验证错误提示。

### 阶段二：二维温盐场可视化

- 地图按变量、时间和深度逐片加载。以东西、南北数值明显不同的样本网格，核对四角格点中心的位置、颜色和点选值，验证纬度翻转、经度重排及跨 180° 接缝。
- 在两个深度分别抽查海岸、海底以下和有效海洋格点。无效格点须透明且查询返回缺测；有效格点颜色须对应固定色标，点值须与源数据解码值在 Float32 舍入精度内一致。

### 阶段三：本地短期预测与回测

- 用逐日样本生成持续性和阻尼趋势预测。逐层核对起报日、有效日、单位和掩膜，使用常量序列核查持续性结果，使用已知斜率序列核查趋势结果。
- 留出最后若干天作为参考，分别列出温度、盐度在各层和各时效的 MAE、RMSE、有效样本数及持续性基线。历史不足时核查回退标识，无配对样本时显示无法评估。
- 仅连接 PG 和本地数据目录，走通导入、查询、预测和结果展示。模拟一次写入失败，确认此前成功批次仍可读取。

### 最终推荐

采用现有 FastAPI、Vue 3 技术路线，以 Xarray 和 NumPy 处理本地 NetCDF，PG 保存索引，OpenLayers 绘制二维切片。交付以用户导入的样本能完成上述三个阶段为准。

## 16. 参考资源

以下为前序调研资源及相关技术官方入口。模型和数据产品的配置应以正式接入时的版本为准。

### 16.1 海洋模型与评估

- GLONET：[模型与推理资源](https://huggingface.co/mercator-ocean/GLONET) · [项目网站](https://glonet.lab.dive.edito.eu/) · [论文](https://doi.org/10.1029/2025JH000686)
- XiHe：[官方仓库](https://github.com/Ocean-Intelligent-Forecasting/XiHe-GlobalOceanForecasting) · [论文](https://arxiv.org/abs/2402.02995)
- WenHai：[官方仓库](https://github.com/Cuiyingzhe/WenHai) · [论文](https://www.nature.com/articles/s41467-025-57389-2)
- Samudra：[官方仓库](https://github.com/m2lines/Samudra1) · [文档](https://m2lines.github.io/Samudra/docs/)
- OceanBench：[开放评测平台](https://oceanbench.edito.eu/)

### 16.2 海洋数据源

- [Copernicus Marine Service 数据中心](https://data.marine.copernicus.eu/)
- [Global Ocean Physics Analysis and Forecast](https://data.marine.copernicus.eu/product/GLOBAL_ANALYSISFORECAST_PHY_001_024/description)
- [Global Ocean Physics Reanalysis（GLORYS12）](https://data.marine.copernicus.eu/product/GLOBAL_MULTIYEAR_PHY_001_030/description)
- [Copernicus Marine Toolbox 文档](https://toolbox-docs.marine.copernicus.eu/)
- [Argo 官方网站](https://argo.ucsd.edu/)
- [Copernicus 全球现场观测产品](https://data.marine.copernicus.eu/product/INSITU_GLO_PHYBGCWAV_DISCRETE_MYNRT_013_030/description)

### 16.3 开发工具与库

| 领域 | 官方资源 |
| --- | --- |
| 后端 | [FastAPI](https://fastapi.tiangolo.com/) · [Uvicorn](https://www.uvicorn.org/) · [APScheduler](https://apscheduler.readthedocs.io/) |
| 科学计算 | [NumPy](https://numpy.org/) · [SciPy](https://scipy.org/) · [Xarray](https://docs.xarray.dev/) · [Dask](https://docs.dask.org/) |
| 数据格式 | [Zarr](https://zarr.dev/) · [NetCDF](https://www.unidata.ucar.edu/software/netcdf/) · [COG](https://www.cogeo.org/) |
| 重映射 | [xESMF](https://xesmf.readthedocs.io/) · [Rasterio](https://rasterio.readthedocs.io/) |
| 模型 | [scikit-learn](https://scikit-learn.org/) · [statsmodels](https://www.statsmodels.org/) · [PyTorch](https://pytorch.org/) · [ONNX Runtime](https://onnxruntime.ai/) |
| 前端 | [Vue](https://vuejs.org/) · [MapLibre GL JS](https://maplibre.org/projects/gl-js/) · [OpenLayers](https://openlayers.org/) · [deck.gl](https://deck.gl/) · [CesiumJS](https://cesium.com/platform/cesiumjs/) · [ECharts](https://echarts.apache.org/) |
| 科学色带 | [cmocean](https://github.com/matplotlib/cmocean) |
| 部署 | [PostgreSQL](https://www.postgresql.org/) · [Docker Compose](https://docs.docker.com/compose/) · [Caddy](https://caddyserver.com/) · [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/) |

---

*文档结束。*
