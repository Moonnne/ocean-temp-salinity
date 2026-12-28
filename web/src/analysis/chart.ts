import { runLabel, utcDay, fmt } from '../ui/format'
import type { alignSeries } from './series'

type Value = number | null
export type Line = {
  name: string
  title: string
  color: string
  values: Value[]
  key: string
  model?: boolean
}
type Aligned = ReturnType<typeof alignSeries>
export function chartLines({ observations, predictions }: Aligned) {
  const lines: Line[] = [
    {
      name: '源场',
      title: '已发布源场',
      key: 'source',
      color: 'var(--source)',
      values: observations,
    },
  ]
  for (const run of predictions) {
    const name = run.provider === 'copernicus' ? 'Copernicus' : runLabel(run)
    lines.push({
      key: run.forecast_id,
      name,
      title: runLabel(run),
      color: 'var(--' + run.provider + ')',
      model: run.provider === 'model',
      values: run.values,
    })
  }

  return lines
}

export function drawChart(
  svg: SVGSVGElement,
  aligned: Aligned,
  base: number,
  lines: Line[],
  hidden: Set<string>,
  hover: (i: number, x: number) => void,
) {
  const { dates, predictions } = aligned
  svg.replaceChildren()
  const w = svg.clientWidth,
    h = svg.clientHeight,
    left = 49,
    right = w - 22,
    top = 30,
    bottom = h - 32
  svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h)
  const x = (i: number) => left + ((right - left) * i) / (dates.length - 1)
  const numbers = lines.flatMap((l) => l.values).filter((v): v is number => v !== null && Number.isFinite(v))
  const low = numbers.length ? Math.min(...numbers) : 0,
    high = numbers.length ? Math.max(...numbers) : 1
  const pad = Math.max(0.025, (high - low) * 0.11),
    min = low - pad,
    max = high + pad
  const y = (v: number) => bottom - ((bottom - top) * (v - min)) / (max - min)
  const shape = (
    type: string,
    attrs: Record<string, string | number>,
    parent: SVGElement = svg,
    text?: string,
  ) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', type)
    for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, String(value))
    if (text !== undefined) node.textContent = text
    parent.append(node)
    return node
  }
  const label = (x: number, y: number, text: string, anchor = 'middle', color = 'var(--text-2)') =>
    shape('text', { x, y, 'text-anchor': anchor, fill: color, stroke: 'none' }, svg, text)
  const today = utcDay()
  const lastPast = dates.filter((day) => day <= today).length - 1
  if (lastPast < dates.length - 1) {
    const start = x(Math.max(0, lastPast))
    shape('rect', {
      x: start,
      y: top,
      width: right - start,
      height: bottom - top,
      fill: '#38bdf80c',
      stroke: 'none',
    })
  }
  for (let i = 0; i <= 4; i++) {
    const v = min + ((max - min) * i) / 4
    shape('line', { x1: left, x2: right, y1: y(v), y2: y(v), stroke: 'var(--line)', 'stroke-width': 1 })
    if (numbers.length) label(left - 7, y(v) + 5, fmt(v), 'end')
  }
  for (const i of right - left < 240 ? [0, base, dates.length - 1] : [0, 3, base, base + 4, dates.length - 1])
    label(
      x(i),
      h - 8,
      dates[i].slice(5).replace('-', '/'),
      'middle',
      i === base ? 'var(--accent)' : 'var(--text-2)',
    )
  shape('line', {
    x1: x(base),
    x2: x(base),
    y1: top - 6,
    y2: bottom,
    stroke: 'var(--accent)',
    'stroke-width': 1,
    'stroke-dasharray': '4 4',
  })
  label(x(base), 16, '基准日', 'middle', 'var(--accent)')
  if (lastPast >= 0 && predictions.some((l) => l.values.slice(0, lastPast + 1).some((v) => v !== null)))
    label(left, 16, '历史预报', 'start')
  if (lastPast < dates.length - 1) label(right - 5, 16, '未来预报', 'end')
  const guide = shape('g', {})
  const dismiss = () => {
    guide.replaceChildren()
    hover(-1, 0)
  }
  for (const line of lines) {
    const group = shape('g', { stroke: line.color, 'stroke-width': line.model ? 2.5 : 2, fill: 'none' })
    if (line.model) group.classList.add('aiCurve')
    const source = line.key === 'source'
    const path = (from: number, to: number, dashed: boolean) => {
      let d = '',
        connected = false
      for (let i = from; i <= to; i++) {
        const v = line.values[i]
        if (v === null || !Number.isFinite(v)) {
          connected = false
          continue
        }
        d += (connected ? 'L' : 'M') + x(i) + ',' + y(v)
        connected = true
      }
      if (d) shape('path', { d, 'stroke-dasharray': dashed ? '4 3' : 'none' }, group)
    }
    if (source) path(0, dates.length - 1, false)
    else {
      path(0, lastPast, true)
      if (lastPast < dates.length - 1) path(Math.max(0, lastPast), dates.length - 1, false)
    }
    line.values.forEach((v, i) => {
      if (v === null || !Number.isFinite(v)) return
      const past = !source && i <= lastPast
      shape(
        'circle',
        {
          cx: x(i),
          cy: y(v),
          r: source && i === base ? 3.4 : past ? 3.1 : 2.5,
          fill: past ? 'var(--abyss-900)' : line.color,
          stroke: past ? line.color : 'none',
          'stroke-width': 1.6,
        },
        group,
      )
    })
    if (hidden.has(line.key)) group.style.display = 'none'
  }
  if (!numbers.length) label((left + right) / 2, h / 2, '此格点暂无有效值')
  else if (!predictions.length) label(right, top + 16, '暂无可用预报', 'end')
  // Reposition two SVG elements during playback without rebuilding paths or the daily table.
  const marker = shape('g', { id: 'playhead', 'pointer-events': 'none' })
  shape('line', { y1: top, y2: bottom, stroke: 'var(--source)', 'stroke-width': 1.4, opacity: 0.85 }, marker)
  const dot = shape(
    'circle',
    { r: 4.6, fill: 'var(--abyss-900)', stroke: 'var(--source)', 'stroke-width': 2 },
    marker,
  )
  const cursor = (position: number, value: Value) => {
    marker.setAttribute('visibility', position < 0 ? 'hidden' : 'visible')
    marker.setAttribute('transform', 'translate(' + x(position) + ' 0)')
    dot.setAttribute('visibility', value === null || position < 0 ? 'hidden' : 'visible')
    if (value !== null) dot.setAttribute('cy', String(y(value)))
  }

  svg.append(guide)
  let current = base
  function inspect(i: number) {
    current = i
    guide.replaceChildren()
    const px = x(i)
    shape(
      'line',
      { x1: px, x2: px, y1: top - 3, y2: bottom, stroke: 'var(--chart-guide)', 'stroke-width': 1 },
      guide,
    )
    for (const line of lines) {
      const val = line.values[i]
      if (hidden.has(line.key)) continue
      if (val !== null && Number.isFinite(val)) {
        shape(
          'circle',
          { cx: px, cy: y(val), r: 4, stroke: line.color, fill: 'var(--abyss-900)', 'stroke-width': 2 },
          guide,
        )
      }
    }
    hover(i, px / w)
  }
  svg.onpointermove = (e) => {
    const rect = svg.getBoundingClientRect(),
      px = ((e.clientX - rect.left) / rect.width) * w
    inspect(
      Math.max(
        0,
        Math.min(dates.length - 1, Math.round(((px - left) / (right - left)) * (dates.length - 1))),
      ),
    )
  }
  svg.onpointerleave = dismiss
  svg.onblur = dismiss

  svg.onkeydown = (e) => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault()
      inspect(Math.max(0, Math.min(dates.length - 1, current + (e.key === 'ArrowRight' ? 1 : -1))))
    }
  }
  return { cursor, dismiss }
}
