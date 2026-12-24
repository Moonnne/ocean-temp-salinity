import { bounds, near, mapBuffer } from './world'
import * as api from '../data/api'
import { matchDepth, tileKey } from './grid'
import type { Block, Meta, Frame, Tile } from '../data/types'

function decodeBlock(block: Block, buffer: ArrayBuffer, factor: number): Tile {
  if (buffer.byteLength !== block.width * block.height * 4) throw Error('数值块长度错误')
  const values = new Float32Array(buffer)
  if (new Uint8Array(new Uint16Array([1]).buffer)[0] !== 1) {
    const data = new DataView(buffer)
    for (let i = 0; i < values.length; i++) values[i] = data.getFloat32(i * 4, true)
  }
  return { ...block, factor, values }
}

export interface Viewport {
  extent: number[]
  resolution: number
  center: number[]
}
export class TileLoader {
  private previousScale?: number
  private scaleFactor?: number
  async load(
    m: Meta,
    depth: number,
    view: Viewport,
    signal: AbortSignal,
    preview: boolean,
    visible?: Frame,
    progress?: (ready: number, total: number) => void,
  ) {
    const depthIndex = matchDepth(m.depths_m, depth)
    const frame: Frame = { metadata: m, depthIndex, factor: 1, tiles: new Map(), preview: false }
    // Reserve a margin for panning and for the contour cell on either side.
    const [w, s, e, n] = view.extent
    const { x, y } = mapBuffer([(e - w) / view.resolution, (n - s) / view.resolution], view.extent)
    // Match the composited margin without changing the backend sampling scale.
    const halo = (3 * 360) / m.width
    const dx = view.resolution * x + halo
    const dy = view.resolution * y + halo
    const bbox = bounds([w - dx, s - dy, e + dx, n + dy])
    if (depthIndex < 0 || bbox[1] >= bbox[3]) return frame
    const params = new URLSearchParams({
      dataset_id: m.dataset_id,
      version: m.version,
      variable: m.variable,
      time: m.selected_time,
      depth_index: String(depthIndex),
      degrees_per_pixel: String(view.resolution),
      bbox: bbox.join(','),
    })
    if (m.forecast_id) params.set('forecast_id', m.forecast_id)
    if (this.previousScale !== undefined) params.set('previous_scale', String(this.previousScale))
    if (preview) params.set('max_native_blocks', '32')
    const { blocks, factor, scale_factor } = await api.manifest(params, signal)
    signal.throwIfAborted()
    if (this.scaleFactor !== scale_factor) {
      this.previousScale = view.resolution
      this.scaleFactor = scale_factor
    }
    frame.factor = factor
    frame.preview = factor !== scale_factor
    // Reuse only the displayed slice. Prefetch and cancelled work never mutate it.
    const prior = visible?.metadata
    if (
      visible &&
      prior &&
      prior.dataset_id === m.dataset_id &&
      prior.forecast_id === m.forecast_id &&
      prior.version === m.version &&
      prior.selected_time === m.selected_time &&
      prior.grid_id === m.grid_id &&
      visible.depthIndex === depthIndex &&
      visible.factor === factor
    ) {
      frame.tiles = new Map(visible.tiles)
    }
    const key = (b: Block) => tileKey(factor, b.block_row, b.block_col)
    const [cx, cy] = view.center
    function distance({ bbox: [w, s, e, n] }: Block) {
      const x = near(cx, (w + e) / 2)
      return Math.hypot(Math.max(w - x, 0, x - e), Math.max(s - cy, 0, cy - n))
    }
    const missing = blocks.filter((b) => !frame.tiles.has(key(b))).sort((a, b) => distance(a) - distance(b))
    let cursor = 0,
      ready = blocks.length - missing.length
    progress?.(ready, blocks.length)
    async function worker() {
      while (cursor < missing.length) {
        const b = missing[cursor++],
          data = await api.binary(b.url, signal)
        signal.throwIfAborted()
        frame.tiles.set(key(b), decodeBlock(b, data, factor))
        progress?.(++ready, blocks.length)
      }
    }
    await Promise.all(Array.from({ length: Math.min(4, missing.length) }, worker))
    signal.throwIfAborted()
    // Evict offscreen tiles first. All blocks for the displayed view must remain available.
    let bytes = 0
    for (const tile of frame.tiles.values()) bytes += tile.values.byteLength
    if (bytes > 48 * 1024 * 1024) {
      const required = new Set(blocks.map(key))
      for (const [k, tile] of frame.tiles) {
        if (bytes <= 48 * 1024 * 1024) break
        if (!required.has(k)) {
          frame.tiles.delete(k)
          bytes -= tile.values.byteLength
        }
      }
    }
    return frame
  }
}
