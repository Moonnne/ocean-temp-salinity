import { PlaceKind, regions, places, gazetteer, translations } from './placeNames'
import { longitude } from './world'

export interface MapSettings {
  offsetX?: number
  offsetY?: number
  moving: boolean
  lines: boolean
  names: boolean
  contours: boolean
  smooth: boolean
  sidebarInset: number
  left: number
  right: number
  bottom: number
  top: number
  scale: number
}

export type Occupied = number[][]
export function reserve(occupied: Occupied, x: number, y: number, rx: number, ry: number) {
  if (occupied.some(([a, b, w, h]) => Math.abs(a - x) < w + rx && Math.abs(b - y) < h + ry)) return false
  occupied.push([x, y, rx, ry])
  return true
}

export function geography(
  ctx: CanvasRenderingContext2D,
  west: number,
  north: number,
  r: number,
  settings: MapSettings,
  w: number,
  h: number,
  theme: Pick<CSSStyleDeclaration, 'getPropertyValue'>,
) {
  const edge = w - settings.right - 10
  const { top, bottom, offsetY: py = 0 } = settings
  const px = (settings.offsetX ?? 0) + settings.sidebarInset
  // Layout in CSS pixels. Reserve space for zoom, scale, layer controls and credits.
  const occupied: Occupied = [
    [px + 59, bottom - 87, 59, 87],
    [px + 80, top + 47, 80, 27],
    [edge - 140, bottom - 10, 140, 11],
  ]
  if (settings.left > px)
    occupied.push([(settings.left + px + 28) / 2, top + 260, (settings.left - px + 28) / 2, 255])
  ctx.save()
  ctx.lineJoin = 'round'
  const size = settings.scale
  if (settings.lines) {
    const step = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60].find((s) => s / r >= 132) || 60
    const label = (v: number, axis: string) =>
      Math.abs(+v.toFixed(2)) + '°' + (Math.abs(v) < 0.0001 ? '' : axis)
    const labels: [string, number, number][] = []
    ctx.beginPath()
    for (let v = Math.ceil(west / step) * step; v <= west + w * r + 1e-6; v += step) {
      const x = (v - west) / r
      ctx.moveTo(x, 0)
      ctx.lineTo(x, h)
      const lon = longitude(v)
      if (x > px + 32 && x < edge - 36) labels.push([label(lon, lon < 0 ? 'W' : 'E'), x, top + 15])
    }
    for (
      let v = Math.ceil(Math.max(-90, north - h * r) / step) * step;
      v <= Math.min(90, north) + 1e-6;
      v += step
    ) {
      const y = (north - v) / r
      ctx.moveTo(0, y)
      ctx.lineTo(w, y)
      if (y > top + 35 && y < bottom - 10 && Math.abs(v) < 90)
        labels.push([label(v, v < 0 ? 'S' : 'N'), edge - 22, y - 9])
    }
    ctx.lineWidth = 2
    ctx.strokeStyle = '#04102740'
    ctx.stroke()
    ctx.lineWidth = 0.9
    ctx.strokeStyle = '#f4fcff66'
    ctx.stroke()
    ctx.font = '600 ' + 13 * size + 'px Barlow,sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.lineWidth = 3.2
    ctx.strokeStyle = theme.getPropertyValue('--map-outline')
    ctx.fillStyle = theme.getPropertyValue('--map-label')
    for (const [label, x, y] of labels) {
      if (!reserve(occupied, x, y, ctx.measureText(label).width / 2 + 4, 10)) continue
      ctx.strokeText(label, x, y)
      ctx.fillText(label, x, y)
    }
  }
  if (settings.names) {
    const outline = theme.getPropertyValue('--map-outline')
    const seaColor = theme.getPropertyValue('--map-label')
    const cityColor = theme.getPropertyValue('--map-city')
    const countryColor = theme.getPropertyValue('--map-country')
    const zoom = Math.log2(360 / (256 * r)),
      seen = new Set<string>()
    const available = (x: number, y: number, rx: number, ry: number) =>
      x - rx > px + 4 &&
      x + rx < edge &&
      y > top + ry + 6 &&
      y < bottom - ry - 5 &&
      (settings.left === px || x - rx > settings.left + 24 || y > py + 565)
    function place(lng: number, lat: number, name: string, en: string, kind: PlaceKind, large = false) {
      const y = (north - lat) / r
      if (y < top || y > bottom) return
      const sea = kind === PlaceKind.Sea,
        country = kind === PlaceKind.Country,
        centerCity = kind === PlaceKind.ProvincialCenter,
        city = kind === PlaceKind.City || centerCity
      for (let lon = lng + 360 * Math.ceil((west - lng) / 360); lon <= west + w * r; lon += 360) {
        const x = (lon - west) / r,
          world = Math.floor((lon + 180) / 360)
        const id = (s: string) => world + '/' + s.toLowerCase().replaceAll(' ', '')
        if (!city && (seen.has(id(name)) || (en && seen.has(id(en))))) continue
        const font = (large ? 18 : sea ? 15 : country ? 14 : city && !centerCity ? 12 : 13) * size
        const primary = '600 ' + font + 'px "Microsoft YaHei",sans-serif'
        const secondary = '500 ' + 11.5 * size + 'px Barlow,sans-serif'
        ctx.font = primary
        const half = ctx.measureText(name).width / 2
        const subtitle = !!en
        ctx.font = secondary
        const rx = Math.max(half, subtitle ? ctx.measureText(en).width / 2 : 0) + 8,
          ry = subtitle ? 20 : 12
        const choices = city ? [x + rx + 3, x - rx - 3] : [x]
        const center = choices.find(
          (cx) =>
            available(cx, y, rx, ry) && reserve(occupied, cx, y, rx + (city ? 28 : 0), ry + (city ? 12 : 0)),
        )
        if (center === undefined) continue
        seen.add(id(name))
        if (en) seen.add(id(en))
        ctx.textAlign = 'center'
        ctx.textBaseline = 'middle'
        ctx.lineWidth = 3
        ctx.strokeStyle = outline
        ctx.fillStyle = sea ? seaColor : country ? countryColor : cityColor
        if (city) {
          ctx.beginPath()
          ctx.arc(x, y, centerCity ? 3.5 : 2, 0, 2 * Math.PI)
          ctx.stroke()
          ctx.fill()
        }
        ctx.font = primary
        const ty = y - (subtitle ? 6 : 0)
        ctx.strokeText(name, center, ty)
        ctx.fillText(name, center, ty)
        if (subtitle) {
          ctx.font = secondary
          ctx.lineWidth = 2.6
          ctx.strokeText(en, center, y + 10)
          ctx.fillText(en, center, y + 10)
        }
      }
    }
    // Keep curated current names, then fill free space in descending importance.
    for (const [x, y, max, name, en] of places) {
      if ((name === '中国' && max === 1 && r < 0.055) || r > max || (max === 1 && en && r < 0.095)) continue
      place(
        x,
        y,
        name,
        en ?? translations[name] ?? '',
        en ? PlaceKind.Sea : regions.has(name) ? PlaceKind.Region : PlaceKind.Country,
        max === 1,
      )
    }
    for (const [x, y, min, kind, name, en] of gazetteer) {
      if (min > zoom + 0.5) continue
      if (kind === PlaceKind.Sea && min <= 1 && zoom > 4) continue
      place(x, y, name, en, kind)
    }
  }
  ctx.restore()
  return occupied
}
