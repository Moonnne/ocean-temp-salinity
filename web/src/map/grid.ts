import type { Frame, Meta, Scene, Tile } from '../data/types'
import { longitude } from './world'
export const matchDepth = (levels: number[], depth: number) =>
  levels.findIndex((z) => Math.abs(z - depth) <= 0.0001)
export const tileKey = (f: number, row: number, col: number) => f + '/' + row + '/' + col
export function cell(edges: number[], value: number, ascending: boolean) {
  if (
    (ascending && (value < edges[0] || value >= edges.at(-1)!)) ||
    (!ascending && (value > edges[0] || value <= edges.at(-1)!))
  )
    return -1
  let left = 0,
    right = edges.length - 1
  while (right - left > 1) {
    const mid = (left + right) >> 1
    if (ascending ? value >= edges[mid] : value <= edges[mid]) left = mid
    else right = mid
  }
  return left
}
// The northern edge is clipped to 90°. Anchor regular rows at the first interior edge.
export function textureGrid(m: Meta, factor: number): [number, number, number, number] {
  const step = 360 / m.width
  const north = m.latitude_edges[1] + step
  return [m.longitude_edges[0], north, m.width / factor, (north - m.latitude_edges.at(-1)!) / (step * factor)]
}
export function column(meta: Meta, lon: number) {
  lon = longitude(lon)
  const edges = meta.longitude_edges
  if (lon < edges[0]) lon += 360
  else if (lon >= edges.at(-1)!) lon -= 360
  return cell(edges, lon, true)
}

export function frameTile(field: Frame, row: number, col: number) {
  const f = field.factor
  return field.tiles.get(tileKey(f, Math.floor(row / f), Math.floor(col / f)))
}
export function fieldValue(
  weight: number,
  tile: Tile,
  next: Tile | null | undefined,
  col: number,
  row: number,
) {
  const value = sample(tile, col, row)
  if (!weight) return value
  if (!next || !Number.isFinite(value)) return NaN
  const end = sample(next, col, row)
  return Number.isFinite(end) ? value + (end - value) * weight : NaN
}
function sample(tile: Tile, col: number, row: number) {
  const x = Math.floor((col - tile.source_col_start) / tile.factor)
  const y = Math.floor((row - tile.source_row_start) / tile.factor)
  return tile.values[y * tile.width + x]
}

export function probe({ left, right, weight }: Scene, coord: number[]) {
  const m = left.metadata,
    c = column(m, coord[0]),
    r = cell(m.latitude_edges, coord[1], false)
  if (c < 0 || r < 0) return null
  const row = Math.floor(r / m.block_size),
    col = Math.floor(c / m.block_size)
  const tile = frameTile(left, row, col)
  if (!tile) return null
  const f = tile.factor,
    x = c - (c % f),
    y = r - (r % f)
  const next = right && frameTile(right, row, col)
  return {
    value: fieldValue(weight, tile, next?.factor === f ? next : null, c, r),
    box: [
      m.longitude_edges[x],
      m.latitude_edges[Math.min(y + f, m.height)],
      m.longitude_edges[Math.min(x + f, m.width)],
      m.latitude_edges[y],
    ],
  }
}
