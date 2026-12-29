import { readFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'

const asset = (path) => readFileSync(new URL('../' + path, import.meta.url))

// These codes match PlaceKind in src/map/placeNames.ts.
const required = [
  [1, '中国', 'China'],
  [3, '台湾', 'Taiwan'],
  [3, '香港特别行政区', 'Hong Kong SAR'],
  [3, '澳门特别行政区', 'Macao SAR'],
  [4, '台北', 'Taibei'],
  [2, '新北', 'Xinbei'],
  [2, '台中', 'Taizhong'],
  [2, '高雄', 'Gaoxiong'],
  [0, '台湾海峡', 'Taiwan Strait'],
  [0, '东海', 'East China Sea'],
  [0, '南海', 'South China Sea'],
]

export function checkLabels(rows) {
  for (const [x, y, zoom, kind, cn, en] of rows) {
    if (
      ![x, y, zoom].every(Number.isFinite) ||
      Math.abs(x) > 180 ||
      Math.abs(y) > 90 ||
      ![0, 1, 2, 3, 4, 5].includes(kind) ||
      typeof cn !== 'string' ||
      !cn.trim() ||
      typeof en !== 'string'
    ) {
      throw Error('无效地名记录 ' + [x, y])
    }
    if (
      kind === 1 &&
      (/台[湾灣]|臺[湾灣]|香港|澳门|澳門|科索沃|索马里兰|西撒哈拉|格陵兰|波多黎各|新喀里多尼亚|塞浦路斯北部|南极洲/.test(
        cn,
      ) ||
        /taiwan|hong kong|maca[ou]|taipei|taibei|kosovo|somaliland/i.test(en) ||
        (x >= 119 && x <= 122.1 && y >= 21.8 && y <= 25.4))
    ) {
      throw Error('请核对行政层级 ' + cn)
    }
  }
  for (const [kind, cn, en] of required) {
    const matches = rows.filter((r) => r[4] === cn || r[5] === en)
    if (matches.length !== 1 || matches[0][3] !== kind || matches[0][4] !== cn || matches[0][5] !== en)
      throw Error('请核对地名和层级 ' + cn)
  }
}

export function checkAtlas() {
  checkLabels([
    ...JSON.parse(asset('../server/assistant/regions.json')),
    ...JSON.parse(asset('src/map/places.json')),
  ])
  const land = asset('node_modules/world-atlas/land-10m.json')
  if (!gunzipSync(asset('maps/land-10m.json.gz')).equals(land)) throw Error('请核对海岸线底图')
}
