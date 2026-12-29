export interface Dataset {
  dataset_id: string
  variable: string
}
export const playbackRates = [0.25, 0.5, 1, 2, 5] as const
export type Provider = 'copernicus' | 'algorithm' | 'model'
export type Mode = 'source' | 'forecast' | 'combined'
export interface Run {
  provider: Provider
  method: string
  forecast_id: string
}
export interface Forecast extends Run, Dataset {
  times: string[]
  versions: Record<string, string>
}
export interface Meta extends Dataset, Partial<Run> {
  version: string
  times: string[]
  selected_time: string
  depths_m: number[]
  units: string
  width: number
  height: number
  longitude_edges: number[]
  latitude_edges: number[]
  grid_id: string
  block_size: number
  available_factors: number[]
  data_type: 'source' | 'forecast'
  available_at?: string
  layer_available_at?: (string | null)[]
}
export interface Block {
  block_row: number
  block_col: number
  source_row_start: number
  source_col_start: number
  source_width: number
  source_height: number
  width: number
  height: number
  bbox: number[]
  url: string
}
export interface Manifest {
  factor: number
  scale_factor: number
  blocks: Block[]
  aggregation: string
  depth_m: number
}
export interface Tile extends Block {
  factor: number
  values: Float32Array
}
export interface Frame {
  metadata: Meta
  depthIndex: number
  factor: number
  preview: boolean
  tiles: Map<string, Tile>
}
export interface Scene {
  left: Frame
  right?: Frame
  weight: number
}
type Value = number | null
export type Prediction = Run & { values: Value[] }
export interface Scores {
  start: string
  count: number
  units: string | null
  mae: Value
  rmse: Value
}
export interface Series extends Dataset {
  units: string | null
  depth_m: number
  cell: { center: number[]; bbox: number[]; factor: number }
  source_after: { dates: string[]; values: Value[] }
  history: { dates: string[]; values: Value[] }
  baseline: { date: string; value: Value }
  forecast_history: { dates: string[]; series: Prediction[] }
  forecast: { dates: string[]; series: Prediction[] }
  comparison?: Run &
    Dataset &
    Scores & {
      rows: {
        time: string
        version: string
        available_at: string | null
        on_time: boolean
        prediction: Value
        reference: Value
        error: Value
        units: string
      }[]
      daily: Record<string, Scores>
    }
}
