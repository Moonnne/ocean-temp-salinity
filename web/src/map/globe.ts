import { watch } from 'vue'
import { useControls } from '../stores/controls'
import { element as el } from '../ui/dom'
import { toast } from '../ui/display'
import { globeRenderer, type SurfaceStyle } from './globeRenderer'
import {
  orientation,
  origin,
  project,
  unproject,
  startOnGlobe,
  GlobeMotion,
  basis,
  restoreRotation,
  rad,
} from './projection'
import { quat, type mat3 } from 'gl-matrix'
import { starfield } from './starfield'
import { places, translations } from './placeNames'
import { reserve, type Occupied } from './cartography'
import type { Viewport } from './tiles'
import type { Preferences } from '../data/preferences'
import type { Scene } from '../data/types'

export function createGlobe(
  prefs: Preferences,
  signal: AbortSignal,
  events: {
    save: () => void
    draw: () => void
    touch: () => void
    expand: (center: number[]) => void
    lost: () => void
  },
) {
  const ui = useControls(),
    root = el('globe'),
    canvas = el<HTMLCanvasElement>('planet'),
    labels = el<HTMLCanvasElement>('planetLabels'),
    ctx = labels.getContext('2d')!
  const sky = el<HTMLCanvasElement>('stars')
  const motion = matchMedia('(prefers-reduced-motion: reduce)')
  ui.spin = prefs.spin ?? !motion.matches
  ui.velocity = Number.isFinite(prefs.velocity) ? Math.max(0.25, Math.min(6, prefs.velocity!)) : 1
  ui.westward = !!prefs.westward
  const camera = new GlobeMotion(restoreRotation(prefs.rotation))
  const stars = starfield(sky)
  let renderer: ReturnType<typeof globeRenderer> | undefined
  let slide: { start: number; fromX: number; fromRadius: number; x: number; r: number } | undefined
  let width = 0,
    height = 0,
    dpr = 1,
    x = 0,
    y = 0,
    r = 0,
    raf = 0,
    last = 0,
    paused = 0,
    showNames = false
  let animation = 0,
    flat = 0,
    plane: Viewport | undefined,
    dirty = false
  const pointers = new Map<number, number[]>()
  // Keep the last projected frame over the map until its first flat draw completes.
  let fading = false,
    retire = 0,
    fade: Animation | undefined,
    ignoreWheelUntil = 0
  const visible = () => !root.hidden && !fading
  function stopFade() {
    cancelAnimationFrame(retire)
    if (fade) {
      fade.onfinish = null
      fade.cancel()
    }
    fade = undefined
    fading = false
    root.style.pointerEvents = ''
  }
  function revealFlat() {
    fading = true
    el('map').inert = false
    root.style.pointerEvents = 'none'
    pointers.clear()
    ignoreWheelUntil = performance.now() + 180
    retire = requestAnimationFrame(() => {
      retire = requestAnimationFrame(() => {
        if (motion.matches) {
          hide()
          return
        }
        fade = root.animate([{ opacity: 1 }, { opacity: 0 }], {
          duration: 145,
          easing: 'ease-out',
          fill: 'forwards',
        })
        fade.onfinish = hide
      })
    })
  }
  el('map').addEventListener(
    'wheel',
    (e) => {
      if (performance.now() < ignoreWheelUntil) {
        e.preventDefault()
        e.stopImmediatePropagation()
        ignoreWheelUntil = performance.now() + 100
      }
    },
    { capture: true, passive: false, signal },
  )
  function enable() {
    stopFade()
    if (!renderer)
      try {
        renderer = globeRenderer(canvas, events.draw)
      } catch (error) {
        console.warn('三维视图不可用', error)
        toast('三维视图不可用，已使用平面地图')
        return false
      }
    root.hidden = false
    el('map').inert = true
    return true
  }
  function hide() {
    stopFade()
    root.hidden = true
    el('map').inert = false
    pointers.clear()
    cancelAnimationFrame(raf)
    raf = 0
    slide = undefined
    camera.start(0)
    renderer?.dispose()
    renderer = undefined
    labels.width = sky.width = 1
    width = 0
    r = 0
    dirty = false
  }
  function names(matrix: mat3) {
    ctx.clearRect(0, 0, width, height)
    if (!showNames || flat > 0.15) return
    ctx.globalAlpha = Math.max(0, 1 - flat / 0.15)
    const occupied: Occupied = []
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.lineJoin = 'round'
    ctx.lineWidth = 3
    ctx.strokeStyle = 'rgba(2,16,37,.77)'
    ctx.fillStyle = '#f1faff'
    for (const [lon, lat, limit, name, en] of places) {
      if (limit < 0.11 || (r < 215 && limit < 1)) continue
      const [a, b, z] = project(matrix, lon, lat)
      if (z < 0.42) continue
      const px = x + r * a,
        py = y - r * b,
        sub = en || translations[name]
      const half = Math.max(name.length * 7, (sub?.length ?? 0) * 3) + 4
      if (
        Math.hypot(Math.abs(px - x) + half, Math.abs(py - y) + 15) > r * 0.98 ||
        !reserve(occupied, px, py, half, 18)
      )
        continue
      ctx.font = '600 13px system-ui'
      ctx.strokeText(name, px, py - 5)
      ctx.fillText(name, px, py - 5)
      if (sub) {
        ctx.font = '500 10px system-ui'
        ctx.strokeText(sub, px, py + 9)
        ctx.fillText(sub, px, py + 9)
      }
    }
  }
  function paint() {
    if (!renderer || !r || fading) return
    dirty = false
    // Grow the disk, then flatten the local spherical projection into the exact flat viewport.
    const t = flat * flat * (3 - 2 * flat)
    const radius = r + (Math.hypot(width, height) * 0.64 - r) * t
    const matrix = basis(camera.rotation)
    stars(camera.rotation, width, height, motion.matches)
    renderer.draw(
      (x + (width / 2 - x) * t) * dpr,
      (y + (height / 2 - y) * t) * dpr,
      radius * dpr,
      matrix,
      plane?.center ?? origin,
      t,
      (plane?.resolution ?? 0.25) / dpr,
    )
    names(matrix)
  }
  function schedule() {
    if (
      !raf &&
      visible() &&
      !animation &&
      !document.hidden &&
      (dirty || slide || camera.coasting || (ui.spin && !pointers.size))
    )
      raf = requestAnimationFrame(tick)
  }
  function tick(now: number) {
    raf = 0
    if (!visible() || animation || document.hidden) return
    if (slide) {
      const t = Math.min(1, Math.max(0, (now - slide.start) / 320))
      const amount = t * t * (3 - 2 * t)
      x = slide.fromX + (slide.x - slide.fromX) * amount
      r = slide.fromRadius + (slide.r - slide.fromRadius) * amount
      if (t === 1) slide = undefined
      dirty = true
    }
    if (camera.coasting) {
      camera.advance(now)
      if (!camera.coasting) events.save()
      dirty = true
    } else if (ui.spin && !pointers.size && now >= paused && now - last >= 32) {
      camera.spin((ui.westward ? -1 : 1) * ui.velocity * Math.min(0.08, (now - last) / 1000))
      last = now
      dirty = true
    }
    if (dirty) paint()
    schedule()
  }
  function update(scene: Scene | undefined, style: SurfaceStyle, left: number, right: number) {
    if (!renderer) return
    const w = root.clientWidth,
      h = root.clientHeight
    if (!w || !h) return
    const resized = width !== w || height !== h
    const ratio = Math.min(devicePixelRatio || 1, 2, Math.sqrt(3600000 / (w * h)))
    if (width !== w || height !== h || ratio !== dpr) {
      width = w
      height = h
      dpr = ratio
      canvas.width = labels.width = Math.round(w * dpr)
      canvas.height = labels.height = Math.round(h * dpr)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    }
    if (right - left < Math.min(340, w * 0.65)) {
      left = 0
      right = w
    }
    // Reserve the expanded toolbar and dock even when either control is collapsed.
    const top = Math.min(58, h * 0.15),
      bottom = h - Math.min(107, h * 0.23)
    const targetX = (left + right) / 2
    const radius = Math.max(1, Math.min(right - left, bottom - top) * 0.46)
    y = (top + bottom) / 2
    if (resized || motion.matches) {
      slide = undefined
      x = targetX
      r = radius
    } else if (targetX !== (slide?.x ?? x) || radius !== (slide?.r ?? r)) {
      slide = { start: performance.now(), fromX: x, fromRadius: r, x: targetX, r: radius }
    }
    showNames = style.names
    renderer.update(scene, style)
    dirty = true
    schedule()
  }
  function animate(next: Viewport, toGlobe: boolean, cancel: AbortSignal, face?: number[]) {
    if (animation || cancel.aborted || !enable()) return Promise.resolve(false)
    camera.start(0)
    const start = quat.clone(camera.rotation)
    if (toGlobe) {
      camera.rotation = orientation(next.center[0], next.center[1])
      events.draw()
      if (!motion.matches) root.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 130 })
    }
    const from = quat.clone(camera.rotation)
    const to = toGlobe ? (face ? restoreRotation(face) : from) : orientation(next.center[0], next.center[1])
    plane = next
    flat = toGlobe ? 1 : 0
    const turn = Math.abs(quat.dot(from, to)) < Math.cos(2 * rad)
    const duration = motion.matches ? 0 : turn ? 1020 : 740
    const began = performance.now()
    return new Promise<boolean>((resolve) => {
      function step(now: number) {
        const aborted = signal.aborted || cancel.aborted || !renderer
        const a = aborted ? 0 : duration ? Math.min(1, Math.max(0, (now - began) / duration)) : 1
        const b = toGlobe ? 1 - a : a,
          t = turn ? Math.min(1, (toGlobe ? Math.max(0, a - 0.55) : a) / 0.45) : a
        const mix = t * t * (3 - 2 * t)
        quat.slerp(camera.rotation, from, to, mix)
        flat = turn ? Math.max(0, (b - 0.45) / 0.55) : b
        paint()
        if (!aborted && a < 1) {
          animation = requestAnimationFrame(step)
          return
        }
        animation = 0
        flat = 0
        if (aborted) camera.rotation = start
        if (!aborted && !toGlobe) revealFlat()
        else if (aborted && toGlobe) hide()
        else {
          paint()
          schedule()
        }
        resolve(!aborted)
      }
      animation = requestAnimationFrame(step)
    })
  }
  function expand(px?: number, py?: number) {
    if (!visible() || animation || !r) return
    events.expand(
      unproject(
        basis(camera.rotation),
        px === undefined ? 0 : (px - x) / r,
        py === undefined ? 0 : (y - py) / r,
      ),
    )
  }
  root.addEventListener(
    'wheel',
    (e) => {
      e.preventDefault()
      if (e.deltaY < 0) expand(e.clientX, e.clientY)
    },
    { passive: false, signal },
  )
  root.addEventListener(
    'keydown',
    (e) => {
      if (e.key === '+' || e.key === '=' || e.key === 'Enter') {
        e.preventDefault()
        expand()
      }
    },
    { signal },
  )
  let pinch = 0
  const distance = () => {
    const [a, b] = [...pointers.values()]
    return Math.hypot(a[0] - b[0], a[1] - b[1])
  }
  root.addEventListener(
    'pointerdown',
    (e) => {
      if (e.button !== 0 || animation || fading) return
      root.setPointerCapture(e.pointerId)
      camera.start(e.timeStamp)
      events.touch()
      pointers.set(e.pointerId, [e.clientX, e.clientY])
      if (pointers.size === 2) pinch = distance()
    },
    { signal },
  )
  root.addEventListener(
    'pointermove',
    (e) => {
      const prev = pointers.get(e.pointerId)
      if (!prev || animation) return
      pointers.set(e.pointerId, [e.clientX, e.clientY])
      if (pointers.size === 2) {
        if (distance() > pinch + 14) {
          const [a, b] = [...pointers.values()]
          expand((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        }
      } else if (pointers.size === 1) {
        if (!r) return
        camera.drag(
          (prev[0] - x) / r,
          (y - prev[1]) / r,
          (e.clientX - x) / r,
          (y - e.clientY) / r,
          e.timeStamp,
        )
        dirty = true
        schedule()
      }
    },
    { signal },
  )
  root.addEventListener(
    'pointerup',
    (e) => {
      if (pointers.size === 1 && pointers.has(e.pointerId) && !animation && !motion.matches)
        camera.release(e.timeStamp)
    },
    { signal },
  )
  root.addEventListener(
    'lostpointercapture',
    (e) => {
      if (pointers.delete(e.pointerId) && !pointers.size) {
        paused = performance.now() + 3000
        events.save()
        schedule()
      }
    },
    { signal },
  )
  document.addEventListener(
    'visibilitychange',
    () => {
      last = performance.now()
      if (document.hidden) {
        if (camera.coasting) {
          camera.start(last)
          events.save()
        }
        cancelAnimationFrame(raf)
        raf = 0
      } else schedule()
    },
    { signal },
  )
  const stop = watch(
    () => [ui.spin, ui.westward, ui.velocity],
    () => {
      events.save()
      schedule()
    },
  )
  canvas.addEventListener(
    'webglcontextlost',
    (e) => {
      e.preventDefault()
      if (fading) hide()
      else if (visible()) {
        hide()
        events.lost()
        toast('三维绘制中断，已切换平面地图')
      }
    },
    { signal },
  )
  signal.addEventListener(
    'abort',
    () => {
      stop()
      hide()
    },
    { once: true },
  )
  ui.globe = startOnGlobe(prefs) && enable()
  return {
    update,
    animate,
    expand,
    visible,
    angles: () => unproject(basis(camera.rotation), 0, 0),
    rotation: () => Array.from(camera.rotation),
    transitioning: () => !!animation,
    busy: () => !!animation || !!pointers.size,
    reset() {
      camera.start(0)
      camera.rotation = restoreRotation()
      paint()
      events.save()
    },
  }
}
