import namesUrl from './places.json?url'
// Longitude, latitude, maximum degrees/pixel, Chinese label, English subtitle.
// Country names use the land style. The small scale labels give way to local names.
export const places: [number, number, number, string, string?][] = [
  [-131, -10, 1, '太平洋', 'PACIFIC OCEAN'],
  [-38, 31, 1, '北大西洋', 'NORTH ATLANTIC'],
  [-14, -26, 1, '南大西洋', 'SOUTH ATLANTIC'],
  [74, -23, 1, '印度洋', 'INDIAN OCEAN'],
  [39, 79, 1, '北冰洋', 'ARCTIC OCEAN'],
  [34, -57, 1, '南大洋', 'SOUTHERN OCEAN'],
  [145, 12, 1, '西太平洋', 'WEST PACIFIC'],
  [103, 36, 1, '中国'],
  [115.4, 33, 0.055, '中国'],
  [92, 60, 1, '俄罗斯'],
  [-102, 39, 1, '美国'],
  [-108, 59, 1, '加拿大'],
  [-53, -11, 1, '巴西'],
  [134, -25, 1, '澳大利亚'],
  [78, 22, 1, '印度'],
  [2, 20, 1, '撒哈拉沙漠'],
  [22, -7, 1, '非洲'],
  [-43, 73, 1, '格陵兰岛'],
  [62, -80, 1, '南极洲'],
  [114.8, 13.7, 0.115, '南海', 'South China Sea'],
  [124.8, 28.5, 0.1, '东海', 'East China Sea'],
  [123.5, 35.1, 0.071, '黄海', 'Yellow Sea'],
  [119.5, 38.6, 0.042, '渤海', 'Bohai Sea'],
  [134.5, 39.8, 0.1, '日本海', 'Sea of Japan'],
  [135.4, 17.4, 0.13, '菲律宾海', 'Philippine Sea'],
  [138, 30.4, 0.115, '黑潮区', 'Kuroshio'],
  [88, 13, 0.12, '孟加拉湾', 'Bay of Bengal'],
  [62, 14, 0.13, '阿拉伯海', 'Arabian Sea'],
  [38, 21, 0.08, '红海', 'Red Sea'],
  [17, 35, 0.13, '地中海', 'Mediterranean Sea'],
  [3, 56, 0.09, '北海', 'North Sea'],
  [-90, 25, 0.11, '墨西哥湾', 'Gulf of Mexico'],
  [-75, 15, 0.11, '加勒比海', 'Caribbean Sea'],
  [-2, 1.2, 0.15, '几内亚湾', 'Gulf of Guinea'],
  [-62, 38, 0.14, '湾流区', 'Gulf Stream'],
  [-125, 6, 0.12, '赤道逆流区', 'Equatorial Countercurrent'],
  [-100, -3, 0.11, '赤道冷舌', 'Equatorial Cold Tongue'],
  [142, 46, 0.09, '鄂霍次克海', 'Sea of Okhotsk'],
  [122.7, 22, 0.05, '台湾东部海域', 'East of Taiwan'],
  [138.4, 36.3, 0.105, '日本'],
  [127.8, 36.5, 0.05, '韩国'],
  [121.5, 16.5, 0.06, '菲律宾'],
  [106, 17, 0.045, '越南'],
  [11, 7, 0.085, '尼日利亚'],
  [-6.7, 7.5, 0.055, '科特迪瓦'],
  [1, -8, 0.07, '安哥拉海盆', 'Angola Basin'],
  [150.4, 34.3, 0.07, '黑潮延伸体', 'Kuroshio Extension'],
]
// Stored as compact category codes in places.json.
export enum PlaceKind {
  Sea = 0,
  Country = 1,
  City = 2,
  Province = 3,
  ProvincialCenter = 4,
  Region = 5,
}
export const regions = new Set(['格陵兰岛', '南极洲', '非洲', '撒哈拉沙漠'])
export type Place = [number, number, number, PlaceKind, string, string, number[]?]
export let gazetteer: Place[] = []
export const placeCount = () => gazetteer.length
export async function loadPlaces() {
  const [{ default: marine }, response] = await Promise.all([
    import('../../../server/assistant/regions.json'),
    fetch(namesUrl, { signal: AbortSignal.timeout(12000) }),
  ])
  if (!response.ok) throw Error('地名数据不可用')
  gazetteer = (marine as Place[]).concat(await response.json())
}

export const translations: Record<string, string> = {
  中国: 'China',
  日本: 'Japan',
  俄罗斯: 'Russia',
  美国: 'United States',
  加拿大: 'Canada',
  巴西: 'Brazil',
  澳大利亚: 'Australia',
  印度: 'India',
  撒哈拉沙漠: 'Sahara',
  非洲: 'Africa',
  格陵兰岛: 'Greenland',
  南极洲: 'Antarctica',
  韩国: 'South Korea',
  菲律宾: 'Philippines',
  越南: 'Vietnam',
  尼日利亚: 'Nigeria',
  科特迪瓦: 'Côte d’Ivoire',
}
