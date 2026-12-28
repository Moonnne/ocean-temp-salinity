import MapView from 'ol/Map'
import View from 'ol/View'
import { inAndOut } from 'ol/easing'
import { defaults } from 'ol/interaction/defaults'
import { geographic, near } from './world'
import { onLand } from './atlas'
import { renderer } from './raster'
import { probe } from './grid'
import { element as el } from '../ui/dom'
import type { Scene } from '../data/types'
import type { Scale } from '../palette'
import type { Preferences } from '../data/preferences'
import type { MapOverlay } from '../ui/workbench'
import { toast } from '../ui/display'

interface MapEvents {
  overlay: MapOverlay
  scene: () => Scene | undefined
  colors: () => { scale: Scale; smooth: boolean; lines: boolean; names: boolean; contours: boolean }
  onMoveStart: () => void
  onMove: () => void
  onResize: () => void
  onPick: () => void
  save: () => void
}

export function createMap(prefs: Preferences, events: MapEvents, signal: AbortSignal) {
  const overlay = events.overlay
  let pinned = prefs.point,
    hover: number[] | undefined
  let hoverLand = false,
    hoverFrame = 0,
    drawId = 0
  document.body.classList.toggle('dockClosed', prefs.dockClosed === true)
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
  const dockHeight = () =>
    document.body.classList.contains('dockClosed') ? 18 : el('stage').clientHeight - el('dock').offsetTop
  const workspace = el('workspace')
  const layerWidth = () => (el('options').hidden ? 0 : el('options').offsetWidth)
  function resizeWorld(reset: boolean) {
    const size = map.getSize()
    if (!size?.every((v) => v > 0)) return
    // EPSG:4326 wraps only horizontally. Keep both poles at the viewport edges.
    globalResolution = 180 / size[1]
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
    if (!signal.aborted && !drawId)
      drawId = requestAnimationFrame(() => {
        drawId = 0
        const scene = events.scene(),
          { scale, smooth, lines, names, contours } = events.colors()
        const drawer = document.querySelector<HTMLElement>('#point:not([hidden]),#management:not([hidden])')
        const right =
          map.getSize()![0] - workspace.offsetLeft - (drawer ? drawer.offsetLeft : workspace.clientWidth) + 12
        paint(
          scene,
          scale,
          {
            smooth,
            scale: Number(getComputedStyle(document.documentElement).getPropertyValue('--scale')) || 1,
            top: el('toolbar').offsetTop + el('toolbar').offsetHeight,
            moving: inMotion || view.getAnimating() || view.getInteracting(),
            lines,
            names,
            contours,
            left: workspace.offsetLeft + layerWidth(),
            sidebarInset: workspace.offsetLeft,
            right,
            bottom: map.getSize()![1] - dockHeight(),
          },
          map.getSize()!,
          extent(),
        )
        overlay.scaleBar(view.getResolution()!, view.getCenter()![1], view.getMinResolution())
        overlay.atWorld.value = world()
        overlay.atLimit.value = view.getResolution()! <= view.getMinResolution() + 1e-9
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
          overlay.hover.value &&
          !hoverLand
        ) {
          const value = probe(scene, hover)?.value
          overlay.updateValue(value, scene.weight)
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
    const pixel = hover && map.getPixelFromCoordinate(hover)
    if (!scene || !hover || Math.abs(hover[1]) > 90 || !pixel) {
      overlay.hover.value = undefined
      return
    }
    const drawer = el('point').hidden ? el('management') : el('point')
    overlay.hover.value = {
      pixel: [pixel[0] - workspace.offsetLeft, pixel[1]],
      coord: geographic(hover),
      land: hoverLand,
      data: probe(scene, hover),
      weight: scene.weight,
      units: scene.left.metadata.units,
      missingLayer: scene.left.depthIndex < 0,
      outside: hover[1] < scene.left.metadata.latitude_edges.at(-1)!,
      right: drawer.hidden ? workspace.clientWidth - 12 : drawer.offsetLeft - 8,
      bottom: map.getSize()![1] - dockHeight(),
    }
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
    overlay.hover.value = undefined
  })
  el('map').addEventListener(
    'wheel',
    () => {
      hover = undefined
    },
    { passive: true, signal },
  )
  map.on('postrender', draw)
  map.on('moveend', () => {
    inMotion = false
    draw()
    events.onMove()
  })
  map.on('change:size', () => {
    const center = view.getCenter()
    resizeWorld(world())
    if (center) view.setCenter(center)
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
  el('map').addEventListener(
    'pointerleave',
    () => {
      hover = undefined
      overlay.hover.value = undefined
    },
    { signal },
  )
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
  function setDockClosed(closed: boolean) {
    document.body.classList.toggle('dockClosed', closed)
    draw()
    events.save()
  }
  function target(box: number[], inspect: boolean) {
    const [w, s, e, n] = box
    const [width, height] = map.getSize()!
    const rect = workspace.getBoundingClientRect()
    const left = rect.left + (!inspect && rect.width >= 1000 ? layerWidth() : 0)
    const right = rect.right - (inspect && rect.width >= 760 ? Math.min(400, rect.width * 0.44) : 0)
    const bottom = height - dockHeight() - (inspect && rect.width < 760 ? height * 0.43 : 0)
    const span = e < w ? e + 360 - w : e - w
    const resolution = view.getConstrainedResolution(
      inspect
        ? Math.min(view.getResolution()!, 0.032)
        : Math.max(span / Math.max(100, right - left - 70), (n - s) / Math.max(100, bottom - 124)),
    )!
    const x = near(w + span / 2, view.getCenter()![0]) + ((width - right - left) * resolution) / 2
    const y = (s + n) / 2 + ((bottom + 70 - height) * resolution) / 2
    const center = view.getConstrainedCenter([near(x, view.getCenter()![0]), y], resolution)!
    const dx = (width * resolution) / 2,
      dy = (height * resolution) / 2
    return { center, resolution, extent: [center[0] - dx, center[1] - dy, center[0] + dx, center[1] + dy] }
  }
  function fly(next: { center: number[]; resolution: number }, signal: AbortSignal): Promise<boolean> {
    if (signal.aborted || view.getAnimating() || view.getInteracting()) return Promise.resolve(false)
    const from = view.getCenter()!
    const center = [near(next.center[0], from[0]), next.center[1]]
    const distance = Math.hypot(center[0] - from[0], center[1] - from[1])
    const scale = Math.max(view.getResolution()!, next.resolution)
    const overview = Math.min(globalResolution, distance / Math.max(1, map.getSize()![0]))
    return new Promise((resolve) => {
      const cancel = () => view.cancelAnimations()
      signal.addEventListener('abort', cancel, { once: true })
      const done = (complete: boolean) => {
        signal.removeEventListener('abort', cancel)
        resolve(complete && !signal.aborted)
      }
      // Pull back on long trips so a close-up never sweeps across an entire ocean.
      const finish = { center, resolution: next.resolution, easing: inAndOut, duration: duration(660) }
      if (overview > scale * 2) {
        view.animate(
          {
            center: [(center[0] + from[0]) / 2, (center[1] + from[1]) / 2],
            resolution: overview,
            duration: duration(440),
            easing: inAndOut,
          },
          { ...finish, duration: duration(440) },
          done,
        )
      } else view.animate(finish, done)
    })
  }
  function place(next: { center: number[]; resolution: number }, pin?: number[]) {
    view.cancelAnimations()
    view.setResolution(next.resolution)
    view.setCenter([near(next.center[0], view.getCenter()![0]), next.center[1]])
    pinned = pin
    hover = undefined
    overlay.hover.value = undefined
    map.renderSync()
    marker()
    draw()
  }
  return {
    draw,
    target,
    fly,
    place,
    isLand: onLand,
    moving: () => view.getAnimating() || view.getInteracting(),
    navigate(step: -1 | 0 | 1) {
      if (!step) returnToWorld()
      else view.animate({ zoom: view.getZoom()! + step, duration: duration(240) })
    },
    dispose() {
      cancelAnimationFrame(drawId)
      cancelAnimationFrame(hoverFrame)
      map.dispose()
    },
    setDockClosed,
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
    }),
  }
}
