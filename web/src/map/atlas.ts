import small from 'world-atlas/countries-110m.json?url'
import medium from 'world-atlas/countries-50m.json?url'
import { unpackGeometry } from './geometry'
import { longitude } from './world'
import { CoastIndex, tileKeys, decodeCoast } from './coastalTiles'

type Geometry = ReturnType<typeof unpackGeometry>

function trace(points: Float64Array, coast?: CoastIndex) {
  const path = new Path2D()
  let i = 0
  while (i < points.length) {
    const count = points[i++]
    const startX = points[i++],
      startY = points[i++]
    let x = startX,
      y = startY
    path.moveTo(x, y)
    for (let j = 1; j < count; j++) {
      const u = points[i++],
        v = points[i++]
      coast?.edge(x, y, u, v)
      path.lineTo(u, v)
      x = u
      y = v
    }
    if (coast) {
      coast.edge(x, y, startX, startY)
      // Fill closes subpaths implicitly. Explicitly join the last edge for
      // strokes: closing thousands of rings on a growing Path2D stalls Chrome.
      if (x !== startX || y !== startY) path.lineTo(startX, startY)
    }
  }
  return path
}

function baseMap(data: Geometry) {
  const coast = new CoastIndex()
  return { coast, shape: trace(data.shape, coast), borders: trace(data.borders) }
}

async function detailedBase() {
  const response = await unpack('countries-10m.json.gz')
  const bytes = await response.arrayBuffer()
  let worker: Worker | undefined
  try {
    worker = new Worker(new URL('./atlas.worker.ts', import.meta.url), { type: 'module' })
    return await new Promise<Geometry>((resolve, reject) => {
      worker!.onmessage = ({ data }: MessageEvent<Geometry>) => resolve(data)
      worker!.onerror = reject
      worker!.postMessage(bytes)
    })
  } catch {
    return unpackGeometry(JSON.parse(new TextDecoder().decode(bytes)))
  } finally {
    worker?.terminate()
  }
}

type Base = ReturnType<typeof baseMap>
type Detail = { path: Path2D; x: number; y: number }
const cache = new Map<string, Detail>(),
  visible = new Map<string, Detail>()
const fetching = new Map<string, AbortController>(),
  failed = new Map<string, number>()
let overview: Base, regional: Base, local: Base | undefined, base: Base
let index: Set<string> | undefined,
  revision = 0,
  requestingBase = false,
  requestingIndex = false
let covered = false,
  retryBase = 0,
  retryIndex = 0

export async function loadAtlas() {
  const read = async (url: string) => {
    const response = await fetch(url, { signal: AbortSignal.timeout(12000) })
    if (!response.ok) throw Error('底图数据不可用')
    return baseMap(unpackGeometry(await response.json()))
  }
  const maps = await Promise.all([read(small), read(medium)])
  overview = maps[0]
  regional = maps[1]
}

async function unpack(path: string, signal?: AbortSignal) {
  const response = await fetch(import.meta.env.BASE_URL + path, {
    signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(12000)]) : AbortSignal.timeout(12000),
  })
  if (!response.ok || !response.body) throw Error('地图资源不可用 ' + path)
  return new Response(response.body.pipeThrough(new DecompressionStream('gzip')))
}

function fetchTile(key: string, refresh: () => void) {
  const controller = new AbortController()
  fetching.set(key, controller)
  unpack('osm/' + key + '.bin.gz', controller.signal)
    .then((response) => response.arrayBuffer())
    .then((buffer) => {
      if (controller.signal.aborted) return
      const [x, y] = key.split('_').map(Number)
      cache.set(key, { x: x * 5, y: y * 5, path: decodeCoast(buffer) })
      failed.delete(key)
      revision++
    })
    .catch(() => {
      if (!controller.signal.aborted) failed.set(key, Date.now() + 60000)
    })
    .finally(() => {
      fetching.delete(key)
      refresh()
    })
}

// Select one geometry for both picking and painting. Do not issue new coastal
// requests during a fling. Never expose an unloaded tile as an empty ocean.
export function prepareAtlas(extent: number[], r: number, moving: boolean, refresh: () => void) {
  const now = Date.now()
  if (r <= 0.08 && !local && !requestingBase && now >= retryBase && !moving) {
    requestingBase = true
    detailedBase()
      .then((data) => {
        local = baseMap(data)
        revision++
        refresh()
      })
      .catch(() => {
        retryBase = Date.now() + 60000
      })
      .finally(() => {
        requestingBase = false
      })
  }
  const next = r > 0.32 ? overview : (r <= 0.08 && local) || regional
  if (next !== base) {
    base = next
    revision++
  }
  if (r <= 0.012 && !index && !requestingIndex && now >= retryIndex && !moving) {
    requestingIndex = true
    fetch(import.meta.env.BASE_URL + 'osm/index.json', { signal: AbortSignal.timeout(12000) })
      .then((response) => response.json())
      .then((keys) => {
        index = new Set<string>(keys)
        revision++
        refresh()
      })
      .catch(() => {
        retryIndex = Date.now() + 60000
      })
      .finally(() => {
        requestingIndex = false
      })
  }
  const wanted = index && r <= 0.012 ? tileKeys(extent) : new Set<string>()
  for (const [key, job] of fetching) if (!wanted.has(key)) job.abort()
  visible.clear()
  for (const key of wanted) {
    let tile = cache.get(key)
    if (!tile && !index!.has(key)) {
      const [x, y] = key.split('_').map(Number)
      tile = { x: x * 5, y: y * 5, path: new Path2D() }
    }
    if (tile) {
      cache.delete(key)
      cache.set(key, tile)
      visible.set(key, tile)
    } else if (!moving && fetching.size < 4 && !fetching.has(key) && (failed.get(key) ?? 0) <= now) {
      fetchTile(key, refresh)
    }
  }
  covered = wanted.size > 0 && visible.size === wanted.size
  while (cache.size > Math.max(48, visible.size)) cache.delete(cache.keys().next().value!)
  return revision
}

let hit: CanvasRenderingContext2D
export function onLand([lng, y]: number[]) {
  if (!base) return false
  const x = longitude(lng)
  hit ??= document.createElement('canvas').getContext('2d')!
  const tile = visible.get(Math.floor(x / 5) + '_' + Math.floor(y / 5))
  return tile ? hit.isPointInPath(tile.path, x, y, 'evenodd') : base.coast.contains(x, y)
}

export function landLayer(ctx: CanvasRenderingContext2D, west: number, north: number, res: number) {
  const css = getComputedStyle(document.documentElement)
  ctx.save()
  ctx.scale(1 / res, -1 / res)
  ctx.translate(-west, -north)
  ctx.beginPath()
  ctx.rect(-180, -90, 360, 180)
  ctx.clip()
  const fill = ctx.createLinearGradient(0, 85, 0, -65)
  fill.addColorStop(0, css.getPropertyValue('--land-inner'))
  fill.addColorStop(0.6, css.getPropertyValue('--land-fill'))
  fill.addColorStop(1, css.getPropertyValue('--land-inner'))
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  ctx.fillStyle = fill
  ctx.strokeStyle = css.getPropertyValue('--coast-stroke')
  ctx.lineWidth = res * 1.1
  function paint(path: Path2D) {
    ctx.fill(path, 'evenodd')
    ctx.stroke(path)
  }
  ctx.save()
  if (visible.size) {
    ctx.beginPath()
    ctx.rect(-180, -90, 360, 180)
    for (const { x, y } of visible.values()) ctx.rect(x, y, 5, 5)
    ctx.clip('evenodd')
  }
  if (!covered) paint(base.shape)
  ctx.restore()
  for (const { x, y, path } of visible.values()) {
    ctx.save()
    ctx.beginPath()
    ctx.rect(x, y, 5, 5)
    ctx.clip()
    paint(path)
    ctx.restore()
  }
  const zoom = Math.log2(360 / (256 * res))
  if (zoom >= 2.5 && zoom < 8) {
    ctx.strokeStyle = css.getPropertyValue('--land-border')
    ctx.globalAlpha = Math.min(1, (zoom - 2.5) * 1.6, 8 - zoom)
    ctx.lineWidth = res
    ctx.stroke(base.borders)
  }
  ctx.restore()
}
