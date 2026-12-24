// OL uses continuous longitude. Only data access and displayed coordinates wrap.
export const longitude = (x: number) => x - 360 * Math.floor((x + 180) / 360)
export const geographic = ([x, y]: number[]) => [longitude(x), y]
export const near = (x: number, center: number) => x + 360 * Math.round((center - x) / 360)
export function bounds([west, south, east, north]: number[]) {
  const all = east - west >= 360 - 1e-9
  return [
    all ? -180 : longitude(west),
    Math.max(-90, south),
    all ? 180 : longitude(east),
    Math.min(90, north),
  ]
}

// Bound the extra CSS pixels independently of the backing store DPR cap.
export function mapBuffer([width, height]: number[], [west, south, east, north]: number[]) {
  const r = (east - west) / width
  const budget = r <= 0.08 ? Math.min(1, Math.sqrt(3200000 / (width * height))) : 0
  const x = Math.floor(Math.min(320, width * 0.23) * budget)
  const y = Math.floor(Math.min(180, height * 0.16) * budget)
  return {
    width,
    height,
    r,
    x,
    y,
    w: width + 2 * x,
    h: height + 2 * y,
    extent: [west - x * r, south - y * r, east + x * r, north + y * r],
  }
}

// Use the nearest copy when panning through the international date line.
export function panTransform(
  buffer: ReturnType<typeof mapBuffer>,
  [width, height]: number[],
  [west, , east, north]: number[],
) {
  if (width !== buffer.width || height !== buffer.height) return
  const r = (east - west) / width
  const k = buffer.r / r
  if (k < 0.8 || k > 1.5) return
  const x = (near(buffer.extent[0], west) - west) / r
  const y = (north - buffer.extent[3]) / r
  if (x > 1e-6 || y > 1e-6 || x + buffer.w * k < width - 1e-6 || y + buffer.h * k < height - 1e-6) return
  return { x, y, k }
}
