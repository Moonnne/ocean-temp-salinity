export interface Samples {
  xs: Float32Array
  ys: Float32Array
  data: Float32Array
  minimum: number
  maximum: number
  interval: number
}

// Marching squares, with centre-value disambiguation at saddles.
// Never connect across a missing corner or interpolate over land gaps.
export function segments({ xs, ys, data, minimum, maximum, interval }: Samples) {
  const major: number[] = [],
    minor: number[] = [],
    labels: number[] = []
  for (let j = 1; j < ys.length; j++)
    for (let i = 1; i < xs.length; i++) {
      const a = data[(j - 1) * xs.length + i - 1],
        b = data[(j - 1) * xs.length + i],
        c = data[j * xs.length + i],
        d = data[j * xs.length + i - 1]
      if (!Number.isFinite(a + b + c + d)) continue
      const min = Math.max(minimum, Math.min(a, b, c, d)),
        max = Math.min(maximum, Math.max(a, b, c, d))
      const x = xs[i - 1],
        y = ys[j - 1],
        dx = xs[i] - x,
        dy = ys[j] - y
      for (let k = Math.ceil(min / interval); k <= Math.floor(max / interval); k++) {
        const t = k * interval
        const crossings: number[][] = []
        if (a < t !== b < t) crossings.push([x + (dx * (t - a)) / (b - a), y])
        if (b < t !== c < t) crossings.push([x + dx, y + (dy * (t - b)) / (c - b)])
        if (d < t !== c < t) crossings.push([x + (dx * (t - d)) / (c - d), y + dy])
        if (a < t !== d < t) crossings.push([x, y + (dy * (t - a)) / (d - a)])
        if (crossings.length === 4 && a < t !== (a + b + c + d) / 4 < t) crossings.push(crossings.shift()!)
        const path = k % 2 ? minor : major
        for (let n = 1; n < crossings.length; n += 2) {
          const [x1, y1] = crossings[n - 1],
            [x2, y2] = crossings[n]
          path.push(x1, y1, x2, y2)
          const px = (x1 + x2) / 2,
            py = (y1 + y2) / 2
          if (k % 2 || Math.abs(y2 - y1) > Math.abs(x2 - x1) * 0.72 || Math.abs(x2 - x1) < dx * 0.65) continue
          if ((i * 7 + j * 11) % 13 === 0) labels.push(px, py, t)
        }
      }
    }
  return { major: new Float32Array(major), minor: new Float32Array(minor), labels: new Float32Array(labels) }
}
