import { button, element as el, select, options } from './dom'
import { tables, colorScale } from '../palette'
import { mountIcon } from './icons'

export function palettePicker() {
  const box = el('palettes'),
    trigger = button('paletteButton'),
    value = select('palette')
  options(
    'palette',
    Array.from(tables.keys(), (k) => [k, k]),
  )
  const show = (open: boolean) => {
    box.hidden = !open
    trigger.ariaExpanded = String(open)
  }
  for (const name of tables.keys()) {
    const b = document.createElement('button'),
      bar = document.createElement('span')
    bar.style.background = colorScale(name, 0, 1, 32, 0).gradient
    b.append(bar, name)
    b.value = name
    b.title = '使用 ' + name
    b.onclick = () => {
      value.value = name
      value.dispatchEvent(new Event('input'))
      show(false)
      trigger.focus()
    }
    box.append(b)
  }
  trigger.onclick = () => show(box.hidden)
  document.addEventListener('pointerdown', (e) => {
    if (!trigger.parentElement!.contains(e.target as Node)) show(false)
  })
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !box.hidden) {
      show(false)
      trigger.focus()
      e.preventDefault()
    }
  })
  return () => {
    for (const b of box.querySelectorAll('button')) {
      const active = b.value === value.value
      b.ariaPressed = String(active)
      if (active) {
        const arrow = document.createElement('i')
        trigger.replaceChildren(...Array.from(b.childNodes, (n) => n.cloneNode(true)), arrow)
        mountIcon(arrow, 'down')
      }
    }
  }
}

const depthLabel = (z: number) => (z < 10 ? z.toFixed(1) : Math.round(z).toString())
export function depthRail() {
  const track = el('depthTrack'),
    depth = select('depth')
  let levels: number[] = [],
    positions: number[] = [],
    index = 0,
    drag = false,
    timer = 0
  function mark(i: number) {
    index = i
    track.setAttribute('aria-valuenow', String(i))
    track.setAttribute('aria-valuetext', depthLabel(levels[i]) + ' m')
    track.style.setProperty('--progress', positions[i] + '%')
    // Cull by projected separation, including densely spaced surface levels.
    let last = -Infinity
    const h = track.clientHeight / 100
    Array.from(track.children).forEach((tick, j) => {
      tick.classList.toggle('currentDepth', i === j)
      const y = positions[j] * h
      const visible = i === j || (y - last >= 23 && Math.abs(y - positions[i] * h) >= 23)
      tick.classList.toggle('labelled', visible)
      if (visible) last = y
    })
  }
  function commit() {
    clearTimeout(timer)
    if (index >= 0 && String(index) !== depth.value) {
      depth.value = String(index)
      depth.dispatchEvent(new Event('change'))
    }
  }
  function move(e: PointerEvent) {
    if (!drag || !levels.length) return
    const rect = track.getBoundingClientRect(),
      t = ((e.clientY - rect.top) / rect.height) * 100
    const i = positions.reduce(
      (best, p, j) => (Math.abs(p - t) < Math.abs(positions[best] - t) ? j : best),
      0,
    )
    if (i !== index) {
      mark(i)
      clearTimeout(timer)
      timer = window.setTimeout(commit, 85)
    }
  }
  track.onpointerdown = (e) => {
    if (e.button !== 0) return
    drag = true
    track.setPointerCapture(e.pointerId)
    track.focus()
    move(e)
  }
  track.onpointermove = move
  track.onlostpointercapture = () => {
    drag = false
    commit()
  }
  track.onkeydown = (e) => {
    const n = levels.length
    const target: Record<string, number> = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: n - 1 }
    if (target[e.key] === undefined || !n) return
    e.preventDefault()
    mark(Math.max(0, Math.min(n - 1, target[e.key])))
    commit()
  }
  new ResizeObserver(() => {
    if (index >= 0 && levels.length) mark(index)
  }).observe(track)
  return (values: number[], selected: number) => {
    el('rail').hidden = false
    if (levels.join() !== values.join()) {
      clearTimeout(timer)
      levels = values
      track.classList.toggle('single', levels.length === 1)
      const last = levels.at(-1) ?? 1
      positions = levels.map((v, i) =>
        levels.length === 1
          ? 0
          : 100 * ((0.7 * i) / (levels.length - 1) + (0.3 * (v - levels[0])) / Math.max(1, last - levels[0])),
      )
      track.replaceChildren(
        ...levels.map((v, i) => {
          const span = document.createElement('span')
          span.style.top = positions[i] + '%'
          span.textContent = depthLabel(v)
          span.title = v.toFixed(3) + ' m'
          return span
        }),
      )
      track.setAttribute('aria-valuemin', '0')
      track.setAttribute('aria-valuemax', String(levels.length - 1))
    }
    if (drag) return
    if (selected >= 0) mark(selected)
    else {
      index = -1
      track.setAttribute('aria-valuetext', '缺层')
      track.querySelector('.currentDepth')?.classList.remove('currentDepth')
    }
    el('rail').classList.toggle('missing', selected < 0)
  }
}

export function scaleBar(res: number, lat: number, minRes: number) {
  const km = res * 111.195 * Math.max(0.01, Math.cos((lat * Math.PI) / 180))
  // At the zoom limit aim for 10 km, using shorter distances near the poles.
  const target = Math.min(144 * km, 10 * (res / minRes))
  const mag = 10 ** Math.floor(Math.log10(target)),
    length = mag * ([5, 2, 1].find((n) => mag * n <= target) ?? 1)
  const bar = el('scaleBar')
  const width = Math.round(length / km) + 'px'
  const text = +length.toPrecision(4) + ' km'
  if (bar.style.width !== width) bar.style.width = width
  if (bar.textContent !== text) bar.textContent = text
}
