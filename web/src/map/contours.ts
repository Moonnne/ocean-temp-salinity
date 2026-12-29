import { type Occupied, reserve, type MapSettings } from './cartography'
import { onLand } from './atlas'
import { tileKey } from './grid'
import { near } from './world'
import { segments, type Samples } from './segments'
import type { Frame } from '../data/types'
import type { Scale } from '../palette'

type View = { west: number; north: number; r: number; w: number; h: number }
type Work = View & { key: string; layer: string; salt: boolean }
type Result = ReturnType<typeof segments>
type Cache = Work & { major: Path2D; minor: Path2D; labels: Float32Array }

export function covers(cached: View, view: View) {
  const center = near(cached.west + (cached.w * cached.r) / 2, view.west + (view.w * view.r) / 2)
  const left = center - (cached.w * cached.r) / 2
  return (
    left <= view.west &&
    left + cached.w * cached.r >= view.west + view.w * view.r &&
    cached.north >= view.north &&
    cached.north - cached.h * cached.r <= view.north - view.h * view.r
  )
}

export function sampleGrid(
  { west, north, r, w, h }: View,
  frame: Frame,
  scale: Scale,
  right?: Frame,
  weight = 0,
): Samples {
  const { metadata: m, factor: f } = frame
  const salt = m.variable === 'so',
    ratio = (scale.maximum - scale.minimum) / (salt ? 8 : 37)
  const spacing = salt
    ? r > 0.067
      ? 0.5
      : r > 0.013
        ? 0.25
        : 0.125
    : r > 0.14
      ? 4
      : r > 0.067
        ? 2
        : r > 0.013
          ? 1
          : 0.5
  const interval = spacing * Math.max(0.125, Math.min(8, 2 ** Math.round(Math.log2(ratio))))
  // Sample every cell centre of the displayed field. Include one neighbour
  // across each edge (including the date line) for clipped contour segments.
  function axis(edges: number[], start: number, dir: number, limit: number) {
    const indices: number[] = [],
      pixels: number[] = []
    const first = dir === 1 ? Math.floor((start - edges[0]) / 360) - 1 : 0
    const last = dir === 1 ? Math.floor((start + limit * r - edges[0]) / 360) + 1 : 0
    outer: for (let world = first; world <= last; world++) {
      for (let i = 0; i < edges.length - 1; i += f) {
        const centre = (edges[i] + edges[Math.min(i + f, edges.length - 1)]) / 2
        const p = ((centre + 360 * world - start) * dir) / r
        if (p < 0) {
          indices.length = 0
          pixels.length = 0
        }
        indices.push(i)
        pixels.push(p)
        if (p > limit) break outer
      }
    }
    return { indices, pixels: Float32Array.from(pixels) }
  }
  const columns = axis(m.longitude_edges, west, 1, w),
    rows = axis(m.latitude_edges, north, -1, h)
  const width = columns.indices.length
  const data = new Float32Array(width * rows.indices.length).fill(NaN)
  const span = m.block_size * f
  // Copy contiguous block rows rather than doing a tile lookup per cell.
  for (let x = 0; x < width; ) {
    const col = columns.indices[x]
    const n = Math.min(width - x, m.block_size - (col % span) / f, Math.ceil((m.width - col) / f))
    let block = -1,
      tile,
      next
    for (let y = 0; y < rows.indices.length; y++) {
      const row = rows.indices[y]
      if (block !== Math.floor(row / span)) {
        block = Math.floor(row / span)
        const key = tileKey(f, block, Math.floor(col / span))
        tile = frame.tiles.get(key)
        next = weight ? right?.tiles.get(key) : undefined
      }
      if (!tile || (weight && !next)) continue
      const src = ((row - tile.source_row_start) / f) * tile.width + (col - tile.source_col_start) / f
      const dest = y * width + x
      if (next) {
        for (let j = 0; j < n; j++) {
          const v = tile.values[src + j]
          data[dest + j] = v + (next.values[src + j] - v) * weight
        }
      } else data.set(tile.values.subarray(src, src + n), dest)
    }
    x += n
  }
  return {
    xs: columns.pixels,
    ys: rows.pixels,
    data,
    minimum: scale.minimum,
    maximum: scale.maximum,
    interval,
  }
}

function path(lines: Float32Array) {
  const result = new Path2D()
  for (let i = 0; i < lines.length; i += 4) {
    result.moveTo(lines[i], lines[i + 1])
    result.lineTo(lines[i + 2], lines[i + 3])
  }
  return result
}

function draw(
  ctx: CanvasRenderingContext2D,
  c: Cache,
  { west, north, r, w }: View,
  settings: MapSettings,
  occupied: Occupied,
) {
  const theme = getComputedStyle(document.documentElement)
  const labelFill = theme.getPropertyValue('--contour-label')
  const labelText = theme.getPropertyValue('--contour-text')
  const k = c.r / r,
    dx = (near(c.west + (c.w * c.r) / 2, west + (w * r) / 2) - (c.w * c.r) / 2 - west) / r,
    dy = (north - c.north) / r
  ctx.save()
  ctx.translate(dx, dy)
  ctx.scale(k, k)
  // Thin strokes follow the original cartography. Widths stay in CSS px.
  ctx.lineWidth = 0.8 / k
  ctx.strokeStyle = 'rgba(7,17,36,.23)'
  ctx.stroke(c.minor)
  ctx.lineWidth = 1.05 / k
  ctx.strokeStyle = 'rgba(7,17,36,.36)'
  ctx.stroke(c.major)
  ctx.lineWidth = 0.65 / k
  ctx.strokeStyle = 'rgba(255,255,255,.25)'
  ctx.translate(0, 1 / k)
  ctx.stroke(c.major)
  ctx.restore()
  ctx.save()
  ctx.font = '600 12px Barlow,sans-serif'
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'center'
  for (let i = 0; i < c.labels.length; i += 3) {
    const x = dx + c.labels[i] * k,
      y = dy + c.labels[i + 1] * k,
      t = c.labels[i + 2]
    if (
      y < (settings.offsetY ?? 0) + 90 ||
      y > settings.bottom - 34 ||
      x <
        Math.max(
          (settings.offsetX ?? 0) + settings.sidebarInset + 62,
          y < (settings.offsetY ?? 0) + 565 ? settings.left + 60 : 0,
        ) ||
      x > w - settings.right - 42
    )
      continue
    if (!reserve(occupied, x, y, 110, 49)) continue
    const label = String(+t.toFixed(6)) + (c.salt ? '' : '°C'),
      width = ctx.measureText(label).width + 14
    if ([0, -width / 2, width / 2].some((offset) => onLand([west + (x + offset) * r, north - y * r]))) {
      occupied.pop()
      continue
    }
    ctx.beginPath()
    ctx.roundRect(x - width / 2, y - 9, width, 18, 9)
    ctx.fillStyle = labelFill
    ctx.fill()
    ctx.strokeStyle = '#f8fafc66'
    ctx.stroke()
    ctx.fillStyle = labelText
    ctx.fillText(label, x, y)
  }
  ctx.restore()
}

export function contourLayer(ctx: CanvasRenderingContext2D, refresh: () => void, layout: () => Occupied) {
  let cached: Cache | undefined, pending: Work | undefined, worker: Worker | undefined
  let sync = false,
    last = '',
    revision = 0
  function ready(job: Work, result: Result) {
    cached = { ...job, major: path(result.major), minor: path(result.minor), labels: result.labels }
    revision++
    pending = undefined
    refresh()
  }
  function fallback() {
    worker?.terminate()
    worker = undefined
    pending = undefined
    sync = true
    refresh()
  }
  return (
    view: View,
    overlay: string,
    settings: MapSettings,
    frame?: Frame,
    scale?: Scale,
    key = '',
    right?: Frame,
    weight = 0,
  ) => {
    const { west, north, r, w, h } = view
    if (!frame || !scale || !settings.contours || frame.depthIndex < 0) {
      if (last) ctx.clearRect(0, 0, w, h)
      last = ''
      return
    }
    const m = frame.metadata
    const layer = [m.dataset_id, m.grid_id, m.forecast_id, m.selected_time, m.version, frame.depthIndex].join(
      '/',
    )
    const target = [layer, key, settings.smooth, w, h, west, north, r].join('/')
    // Only one job in flight. A new draw picks up the latest view after completion.
    const marginX = settings.offsetX ?? 0,
      marginY = settings.offsetY ?? 0
    const reusable =
      cached?.layer === layer &&
      covers(cached, {
        west: west + marginX * r,
        north: north - marginY * r,
        r,
        w: w - 2 * marginX,
        h: h - 2 * marginY,
      })
    if (!pending && cached?.key !== target && (!settings.moving || !reusable)) {
      const job = {
        west,
        north,
        r,
        w,
        h,
        layer,
        key: target,
        salt: m.variable === 'so',
      }
      const samples = sampleGrid(job, frame, scale, right, weight)
      samples.smooth = settings.smooth
      if (!worker && !sync) {
        try {
          worker = new Worker(new URL('./contours.worker.ts', import.meta.url), { type: 'module' })
          worker.onmessage = ({ data }: MessageEvent<Result>) => ready(pending!, data)
          worker.onerror = fallback
        } catch {
          fallback()
        }
      }
      if (worker) {
        pending = job
        worker.postMessage(samples, [samples.xs.buffer, samples.ys.buffer, samples.data.buffer])
      } else ready(job, segments(samples))
    }
    const signature = [overlay, layer, revision].join('/')
    if (signature === last) return
    ctx.clearRect(0, 0, w, h)
    if (cached?.layer === layer) draw(ctx, cached, view, settings, layout().slice())
    last = signature
  }
}
