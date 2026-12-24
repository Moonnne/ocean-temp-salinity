import thermal from './palettes/thermal.txt?url'
import haline from './palettes/haline.txt?url'
import gray from './palettes/gray.txt?url'

import balance from './palettes/balance.txt?url'
import deep from './palettes/deep.txt?url'
import dense from './palettes/dense.txt?url'

export const tables = new Map<string, number[][]>()
export async function loadPalettes() {
  const entries = await Promise.all(
    Object.entries({ thermal, haline, balance, deep, dense, gray }).map(async ([name, url]) => {
      const response = await fetch(url, { signal: AbortSignal.timeout(12000) })
      if (!response.ok) throw Error('读取色表失败 ' + name)
      const source = await response.text()
      const colors = source
        .trim()
        .split(/\s+/)
        .map((hex) => {
          if (!/^[\da-f]{6}$/i.test(hex)) throw Error('无效的色值 ' + name)
          return [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16))
        })
      if (colors.length !== 256) throw Error('无效的色表 ' + name)
      return [name, colors] as const
    }),
  )
  for (const [name, colors] of entries) tables.set(name, colors)
}
export function colorScale(name: string, minimum: number, maximum: number, steps: number, opacity: number) {
  if (!Number.isFinite(minimum) || !Number.isFinite(maximum) || minimum >= maximum)
    throw Error('最大值必须大于最小值')
  const palette = tables.get(name)!
  const colorTable = new Uint8ClampedArray(steps * 4)
  const stops = Array.from({ length: steps }, (_, i) => {
    const color = palette[Math.round((i * 255) / (steps - 1))]
    colorTable.set([...color, Math.round(255 * (1 - opacity / 100))], 4 * i)
    return 'rgb(' + color.join(' ') + ') ' + (i / steps) * 100 + '% ' + ((i + 1) / steps) * 100 + '%'
  })
  return { minimum, maximum, colorTable, gradient: 'linear-gradient(90deg,' + stops.join(',') + ')' }
}
export type Scale = ReturnType<typeof colorScale>
