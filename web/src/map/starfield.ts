import { mat3, quat } from 'gl-matrix'
import { rad, basis } from './projection'

// Integrate a fraction of each camera movement. Excess motion is discarded, never queued.
export function skyMotion() {
  const sky = quat.create(),
    previous = quat.create(),
    delta = quat.create(),
    identity = quat.create()
  let last: number | undefined
  let matrix = basis(sky)
  return (rotation: quat, now: number, reduced: boolean) => {
    const dt = last === undefined ? 0 : Math.min(50, Math.max(0, now - last))
    last = now
    if (quat.exactEquals(previous, rotation)) return matrix
    quat.conjugate(delta, previous)
    quat.multiply(delta, delta, rotation)
    quat.copy(previous, rotation)
    if (!dt || reduced) return matrix
    const angle = 2 * Math.atan2(Math.hypot(delta[0], delta[1], delta[2]), Math.abs(delta[3]))
    if (angle < 1e-8) return matrix
    const amount = Math.min(0.05, (1.5 * rad * dt) / 1000 / angle)
    quat.slerp(delta, identity, delta, amount)
    quat.multiply(sky, sky, delta)
    quat.normalize(sky, sky)
    matrix = basis(sky)
    return matrix
  }
}

// A fixed celestial sphere. Project only the visible stars and reuse it for data-only updates.
export function starfield(canvas: HTMLCanvasElement) {
  const ctx = canvas.getContext('2d')!
  const points = new Float32Array(6000 * 4)
  let seed = 117
  const rnd = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296
  for (let i = 0; i < points.length; i += 4) {
    const y = 2 * rnd() - 1,
      a = rnd() * Math.PI * 2,
      r = Math.sqrt(1 - y * y)
    points[i] = r * Math.sin(a)
    points[i + 1] = y
    points[i + 2] = r * Math.cos(a)
    points[i + 3] = rnd() ** 5
  }
  const move = skyMotion()
  let last: mat3 | undefined
  return (rotation: quat, w: number, h: number, reduced: boolean) => {
    const m = move(rotation, performance.now(), reduced)
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w
      canvas.height = h
    } else if (last && mat3.exactEquals(last, m)) return
    last = m
    ctx.clearRect(0, 0, w, h)
    ctx.fillStyle = '#d6efff'
    const scale = Math.max(w, h) * 0.78
    for (let i = 0; i < points.length; i += 4) {
      const a = points[i],
        b = points[i + 1],
        c = points[i + 2]
      const z = m[6] * a + m[7] * b + m[8] * c
      if (z < 0) continue
      const k = scale / (1 + z)
      const x = w / 2 + k * (m[0] * a + m[1] * b + m[2] * c)
      const y = h / 2 - k * (m[3] * a + m[4] * b + m[5] * c)
      if (x < -3 || x > w + 3 || y < -3 || y > h + 3) continue
      const light = points[i + 3],
        radius = 0.52 + 0.51 * light
      ctx.globalAlpha = 0.26 + 0.72 * light
      ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2)
      if (light > 0.94) {
        ctx.globalAlpha = 0.15
        ctx.fillRect(x - 3, y - 0.5, 6, 1)
        ctx.fillRect(x - 0.5, y - 3, 1, 6)
      }
    }
  }
}
