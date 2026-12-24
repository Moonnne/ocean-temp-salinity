import type { Meta } from '../data/types'
import { column, cell } from '../map/grid'
import { binary } from '../data/api'
type Value = number | null
export type Profile = { values: Value[]; center: number[]; meta: Meta }
const cache = new Map<string, Profile>()

// Unlike a time-series baseline, each level must be from the exact displayed
// valid time, including when the active map is a forecast.
export async function profileAt(m: Meta, location: number[], signal: AbortSignal): Promise<Profile> {
  const x = column(m, location[0]),
    y = cell(m.latitude_edges, location[1], false)
  if (x < 0 || y < 0) throw Error('超出当前网格范围')
  const center = [
    (m.longitude_edges[x] + m.longitude_edges[x + 1]) / 2,
    (m.latitude_edges[y] + m.latitude_edges[y + 1]) / 2,
  ]
  const key = [m.dataset_id, m.forecast_id, m.version, m.selected_time, m.grid_id, x, y].join('/')
  const cached = cache.get(key)
  if (cached) return { ...cached, meta: m }
  const values: Value[] = []
  const size = m.block_size,
    row = Math.floor(y / size),
    col = Math.floor(x / size)
  const w = Math.min(size, m.width - col * size),
    h = Math.min(size, m.height - row * size)
  let cursor = 0
  async function worker() {
    while (cursor < m.depths_m.length) {
      signal.throwIfAborted()
      const index = cursor++
      const params = new URLSearchParams({
        dataset_id: m.dataset_id,
        version: m.version,
        variable: m.variable,
        time: m.selected_time,
        depth_index: String(index),
        factor: '1',
        row: String(row),
        col: String(col),
      })
      if (m.forecast_id) params.set('forecast_id', m.forecast_id)
      const buffer = await binary('/field/block?' + params, signal)
      if (buffer.byteLength !== w * h * 4) throw Error('剖面数值块长度错误')
      const value = new DataView(buffer).getFloat32(((y % size) * w + (x % size)) * 4, true)
      values[index] = Number.isFinite(value) ? value : null
    }
  }
  await Promise.all(Array.from({ length: Math.min(m.depths_m.length, 4) }, worker))
  signal.throwIfAborted()
  const result = { values, center, meta: m }
  cache.set(key, result)
  if (cache.size > 24) cache.delete(cache.keys().next().value!)
  return result
}
