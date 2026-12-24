import { type Occupied, reserve, type MapSettings } from './cartography'
import { onLand } from './atlas'
import { near } from './world'
import { segments, type Samples } from './segments'
import type { Frame } from '../data/types'
import type { Scale } from '../palette'

type Read = (col: number, row: number) => number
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

function sampleGrid({ west, north, r, w, h }: View, frame: Frame, scale: Scale, read: Read): Samples {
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
  // Align samples with the native grid, including across the date line.
  const stride = f * Math.max(1, Math.floor((((r * m.width) / 360) * 3.5) / f))
  function axis(edges: number[], start: number, direction: number, limit: number) {
    const result: number[][] = []
    const first = direction === 1 ? Math.floor((start - edges[0]) / 360) - 1 : 0
    const last = direction === 1 ? Math.floor((start + limit * r - edges[0]) / 360) + 1 : 0
    for (let world = first; world <= last; world++)
      for (let i = 0; i < edges.length - 1; i += stride) {
        const p =
          (((edges[i] + edges[Math.min(i + f, edges.length - 1)]) / 2 + 360 * world - start) * direction) / r
        if (p < -Math.max(8, (stride * 360) / m.width / r)) continue
        result.push([p, i])
        if (p > limit) return result
      }
    return result
  }

  const columns = axis(m.longitude_edges, west, 1, w),
    rows = axis(m.latitude_edges, north, -1, h)
  const data = new Float32Array(columns.length * rows.length)
  let cursor = 0
  for (const [, row] of rows) for (const [, col] of columns) data[cursor++] = read(col, row)
  return {
    xs: Float32Array.from(columns, (p) => p[0]),
    ys: Float32Array.from(rows, (p) => p[0]),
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
  const k = c.r / r,
    dx = (near(c.west + (c.w * c.r) / 2, west + (w * r) / 2) - (c.w * c.r) / 2 - west) / r,
    dy = (north - c.north) / r
  ctx.save()
  ctx.translate(dx, dy)
  ctx.scale(k, k)
  ctx.lineCap = 'round'
  ctx.lineWidth = 1 / k
  ctx.strokeStyle = '#07112460'
  ctx.stroke(c.minor)
  ctx.lineWidth = 2.6 / k
  ctx.strokeStyle = '#f1fbff59'
  ctx.stroke(c.major)
  ctx.lineWidth = 1.25 / k
  ctx.strokeStyle = '#071124aa'
  ctx.stroke(c.major)
  ctx.restore()
  ctx.save()
  ctx.font = '600 12.5px Barlow,sans-serif'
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
        Math.max((settings.offsetX ?? 0) + 62, y < (settings.offsetY ?? 0) + 565 ? settings.left + 60 : 0) ||
      x > w - settings.right - 42
    )
      continue
    if (!reserve(occupied, x, y, 92, 42)) continue
    const label = String(+t.toFixed(6)) + (c.salt ? '' : '°C'),
      width = ctx.measureText(label).width + 14
    if ([0, -width / 2, width / 2].some((offset) => onLand([west + (x + offset) * r, north - y * r]))) {
      occupied.pop()
      continue
    }
    ctx.beginPath()
    ctx.roundRect(x - width / 2, y - 10, width, 20, 10)
    ctx.fillStyle = '#091324cf'
    ctx.fill()
    ctx.strokeStyle = '#f8fafc66'
    ctx.stroke()
    ctx.fillStyle = '#fff'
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
    read?: Read,
  ) => {
    const { west, north, r, w, h } = view
    if (!frame || !scale || !read || !settings.contours || frame.depthIndex < 0) {
      if (last) ctx.clearRect(0, 0, w, h)
      last = ''
      return
    }
    const m = frame.metadata
    const layer = [m.dataset_id, m.grid_id, m.forecast_id, m.selected_time, m.version, frame.depthIndex].join(
      '/',
    )
    const covered = cached?.layer === layer && covers(cached, view)
    const target = [layer, key, w, h, west, north, r].join('/')
    // Only one job in flight. A new draw picks up the latest view after completion.
    if (!pending && cached?.key !== target && (!settings.moving || !covered)) {
      const px = settings.offsetX ? 0 : Math.ceil(w * 0.18),
        py = settings.offsetY ? 0 : Math.ceil(h * 0.18)
      const job = {
        west: west - px * r,
        north: north + py * r,
        r,
        w: w + px * 2,
        h: h + py * 2,
        layer,
        key: target,
        salt: m.variable === 'so',
      }
      const samples = sampleGrid(job, frame, scale, read)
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
