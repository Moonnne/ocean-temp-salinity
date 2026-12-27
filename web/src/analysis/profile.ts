import { element as el } from '../ui/dom'
import { unitLabel, fmt } from '../ui/format'
import type { Profile } from './profileData'
import { matchDepth } from '../map/grid'
export function plotProfile({ values, meta: m }: Profile, depth: number) {
  const svg = el('profilePlot'),
    z = m.depths_m,
    unit = unitLabel(m.units)
  const valid = values.filter((v): v is number => v !== null)
  const i = matchDepth(z, depth)
  el('profileTitle').textContent = (m.variable === 'so' ? '盐度' : '位温') + ' · ' + unit
  el('profileDate').textContent = m.selected_time.slice(0, 16).replace('T', ' ') + ' UTC'
  svg.replaceChildren()
  const note = el('profileNote')
  note.textContent = z.length === 1 ? '当前数据集仅含单层深度' : !valid.length ? '该格点各层均缺测' : '当前层'
  note.textContent += '  ·  ' + depth.toFixed(2) + ' m  /  ' + fmt(values[i]) + ' ' + unit
  svg.hidden = z.length < 2 || !valid.length
  if (svg.hidden) return
  const w = svg.clientWidth,
    h = svg.clientHeight,
    l = 57,
    r = w - 28,
    top = 42,
    bottom = h - 28
  const span = Math.max(0.2, Math.max(...valid) - Math.min(...valid))
  const min = Math.min(...valid) - span * 0.12,
    max = Math.max(...valid) + span * 0.12
  const x = (v: number) => l + ((v - min) / (max - min)) * (r - l)
  const dz = Math.max(1, ...z),
    y = (v: number) => top + (v / dz) * (bottom - top)
  const shape = (type: string, attrs: Record<string, string | number>, text?: string) => {
    const e = document.createElementNS('http://www.w3.org/2000/svg', type)
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v))
    if (text) e.textContent = text
    svg.append(e)
    return e
  }
  const line = (x1: number, y1: number, x2: number, y2: number) =>
    shape('line', { x1, y1, x2, y2, stroke: 'var(--line)', 'stroke-width': 1 })
  const label = (x: number, y: number, text: string, anchor = 'middle') =>
    shape('text', { x, y, 'text-anchor': anchor, fill: 'var(--text-2)', stroke: 'none' }, text)
  label(0, 21, 'm ↓', 'start')
  for (let k = 0; k <= 4; k++) {
    const v = min + ((max - min) * k) / 4
    label(x(v), 21, fmt(v))
    line(x(v), top, x(v), bottom)
  }
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 250, 500, 1000, 2000].find((a) => a >= dz / 7) ?? 5000
  for (let v = 0; v <= dz; v += step) {
    line(l, y(v), r, y(v))
    label(l - 10, y(v) + 5, String(v), 'end')
  }
  shape('line', {
    x1: l,
    x2: r,
    y1: y(depth),
    y2: y(depth),
    stroke: 'var(--accent)',
    'stroke-width': 1.3,
    'stroke-dasharray': '5 4',
  })
  let path = '',
    connected = false
  values.forEach((v, k) => {
    if (v === null) {
      connected = false
      return
    }
    path += (connected ? 'L' : 'M') + x(v) + ' ' + y(z[k])
    connected = true
  })
  shape('path', { d: path, stroke: 'var(--selected)', 'stroke-width': 2.5, fill: 'none' })
  values.forEach((v, k) => {
    if (v === null) return
    const node = shape('circle', {
      cx: x(v),
      cy: y(z[k]),
      r: k === i ? 6 : 4,
      stroke: 'var(--button-text)',
      fill: k === i ? 'var(--accent)' : '#0369a1',
    })
    const title = document.createElementNS(svg.namespaceURI, 'title')
    title.textContent = z[k] + ' m · ' + fmt(v) + ' ' + unit
    node.append(title)
    if (k === i) node.style.filter = 'drop-shadow(0 0 5px #38bdf8)'
    if (z.length <= 8 && (k === 0 || y(z[k]) - y(z[k - 1]) >= 19)) {
      const left = x(v) > r - 62
      label(x(v) + (left ? -11 : 11), y(z[k]) + (i === k ? -9 : 5), fmt(v), left ? 'end' : 'start')
    }
  })
}
