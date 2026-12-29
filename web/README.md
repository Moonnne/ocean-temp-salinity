# 温盐地图前端

常规启动使用仓库根目录的 `start.cmd` 或 `start.sh`。FastAPI 监听成功后，脚本检查 Node.js 和 npm，运行 `npm install --include=dev --prefer-offline --no-save --no-audit --no-fund` 和 `npm run build`。访问同一端口的 `/dashboard`，业务请求仍走 `/api/v1`。Vite 只执行构建，不额外监听开发端口。

首页 `/` 跳转到 `/dashboard`。缺少 Node.js 或 npm 时，启动脚本可以直接使用完整的 `web/dist/`，仍需后端的 uv 和 Python 环境。已安装 Node.js 和 npm 时会扫描依赖并重新构建。直接执行 `python -m server.main` 可跳过编译，使用已有 `web/dist/`。仅部署构建产物时请将完整的 `dist/` 放在项目的 `web/` 下。

## 开发

在 `web/` 使用 Node.js 22.12+。首次安装运行 `npm ci`，开发运行 `npm run dev`，使用开发地址的根路径。默认代理地址为 `http://127.0.0.1:8000`，可在 `web/.env.local` 设置 `VITE_API_TARGET=http://127.0.0.1:7891`。不要将凭据放在前端配置里。

- `npm run check` 执行严格类型检查、Prettier 校验和测试。`npm run format` 统一源码格式。
- `npm run build` 生成 `dist/`。`npm run preview` 通过 `/dashboard/` 验证生产构建。日常构建保留已有输出。
- 正式打包运行 `npm run release`。每次在 `web/.tmp/dashboard-*` 新建独立目录，验证入口、动态分包、地图和许可，终端会打印路径。发布该目录的完整内容，保留上一版本用于回退。该命令不切换在线服务。
- 如需独立部署，在站点的 `/dashboard/` 发布整个 `dist/`，并将 `/api/v1/` 转发到后端。保留静态文件的原始路径，`.gz` 文件以原始压缩字节提供，交给浏览器的 DecompressionStream 解压。

## Vue 与主题
Vue 3 在 `#app` 挂载，首屏等待提示独立于 Vue。页面由单文件组件组成，`vue-tsc` 校验组件和 TypeScript。Pinia 管理目录快照、ETag、数据集、图层、播放、深度和助手会话。目录和会话按完整快照更新。地图实例、帧缓存、网格数组和 Worker 保留在渲染模块，避免逐像素的响应式开销。

- **地图**。全球视图按容器高度铺满，左右循环。Dock 和顶部按钮组都可收起。左侧打开图层，深度选择独立于播放 Dock，收起 Dock 仍可换层。时间条随可用宽度收缩，日期按刻度间距从水平月日切换到倾斜月日、短日号或交错日号。窄屏将播放控件放到时间条下方。基准日用 UTC 日历选择，时间轴只落在真实帧。
- **三维地球**。首次打开或重置时显示完整地球。可跨越南北极拖动，松手后惯性减速，星空跟随转角的 5%，最高 1.5°/秒，启用减少动态效果时静止。全屏保留放大、缩小和返回地球按钮。桌面端展开图层或折叠时间条时地球保持原位，打开或换边停靠助手时地球平滑让位。滚轮向上、双指放大、左下角加号或聚焦后按回车，都能平滑展开二维地图。二维可选点，左下角地球键返回。管理面板可调自动旋转、方向和转速。无 WebGL2 时自动使用二维地图。
- **智能助手**。顶部星光按钮控制侧栏。半透明侧栏覆盖在地图上，可换边、调宽或完全隐藏。地图画布保持全尺寸，工作区控件和标注随侧栏位置避让。小屏为覆盖式抽屉。新对话显示三个快捷问题，点击即提交。当前对话和历史记录使用同一套消息气泡，操作耗时和工具调用可展开，历史和对话共用主题滚动条。支持脚注、任务列表、表格、中文强调以及 KaTeX 的行内和独立公式。查询单一海域或点位会同步定位，可撤销。要求保持视角或对比多处时不自动切换。可请求返回地球、展开地图或选择官方、算法、模型预报。助手可播放或暂停时间轴、开关循环、设置与 Dock 相同的五档倍速，也可切换温盐图层，控制等值线、地名和经纬网。助手放置图钉与手动选点都会打开格点分析面板。撤销定位可返回上一视角，保留之后手动调整的图层和时间。图卡按需展示折线或统计摘要，折线支持点按、滑动、方向键和曲线筛选。首次展开才加载消息、工具链、Markdown 和会话依赖。详见[智能问答助手](../docs/智能问答助手.md)。
- **外观**。顶部调色板打开编辑器，选择深色、浅色或系统模式，再选海蓝、青屿、暮紫、琥珀或自定义。明暗模式各有独立的自定义强调色和面板颜色。使用 `#RRGGBB`，对比度不足时回退到安全配色。支持圆角、间距、边框、阴影及背景浓度。调整即时生效并保存在本机。未完成的色值保留上次有效颜色。
- **玻璃和图片**。玻璃默认关闭，开启后局部使用模糊和饱和度效果。偏好降低透明度、强制颜色或浏览器不支持时回退。图片只用于面板和助手，支持 PNG、JPEG 和 WebP，文件不超过 8 MiB，最多 2400 万像素，长边缩至不超过 1280 px。背景保存在当前浏览器的 IndexedDB，清除站点数据会丢失。
- **存储和样式**。VueUse 保存 `ots-theme`、`ots-appearance-v1`、`ots-sidebar-side` 和 `ots-sidebar-width`。基础变量在 `styles/tokens.css` 和 `styles/themes.css`，工作区尺寸和外观分别在 `styles/workspace.css`、`styles/appearance.css`。地图科学色表独立于主题。
- **公共控件**。选择列表复用 Reka UI 的 `common/ChoiceMenu.vue`，说明信息复用 `common/InfoTip.vue`，支持悬停与触控。图标由 Lucide 提供。

## 自动刷新

可见且未播放的页面每 5 分钟通过 `If-None-Match` 检查源场与预报目录。两者均未变化时无需读取元数据。隐藏期间不发起轮询，返回页面后若距上次检查已满 5 分钟会立即检查。手动刷新仍在管理菜单中。地图、点位和上传请求参与后端空闲判断，目录检查不打断后台预测。

## 维护

[前端构建评审与改进计划](../docs/前端构建评审与改进计划.md) 包含组件索引、验证范围和布局改版建议。

| 位置 | 负责内容 |
| --- | --- |
| `src/main.ts`、`src/App.vue` | 注册 Pinia、挂载页面和启动地图 |
| `src/components/` | 页面容器与独立选择器，按 map、layers、playback、analysis、management、assistant、common 分组，ThemePicker 与 ThemeEditor 提供外观调整与即时保存 |
| `src/stores/` | 目录缓存、播放与深度控制、多会话状态 |
| `src/app.ts` | 协调地图、图层、时间轴与选点，根组件卸载时释放监听与轮询 |
| `src/data/` | 接口契约、请求、目录刷新、日期窗口、播放和偏好 |
| `src/map/` | OpenLayers 视野、坐标、分块、WebGL 和 Canvas 绘制、海岸、地名和等值线 |
| `src/analysis/` | 选点 Pinia 状态、时间序列对齐、SVG 绘制和 CSV |
| `src/ui/`、`src/styles/` | 控件、显示名称、单位、样式 |
| `src/palettes/` | cmocean 的六套 256 级 RGB 色表和许可 |

地名以中国大陆标准名称为准。`map/placeNames.ts` 保留优先显示的海域、洋流和地理名称，`places.json` 保存陆地地名，海域标注和助手共用 [regions.json](../server/assistant/regions.json)，按经度、纬度、最小缩放、类别、中文、外文排列。类别见 `PlaceKind`。海域优先，城市、国家、省级单位、省级行政中心和其他地区分开标注。更新前核对名称、坐标和行政层级，禁止直接使用第三方政区数据覆盖索引。公开展示前请完成[地图核查](../docs/公开展示地图核查.md)。

地图按 CSS 像素选择数据采样档位，标注和等值线单独使用高分屏画布。等值线按当前 1×1 或 3×3 图层的每个格点中心计算，不再根据屏幕尺寸跳格。平滑模式下，Worker 对高倍率下穿过等值线的网格按双线性曲面细分。拖动和缩放期间同步变换地图各层，停稳后按实际视野重绘。缺测区域不造值。海岸线只影响绘制和陆地拾取，不改变温盐数值或网格精度。

## 离线制图

Vite 从 `web/maps/` 复制现有资源。浏览器按需从同源 `/dashboard/osm/` 获取索引和分块，每次最多并发 4 个分块，已加载的分块在浏览器内存中复用。静态服务支持 ETag 复验。地图页不会从 OpenStreetMap 在线拉取瓦片。

Natural Earth 提供适合全球和区域视野的简化海岸线，10m 表示 1∶1000 万。OSM Land Polygons 在沿岸放大时呈现更细的岛礁和岸线。分辨率达到 0.012 度/CSS 像素或更细时，优先按需读取本地 5° × 5° OSM 分块。缺少分块时继续使用 Natural Earth。分块目录 `web/maps/osm/` 不纳入 Git，可从已制图的工作区复制整个目录后重新构建。

### 首次构建和离线部署

- `npm run build` 在 Vite 构建前检查分块清单，优先使用完整的 `maps/osm/`，也可复用已打包的 `dist/osm/`。开发模式 `npm run dev` 仅读取本地 `maps/`。
- 缺失时通过 uv 隔离安装制图依赖，复用或下载下方 WGS84 ZIP，生成分块并最后发布索引。不会重建地名，也不会向 npm 或 Git 提交地图。首次原料约 891 MiB，解压约 1.24 GiB，建议预留 3 GiB。后续有完整分块时不会访问地图源。
- 网络不可用、制图失败或缺少 uv 时仍可构建 Natural Earth 地图。只使用本地地图可在启动前设置环境变量 `OTS_OSM=local`。此开关只控制制图，依赖安装可能联网。
- 离线部署直接复制完整的 `web/dist/`，其中包含构建时可用的分块。只需给另一台开发机复用地图时，可将 `dist/osm/` 复制到其 `web/maps/osm/`。
- 放大后平移时，地图各层一起移动，越过预绘边缘或停止拖动后按实际视野重绘。额外绘制每侧最多 320 × 180 CSS 像素的边距。

### 手动更新海岸线

先安装前端依赖。全球、区域和详细底图使用 `world-atlas` 仅含陆地轮廓的 `land` 数据，不读取国界或行政区属性。下列脚本重新压缩详细海岸线并编译 OSM 分块，不修改地名。若需离线准备，可先将 [OSM WGS84 分片版](https://osmdata.openstreetmap.de/download/land-polygons-split-4326.zip) 放入 `data/cartography/raw/`。

在项目根目录运行以下命令。更新输入时请使用新的原料目录，避免复用已有的解压文件。

```sh
uv run --no-project --python 3.12 --with shapely --with numpy --with orjson python web/tools/build_atlas.py
npm --prefix web run build
```

[自然地理数据 Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) 为公有领域。海岸数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，由 [osmdata.openstreetmap.de](https://osmdata.openstreetmap.de/info/license.html) 提供。派生海岸分块按 ODbL 1.0 提供。发布时保留署名并提供相应派生数据库或重建所需的变更和方法。前端第三方许可见构建后的 `assets/NOTICE.txt`。
