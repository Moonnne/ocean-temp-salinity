import { textureGrid } from './grid'
import type { mat3 } from 'gl-matrix'
import shader from './globe.frag?raw'
import { landLayer } from './atlas'
import { sampleGrid } from './contours'
import type { segments } from './segments'
import type { Frame, Scene } from '../data/types'
import type { Scale } from '../palette'
import { rad } from './projection'

export type SurfaceStyle = {
  scale: Scale
  smooth: boolean
  lines: boolean
  contours: boolean
  names: boolean
}
const extent = { west: -180, north: 90, w: 1440, h: 720, r: 0.25 }

export function globeRenderer(canvas: HTMLCanvasElement, refresh: () => void) {
  const context = canvas.getContext('webgl2', {
    alpha: true,
    premultipliedAlpha: true,
    antialias: false,
    depth: false,
  })
  if (!context) throw Error('WebGL2 unavailable')
  const gl = context
  const program = gl.createProgram()!
  for (const [type, src] of [
    [
      gl.VERTEX_SHADER,
      `#version 300 es
 void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2); gl_Position=vec4(p*2.-1.,0.,1.);}`,
    ],
    [gl.FRAGMENT_SHADER, shader],
  ] as const) {
    const stage = gl.createShader(type)!
    gl.shaderSource(stage, src)
    gl.compileShader(stage)
    if (!gl.getShaderParameter(stage, gl.COMPILE_STATUS)) {
      const log = gl.getShaderInfoLog(stage)
      gl.deleteShader(stage)
      gl.deleteProgram(program)
      throw Error(log ?? 'compile')
    }
    gl.attachShader(program, stage)
    gl.deleteShader(stage)
  }
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    const log = gl.getProgramInfoLog(program)
    gl.deleteProgram(program)
    throw Error(log ?? 'link')
  }
  gl.useProgram(program)
  const loc = (name: string) => gl.getUniformLocation(program, name)
  const u = Object.fromEntries(
    [
      'canvasSize',
      'center',
      'angles',
      'camera',
      'radius',
      'flatten',
      'resolution',
      'weight',
      'limits',
      'smoothField',
      'lines',
      'hasField',
      'curves',
      'grid',
    ].map((n) => [n, loc(n)]),
  )
  const textures: WebGLTexture[] = []
  function texture(name: string, filter = gl.NEAREST as number) {
    const id = textures.length,
      t = gl.createTexture()!
    textures.push(t)
    const bind = () => {
      gl.activeTexture(gl.TEXTURE0 + id)
      gl.bindTexture(gl.TEXTURE_2D, t)
    }
    bind()
    gl.uniform1i(loc(name), id)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, filter === gl.LINEAR ? gl.REPEAT : gl.CLAMP_TO_EDGE)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, null)
    return bind
  }
  const land = texture('coast', gl.LINEAR),
    lines = texture('isolines', gl.LINEAR),
    ramp = texture('ramp')
  const fields = [texture('firstField'), texture('secondField')]
  const frames: (Frame | undefined)[] = []
  const scratch = document.createElement('canvas'),
    ctx = scratch.getContext('2d')!
  function upload(bind: () => void) {
    bind()
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, scratch)
  }
  function field(i: number, f: Frame) {
    if (frames[i] === f) return
    const m = f.metadata,
      k = f.factor
    fields[i]()
    gl.texImage2D(
      gl.TEXTURE_2D,
      0,
      gl.R32F,
      Math.ceil(m.width / k),
      Math.ceil(m.height / k),
      0,
      gl.RED,
      gl.FLOAT,
      null,
    )
    for (const tile of f.tiles.values()) {
      gl.texSubImage2D(
        gl.TEXTURE_2D,
        0,
        tile.source_col_start / k,
        tile.source_row_start / k,
        tile.width,
        tile.height,
        gl.RED,
        gl.FLOAT,
        tile.values,
      )
    }
    frames[i] = f
  }
  let theme = '',
    palette: Scale | undefined,
    worker: Worker | undefined,
    processing = false,
    desired = '',
    cached = '',
    failed = false
  function contours(scene: Scene | undefined, style: SurfaceStyle) {
    const f = scene?.left,
      m = f?.metadata
    desired =
      f && m && style.contours && f.depthIndex >= 0
        ? [
            m.dataset_id,
            m.forecast_id,
            m.version,
            m.selected_time,
            f.depthIndex,
            f.factor,
            scene?.right?.metadata.version,
            Math.round(scene!.weight * 10),
            style.scale.minimum,
            style.scale.maximum,
            style.smooth,
          ].join('/')
        : ''
    if (!desired || processing || failed || desired === cached) return
    const key = desired
    const samples = sampleGrid(extent, f!, style.scale, scene?.right, scene!.weight)
    samples.smooth = style.smooth
    try {
      worker ??= new Worker(new URL('./contours.worker.ts', import.meta.url), { type: 'module' })
    } catch {
      failed = true
      return
    }
    processing = true
    worker.onerror = () => {
      failed = true
      processing = false
      worker?.terminate()
    }
    worker.onmessage = ({ data }: MessageEvent<ReturnType<typeof segments>>) => {
      processing = false
      if (key === desired) {
        scratch.width = 1440
        scratch.height = 720
        for (const [coords, width] of [
          [data.minor, 0.84],
          [data.major, 1.35],
        ] as const) {
          ctx.beginPath()
          for (let j = 0; j < coords.length; j += 4) {
            ctx.moveTo(coords[j], coords[j + 1])
            ctx.lineTo(coords[j + 2], coords[j + 3])
          }
          ctx.lineWidth = width
          ctx.strokeStyle = 'rgba(4,21,41,.52)'
          ctx.stroke()
        }
        upload(lines)
        cached = key
      }
      refresh()
    }
    worker.postMessage(samples, [samples.data.buffer, samples.xs.buffer, samples.ys.buffer])
  }
  function update(scene: Scene | undefined, style: SurfaceStyle) {
    const css = getComputedStyle(document.documentElement)
    const key = ['--land-inner', '--land-fill', '--coast-stroke']
      .map((k) => css.getPropertyValue(k))
      .join('/')
    if (!theme || key !== theme) {
      scratch.width = 2048
      scratch.height = 1024
      landLayer(ctx, -180, 90, 360 / 2048, true)
      upload(land)
      theme = key
    }
    const { scale } = style
    if (palette !== scale) {
      ramp()
      gl.texImage2D(
        gl.TEXTURE_2D,
        0,
        gl.RGBA,
        scale.colorTable.length / 4,
        1,
        0,
        gl.RGBA,
        gl.UNSIGNED_BYTE,
        scale.colorTable,
      )
      gl.uniform2f(u.limits, scale.minimum, scale.maximum)
      palette = scale
    }
    const f = scene?.left
    gl.uniform1i(u.hasField, f && f.depthIndex >= 0 ? 1 : 0)
    gl.uniform1i(u.smoothField, +style.smooth)
    gl.uniform1i(u.lines, +style.lines)
    if (f && f.depthIndex >= 0) {
      const m = f.metadata,
        k = f.factor
      field(0, f)
      if (scene?.right) field(1, scene.right)
      gl.uniform1f(u.weight, scene?.right ? scene.weight : 0)
      gl.uniform4f(u.grid, ...textureGrid(m, k))
    }
    contours(scene, style)
  }
  return {
    update,
    draw(x: number, y: number, r: number, camera: mat3, angle: number[], flat: number, resolution: number) {
      gl.viewport(0, 0, canvas.width, canvas.height)
      gl.uniform1i(u.curves, +(!!desired && cached === desired))
      gl.uniform2f(u.canvasSize, canvas.width, canvas.height)
      gl.uniform2f(u.center, x, y)
      gl.uniformMatrix3fv(u.camera, false, camera as Float32Array)
      gl.uniform2f(u.angles, angle[0] * rad, angle[1] * rad)
      gl.uniform1f(u.radius, r)
      gl.uniform1f(u.flatten, flat)
      gl.uniform1f(u.resolution, resolution)
      gl.drawArrays(gl.TRIANGLES, 0, 3)
    },
    dispose() {
      worker?.terminate()
      for (const t of textures) gl.deleteTexture(t)
      gl.useProgram(null)
      gl.deleteProgram(program)
      canvas.width = canvas.height = 1
    },
  }
}
