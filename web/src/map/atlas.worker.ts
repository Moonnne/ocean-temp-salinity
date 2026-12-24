import { unpackGeometry } from './geometry'

self.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
  const result = unpackGeometry(JSON.parse(new TextDecoder().decode(data)))
  self.postMessage(result, { transfer: [result.shape.buffer, result.borders.buffer] })
}
