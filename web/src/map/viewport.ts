import MapView from 'ol/Map'
import View from 'ol/View'
import { inAndOut } from 'ol/easing'
import { defaults } from 'ol/interaction/defaults'
import { geographic, near } from './world'
import { onLand } from './atlas'
import { renderer } from './raster'
import { probe } from './grid'
import { button, input, element as el } from '../ui/dom'
import { locationLabel, unitLabel } from '../ui/format'
import type { Scene } from '../data/types'
import type { Scale } from '../palette'
import type { Preferences } from '../data/preferences'
import { scaleBar } from '../ui/workbench'
import { toast } from '../ui/display'

interface MapEvents {
  scene: () => Scene | undefined
  colors: () => { scale: Scale; smooth: boolean }
  onMoveStart: () => void
  onMove: () => void
  onResize: () => void
  onPick: () => void
  save: () => void
}

export function createMap(prefs: Preferences, events: MapEvents) {
  let pinned = prefs.point,
    hover: number[] | undefined
  let hoverLand = false,
    hoverFrame = 0,
    drawId = 0
  function fold(id: 'dock' | 'depthPanel', closed: boolean) {
    const isDock = id === 'dock',
      toggle = button(isDock ? 'dockToggle' : 'depthToggle')
    toggle.ariaExpanded = String(!closed)
    toggle.ariaLabel = toggle.title = (closed ? '展开' : '收起') + (isDock ? '时间轴' : '深度条')
    if (isDock) {
      el('timeTip').hidden = true
      document.body.classList.toggle('dockClosed', closed)
      el(id).inert = closed || el(id).ariaBusy === 'true'
    } else el(id).inert = closed
  }
  fold('dock', prefs.dockClosed === true)
  fold('depthPanel', prefs.depthClosed === true)

  const view = new View({
    projection: 'EPSG:4326',
    extent: [-Infinity, -90, Infinity, 90],
    multiWorld: true,
    showFullExtent: true,
    enableRotation: false,
    smoothExtentConstraint: false,
    smoothResolutionConstraint: false,
    minZoom: -3,
    maxZoom: 10.5,
    center: [0, 0],
    zoom: 1,
  })
  const map = new MapView({
    target: 'map',
    view,
    layers: [],
    controls: [],
    interactions: defaults({ onFocusOnly: false }),
  })
  let globalResolution = 0
  const world = () => view.getResolution()! >= globalResolution - 1e-8
  // Use the target layout during transitions so the map never follows intermediate panel positions.
  const dockHeight = () => (document.body.classList.contains('dockClosed') ? 0 : el('dock').offsetHeight)
  const layerWidth = () => (el('options').hidden ? 0 : el('options').offsetWidth)
  function resizeWorld(reset: boolean) {
    const size = map.getSize()
    if (!size?.every((v) => v > 0)) return
    const top = document.querySelector('header')!.getBoundingClientRect().bottom
    const end = size[1] - dockHeight()
    globalResolution = Math.max(360 / size[0], 180 / Math.max(1, end - top))
    view.setMinZoom(Math.log2(360 / 256 / globalResolution))
    if (reset) {
      view.setResolution(globalResolution)
      view.setCenter([0, 0])
    }
  }
  resizeWorld(true)
  if (
    prefs.center?.length === 2 &&
    prefs.center.every(Number.isFinite) &&
    Number.isFinite(prefs.zoom) &&
    (prefs.world || view.getResolutionForZoom(prefs.zoom!) < globalResolution)
  ) {
    if (!prefs.world) view.setZoom(prefs.zoom!)
    view.setCenter(geographic(prefs.center))
  }
  const extent = () => view.calculateExtent(map.getSize())
  const viewport = () => ({ extent: extent(), resolution: view.getResolution()!, center: view.getCenter()! })

  const paint = renderer(el('gpu'), el('raster'), el('overlay'), el('curves'), draw)

  let inMotion = false
  function draw() {
    if (!drawId)
      drawId = requestAnimationFrame(() => {
        drawId = 0
        const scene = events.scene(),
          { scale, smooth } = events.colors()
        const drawer = document.querySelector<HTMLElement>('#point:not([hidden]),#management:not([hidden])')
        const right = drawer ? innerWidth - drawer.offsetLeft + 12 : 100
        paint(
          scene,
          scale,
          {
            smooth,
            scale: Number(getComputedStyle(document.documentElement).getPropertyValue('--scale')) || 1,
            top: document.querySelector('header')!.offsetHeight,
            moving: inMotion || view.getAnimating() || view.getInteracting(),
            lines: input('lines').checked,
            names: input('names').checked,
            contours: input('contours').checked,
            left: layerWidth(),
            right,
            bottom: innerHeight - dockHeight(),
          },
          map.getSize()!,
          extent(),
        )
        scaleBar(view.getResolution()!, view.getCenter()![1], view.getMinResolution())
        button('minus').disabled = world()
        button('plus').disabled = view.getResolution()! <= view.getMinResolution() + 1e-9
        marker()
        const land = hover && !hoverFrame ? onLand(geographic(hover)) : hoverLand
        if (!hoverFrame && (lastProbe !== scene?.left || land !== hoverLand)) {
          hoverLand = land
          readout()
        } else if (
          !hoverFrame &&
          hover &&
          scene &&
          scene.left.depthIndex >= 0 &&
          !el('probe').hidden &&
          !hoverLand
        ) {
          const value = probe(scene, hover)?.value
          const text = value !== undefined && Number.isFinite(value) ? value.toFixed(2) : '缺测'
          if (el('reading').textContent !== text) el('reading').textContent = text
          const badge = el('readingEstimate'),
            estimated = scene.weight > 0 && text !== '缺测'
          if (badge.hidden === estimated) badge.hidden = !estimated
          el('readingUnit').textContent = text === '缺测' ? '' : unitLabel(scene.left.metadata.units)
        }
      })
  }
  function marker() {
    if (pinned) {
      const [west, , east] = extent()
      if (pinned[0] < west || pinned[0] > east) pinned = [near(pinned[0], view.getCenter()![0]), pinned[1]]
    }
    const pixel = pinned && map.getPixelFromCoordinate(pinned)
    el('pin').hidden = !pixel
    if (pixel) {
      el('pin').style.left = pixel[0] + 'px'
      el('pin').style.top = pixel[1] + 'px'
    }
  }
  let lastProbe: Scene['left'] | undefined
  function readout() {
    const scene = events.scene()
    lastProbe = scene?.left
    const card = el('probe')
    if (!scene || !hover || Math.abs(hover[1]) > 90) {
      card.hidden = true
      return
    }
    const m = scene.left
    const pixel = map.getPixelFromCoordinate(hover)
    if (!pixel) {
      card.hidden = true
      return
    }
    const data = probe(scene, hover),
      land = hoverLand
    el('coords').textContent = locationLabel(geographic(hover))
    el('readingUnit').textContent = el('bounds').textContent = ''
    if (land || !data || m.depthIndex < 0) {
      el('reading').textContent = land
        ? '陆地'
        : m.depthIndex < 0
          ? '缺层'
          : hover[1] < m.metadata.latitude_edges.at(-1)!
            ? '缺测'
            : '加载中'
    } else {
      const { value, box } = data
      el('reading').textContent = Number.isFinite(value) ? value.toFixed(2) : '缺测'
      el('readingUnit').textContent = Number.isFinite(value) ? unitLabel(m.metadata.units) : ''
      const [w, s, e, n] = box
      el('bounds').textContent =
        w.toFixed(2) + '° – ' + e.toFixed(2) + '° / ' + s.toFixed(2) + '° – ' + n.toFixed(2) + '°'
    }
    el('readingEstimate').hidden = !scene.weight || land || !Number.isFinite(data?.value)
    card.hidden = false
    const [x, y] = pixel
    const drawer = el('point').hidden ? el('management') : el('point')
    const edge = drawer.hidden ? innerWidth - 98 : drawer.offsetLeft - 8
    card.style.left =
      Math.max(6, x + card.offsetWidth + 30 > edge ? x - card.offsetWidth - 18 : x + 18) + 'px'
    card.style.top =
      Math.max(
        54,
        y + card.offsetHeight + 24 > innerHeight - dockHeight() ? y - card.offsetHeight - 16 : y + 16,
      ) + 'px'
  }

  const motion = matchMedia('(prefers-reduced-motion: reduce)')
  const duration = (ms: number) => (motion.matches ? 0 : ms)
  function returnToWorld() {
    view.cancelAnimations()
    const start = view.getResolution()!,
      ratio = globalResolution / start
    // Smooth the zoom across large scale changes, using the nearest wrapped world.
    view.animate({
      center: [near(0, view.getCenter()![0]), 0],
      resolution: globalResolution,
      duration: duration(620),
      easing: Math.abs(ratio - 1) < 1e-6 ? inAndOut : (t) => (ratio ** inAndOut(t) - 1) / (ratio - 1),
    })
  }
  map.on('movestart', () => {
    inMotion = true
    events.onMoveStart()
    hover = undefined
    el('probe').hidden = true
  })
  el('map').addEventListener(
    'wheel',
    () => {
      hover = undefined
    },
    { passive: true },
  )
  map.on('postrender', draw)
  map.on('moveend', () => {
    inMotion = false
    draw()
    events.onMove()
  })
  map.on('change:size', () => {
    resizeWorld(world())
    events.onResize()
  })
  map.on('pointermove', (e) => {
    if (inMotion || e.dragging) return
    hover = e.coordinate
    if (!hoverFrame)
      hoverFrame = requestAnimationFrame(() => {
        hoverFrame = 0
        hoverLand = !!hover && onLand(geographic(hover))
        readout()
      })
  })
  el('map').onpointerleave = () => {
    hover = undefined
    el('probe').hidden = true
  }
  map.on('singleclick', (e) => {
    if (!events.scene() || Math.abs(e.coordinate[1]) > 90) return
    if (onLand(geographic(e.coordinate))) {
      toast('陆地 · 请选择海洋格点')
      return
    }
    pinned = e.coordinate
    hover = undefined
    marker()
    readout()
    events.onPick()
    draw()
  })
  button('dockToggle').onclick = () => {
    const fit = world(),
      center = view.getCenter()
    fold('dock', !el('dock').inert)
    resizeWorld(fit)
    if (fit && center) view.setCenter(center)
    events.onResize()
    draw()
    events.save()
  }
  button('depthToggle').onclick = () => {
    fold('depthPanel', !el('depthPanel').inert)
    events.save()
  }

  button('plus').onclick = () => {
    view.animate({ zoom: view.getZoom()! + 1, duration: duration(240) })
  }
  button('minus').onclick = () => {
    view.animate({ zoom: view.getZoom()! - 1, duration: duration(240) })
  }
  button('home').onclick = returnToWorld

  return {
    draw,
    viewport,
    point: () => pinned && geographic(pinned),
    clear() {
      pinned = undefined
      marker()
      draw()
    },
    preferences: () => ({
      center: geographic(view.getCenter()!),
      zoom: view.getZoom(),
      world: world(),
      point: pinned && geographic(pinned),
      dockClosed: document.body.classList.contains('dockClosed'),
      depthClosed: el('depthPanel').inert,
    }),
  }
}
