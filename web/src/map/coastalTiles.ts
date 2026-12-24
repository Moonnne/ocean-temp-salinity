// Tiles are indexed in the canonical world even when OL displays multiple copies.
export function tileKeys([west, south, east, north]: number[]) {
  const keys = new Set<string>()
  for (let x = Math.floor(west / 5); x < Math.ceil(east / 5); x++)
    for (let y = Math.max(-18, Math.floor(south / 5)); y < Math.min(18, Math.ceil(north / 5)); y++)
      keys.add(x - 72 * Math.floor((x + 36) / 72) + '_' + y)
  return keys
}

export function decodeCoast(buffer: ArrayBuffer) {
  const data = new DataView(buffer),
    path = new Path2D()
  let cursor = 0
  function read() {
    const value = data.getInt32(cursor, true)
    cursor += 4
    return value
  }
  while (cursor < buffer.byteLength) {
    const count = read()
    if (count < 3 || count * 8 > buffer.byteLength - cursor) throw Error('海岸线数据不完整')
    const firstX = read() / 1e5,
      firstY = read() / 1e5
    path.moveTo(firstX, firstY)
    for (let i = 1; i < count; i++) path.lineTo(read() / 1e5, read() / 1e5)
    path.lineTo(firstX, firstY)
  }
  return path
}

// Index only the edges that can cross a horizontal ray at a given latitude.
// Even-odd parity handles holes and islands exactly as the Canvas mask does.
export class CoastIndex {
  private bands: number[][] = Array.from({ length: 720 }, () => [])
  edge(x: number, y: number, u: number, v: number) {
    if (y === v) return
    const first = Math.max(0, Math.floor((Math.min(y, v) + 90) * 4))
    const end = Math.min(this.bands.length, Math.ceil((Math.max(y, v) + 90) * 4))
    for (let i = first; i < end; i++) this.bands[i].push(x, y, u, v)
  }
  contains(x: number, y: number) {
    const edges = this.bands[Math.floor((y + 90) * 4)]
    if (!edges) return false
    let inside = false
    for (let i = 0; i < edges.length; i += 4) {
      const a = edges[i + 1],
        b = edges[i + 3]
      if (a > y !== b > y && x < edges[i] + ((y - a) * (edges[i + 2] - edges[i])) / (b - a)) inside = !inside
    }
    return inside
  }
}
