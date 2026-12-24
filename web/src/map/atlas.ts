import small from 'world-atlas/countries-110m.json?url'
import medium from 'world-atlas/countries-50m.json?url'
import { feature, mesh } from 'topojson-client'
import type { Topology, GeometryObject } from 'topojson-specification'
import { longitude } from './world'
import { tileKeys, decodeCoast } from './coastalTiles'

function trace(path: Path2D, ring: number[][], closed: boolean) {
  let last = ring[0][0],
    lo = last,
    hi = last
  const points = ring.map(([lng, lat]) => {
    const x = lng + 360 * Math.round((last - lng) / 360)
    last = x
    lo = Math.min(lo, x)
    hi = Math.max(hi, x)
    return [x, lat]
  })
  if (closed && Math.abs(last - points[0][0]) > 180) points.push([last, -90], [points[0][0], -90])
  for (let shift = Math.ceil((-180 - hi) / 360); shift <= Math.floor((180 - lo) / 360); shift++) {
    points.forEach(([x, y], i) => (i ? path.lineTo(x + 360 * shift, y) : path.moveTo(x + 360 * shift, y)))
    if (closed) path.closePath()
  }
}

function baseMap(atlas: Topology) {
  const shape = new Path2D(),
    borders = new Path2D()
  const geo = feature(atlas, atlas.objects.land)
  for (const f of geo.type === 'FeatureCollection' ? geo.features : [geo]) {
    const g = f.geometry
    const polys = g.type === 'MultiPolygon' ? g.coordinates : g.type === 'Polygon' ? [g.coordinates] : []
    for (const polygon of polys) for (const ring of polygon) trace(shape, ring, true)
  }
  for (const line of mesh(atlas, atlas.objects.countries as GeometryObject<{}>, (a, b) => a !== b)
    .coordinates)
    trace(borders, line, false)
  return { shape, borders }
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
    return baseMap(await response.json())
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
    unpack('countries-10m.json.gz')
      .then((response) => response.json())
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
  return hit.isPointInPath(tile?.path ?? base.shape, x, y, 'evenodd')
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
