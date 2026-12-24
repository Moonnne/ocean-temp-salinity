import { segments, type Samples } from './segments'

self.onmessage = ({ data }: MessageEvent<Samples>) => {
  const result = segments(data)
  self.postMessage(result, { transfer: [result.major.buffer, result.minor.buffer, result.labels.buffer] })
}
