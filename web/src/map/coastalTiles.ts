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
    path.moveTo(read() / 1e5, read() / 1e5)
    for (let i = 1; i < count; i++) path.lineTo(read() / 1e5, read() / 1e5)
    path.closePath()
  }
  return path
}
