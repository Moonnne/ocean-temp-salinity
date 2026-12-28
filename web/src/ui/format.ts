import type { Provider, Run } from '../data/types'
export const providers = { copernicus: '官方', algorithm: '算法', model: '模型' }
export const styles: Record<string, { label: string; icon: string; palette: string; range: number[] }> = {
  thetao: { icon: 'temp', label: '海水位温', palette: 'thermal', range: [-2, 35] },
  so: { icon: 'drop', label: '实用盐度', palette: 'haline', range: [30, 38] },
}
export const utcDay = (date = new Date()) => date.toISOString().slice(0, 10)
const temperatureUnits = new Set([
  'degrees_C',
  'degree_C',
  'degC',
  'degree_Celsius',
  'degrees_Celsius',
  'Celsius',
  '°C',
])
const salinityUnits = new Set(['1e-3', '1e-03', '0.001', 'PSU', 'psu', '1', 'PSS-78'])
export const unitLabel = (u: string) => (temperatureUnits.has(u) ? '°C' : salinityUnits.has(u) ? 'PSU' : u)
const methods = new Map([
  ['operational', '业务预报'],
  ['damped_trend', '阻尼趋势'],
  ['recent_change', '近期变化'],
  ['persistence', '持续性基线'],
])
export function methodLabel(provider: Provider, method: string) {
  return provider === 'model' ? 'AI 模型 · ' + method : (methods.get(method) ?? method)
}
export function runLabel(run: Run) {
  const name = methodLabel(run.provider, run.method)
  return run.provider === 'copernicus' ? 'Copernicus · ' + name : name
}
const coord = (v: number, positive: string, negative: string) =>
  Math.abs(v).toFixed(2) + '°' + (v < 0 ? negative : positive)
export const locationLabel = ([x, y]: number[]) => coord(x, 'E', 'W') + '  ·  ' + coord(y, 'N', 'S')
export const fmt = (v: number | null) =>
  v === null || !Number.isFinite(v) ? '—' : v.toFixed(2).replace(/^-0\.00$/, '0.00')
