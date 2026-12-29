import { mat3, quat, vec3 } from 'gl-matrix'
import { longitude } from './world'
export const globeView = { center: [0, 0], extent: [-180, -90, 180, 90], resolution: 0.25 }
export const origin = [120, 20]
export const rad = Math.PI / 180
export function startOnGlobe(prefs: import('../data/preferences').Preferences) {
  return prefs.viewMode === 'globe' || !prefs.center || !Number.isFinite(prefs.zoom)
}
// Camera-to-world rotation. The columns are screen right, screen up and the visible pole.
export function orientation(lon: number, lat: number) {
  const q = quat.create()
  quat.rotateY(q, q, lon * rad)
  return quat.rotateX(q, q, -lat * rad)
}
export function restoreRotation(values?: number[]) {
  if (
    !Array.isArray(values) ||
    values.length !== 4 ||
    !values.every(Number.isFinite) ||
    Math.abs(Math.hypot(...values) - 1) > 0.001
  )
    return orientation(origin[0], origin[1])
  return quat.normalize(quat.create(), values as [number, number, number, number])
}
export function basis(q: quat) {
  return mat3.fromQuat(mat3.create(), q)
}
export function project(m: mat3, lon: number, lat: number) {
  const c = Math.cos(lat * rad),
    x = c * Math.sin(lon * rad),
    y = Math.sin(lat * rad),
    z = c * Math.cos(lon * rad)
  return [m[0] * x + m[1] * y + m[2] * z, m[3] * x + m[4] * y + m[5] * z, m[6] * x + m[7] * y + m[8] * z]
}
export function unproject(m: mat3, x: number, y: number) {
  if (x * x + y * y > 1) x = y = 0
  const [a, b, c] = vec3.transformMat3(vec3.create(), [x, y, Math.sqrt(Math.max(0, 1 - x * x - y * y))], m)
  return [longitude(Math.atan2(a, c) / rad), Math.atan2(b, Math.hypot(a, c)) / rad]
}

// Extend the trackball onto a hyperbola so crossing the rim never locks the pointer.
function trackball(x: number, y: number) {
  const d = x * x + y * y
  return vec3.normalize(vec3.create(), [x, y, d <= 0.5 ? Math.sqrt(1 - d) : 0.5 / Math.sqrt(d)])
}
export class GlobeMotion {
  private previous = 0
  private velocity = vec3.create()
  coasting = false
  constructor(public rotation: quat) {}
  start(now: number) {
    this.coasting = false
    this.previous = now
    vec3.zero(this.velocity)
  }
  drag(x: number, y: number, nextX: number, nextY: number, now: number) {
    const a = trackball(x, y),
      b = trackball(nextX, nextY)
    const axis = vec3.cross(vec3.create(), b, a)
    const delta = quat.fromValues(axis[0], axis[1], axis[2], 1 + vec3.dot(a, b))
    quat.normalize(delta, delta)
    quat.multiply(this.rotation, this.rotation, delta)
    quat.normalize(this.rotation, this.rotation)
    const interval = Math.max(6, now - this.previous)
    const speed = Math.min(4, (2 * Math.atan2(vec3.length(axis), 1 + vec3.dot(a, b)) * 1000) / interval)
    vec3.normalize(axis, axis)
    vec3.scale(axis, axis, speed)
    vec3.lerp(this.velocity, this.velocity, axis, 1 - Math.exp(-interval / 28))
    this.previous = now
  }
  release(now: number) {
    this.coasting = now - this.previous < 100 && vec3.length(this.velocity) > 0.04
    this.previous = now
  }
  advance(now: number) {
    if (!this.coasting || now <= this.previous) return
    const speed = vec3.length(this.velocity)
    const decay = Math.exp(-(now - this.previous) / 310)
    const axis = vec3.scale(vec3.create(), this.velocity, 1 / speed)
    const step = quat.setAxisAngle(quat.create(), axis, speed * 0.31 * (1 - decay))
    quat.multiply(this.rotation, this.rotation, step)
    quat.normalize(this.rotation, this.rotation)
    vec3.scale(this.velocity, this.velocity, decay)
    this.coasting = speed * decay > 0.01
    this.previous = now
  }
  spin(degrees: number) {
    const step = quat.rotateY(quat.create(), quat.create(), degrees * rad)
    quat.multiply(this.rotation, step, this.rotation)
    quat.normalize(this.rotation, this.rotation)
  }
}
