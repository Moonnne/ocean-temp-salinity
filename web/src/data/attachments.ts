import * as v from 'valibot'
import type { Place } from '../map/placeNames'
import marine from '../../../server/assistant/regions.json'
import { unitLabel } from '../ui/format'
import { playbackRates } from './types'
import type { ToolStep } from './assistant'

const seas = marine as Place[]
const regions = new Map(seas.map((row) => [row[4], row]))
const names = new Map(seas.filter((row) => row[5]).map((row) => [row[5].toLowerCase(), row[4]]))
const number = v.pipe(v.number(), v.finite())
const coord = v.strictTuple([
  v.pipe(number, v.minValue(-180), v.maxValue(180)),
  v.pipe(number, v.minValue(-90), v.maxValue(90)),
])
const day = v.pipe(
  v.string(),
  v.isoDate(),
  v.check((s) => Number.isFinite(Date.parse(s)) && new Date(s).toISOString().startsWith(s)),
)
const version = v.pipe(v.string(), v.regex(/^[A-Za-z0-9_.-]{1,160}$/))
const run = v.pipe(v.string(), v.regex(/^fc_[0-9a-f]{24}$/))
const dataset = v.picklist(['global-temperature', 'global-salinity'])
const depth = v.pipe(number, v.minValue(0), v.maxValue(12000))
const sample = v.nullable(number)
const dates = (n: number) => v.pipe(v.array(day), v.length(n))
const values = (n: number) => v.pipe(v.array(sample), v.length(n))
const observations = v.strictObject({ dates: dates(7), values: values(7) })
const forecast = (n: number) =>
  v.strictObject({
    dates: dates(n),
    series: v.pipe(
      v.array(
        v.strictObject({
          dataset_id: dataset,
          variable: v.picklist(['so', 'thetao']),
          forecast_id: run,
          provider: v.picklist(['copernicus', 'model', 'algorithm']),
          method: version,
          values: values(n),
        }),
      ),
      v.maxLength(10),
    ),
  })
const base = { version: v.literal(1), id: version, call_id: v.pipe(v.string(), v.regex(/^\d{1,2}$/)) }
const provider = v.picklist(['copernicus', 'algorithm', 'model'])
const schema = v.variant('type', [
  v.strictObject({
    ...base,
    type: v.literal('set_map_view'),
    view: v.optional(v.picklist(['globe', 'flat'])),
    provider: v.optional(provider),
    dataset_id: v.optional(dataset),
    contours: v.optional(v.boolean()),
    names: v.optional(v.boolean()),
    lines: v.optional(v.boolean()),
    playing: v.optional(v.boolean()),
    loop: v.optional(v.boolean()),
    speed: v.optional(v.picklist(playbackRates)),
    longitude: v.optional(v.pipe(number, v.minValue(-180), v.maxValue(180))),
    latitude: v.optional(v.pipe(number, v.minValue(-90), v.maxValue(90))),
  }),
  v.strictObject({ ...base, type: v.literal('focus_region'), region_id: v.picklist([...regions.keys()]) }),
  v.strictObject({
    ...base,
    type: v.literal('inspect_point'),
    dataset_id: dataset,
    center: coord,
    depth_m: depth,
    day,
    forecast_id: v.nullable(run),
    data_version: version,
  }),
  v.strictObject({
    ...base,
    type: v.literal('series_card'),
    presentation: v.picklist(['series', 'statistics']),
    saved_at: v.pipe(v.string(), v.isoTimestamp()),
    start: v.pipe(number, v.integer(), v.minValue(0), v.maxValue(14)),
    span: v.pipe(number, v.integer(), v.minValue(1), v.maxValue(15)),
    versions: v.record(v.union([v.literal('source'), run]), v.record(day, version)),
    series: v.strictObject({
      dataset_id: dataset,
      variable: v.picklist(['so', 'thetao']),
      units: v.string(),
      depth_m: depth,
      cell: v.strictObject({
        center: coord,
        bbox: v.pipe(v.array(number), v.length(4)),
        factor: v.literal(1),
      }),
      history: observations,
      baseline: v.strictObject({ date: day, value: sample }),
      source_after: observations,
      forecast_history: forecast(8),
      forecast: forecast(7),
    }),
  }),
])
export type Attachment = v.InferOutput<typeof schema>
export type ViewAction = Extract<Attachment, { type: 'set_map_view' }>
export type Card = Extract<Attachment, { type: 'series_card' }>
type QueryTarget = Exclude<Attachment, Card | ViewAction>
export type Target = QueryTarget | { type: 'pin_point'; center: [number, number]; region_id?: string }
export type MapContext = {
  version: 1
  request_id: string
  revision: number
  view: 'globe' | 'flat'
  datasets: string[]
  contours: boolean
  names: boolean
  lines: boolean
  playing: boolean
  loop: boolean
  speed: number
  can_play: boolean
  providers: import('./types').Provider[]
  selected_provider?: import('./types').Provider
  dataset_id?: string
  day?: string
  base_date?: string
  depth_m?: number
  forecast_id?: string
  point?: number[]
  bounds?: number[]
}
export function regionBounds(id: string) {
  const [lon, lat, zoom, , , , bounds] = regions.get(id)!
  if (bounds) return bounds
  // Label scale determines the initial view, never the extent of a statistical sample.
  const radius = 45 / 2 ** (zoom / 1.5)
  return [lon - radius, Math.max(-90, lat - radius), lon + radius, Math.min(90, lat + radius)]
}
function validCard({ series: s }: Card) {
  const dates = [...s.history.dates, s.baseline.date, ...s.source_after.dates]
  return (
    unitLabel(s.units) === (s.dataset_id === 'global-temperature' ? '°C' : 'PSU') &&
    s.variable === (s.dataset_id === 'global-temperature' ? 'thetao' : 'so') &&
    dates.every((d, i) => Date.parse(d) === Date.parse(s.baseline.date) + (i - 7) * 86400000) &&
    [s.forecast_history, s.forecast].every(
      (part, i) =>
        part.dates.every((d, j) => d === dates[i * 8 + j]) &&
        part.series.every((row) => row.dataset_id === s.dataset_id && row.variable === s.variable),
    )
  )
}
export function attachments(raw: unknown, steps: ToolStep[]) {
  const result: Attachment[] = []
  if (!Array.isArray(raw) || raw.length > 15) return result
  for (const value of raw) {
    const parsed = v.safeParse(schema, value)
    if (!parsed.success) continue
    const a = parsed.output
    if (a.id !== a.call_id + '-' + a.type || result.some((item) => item.id === a.id)) continue
    const step = steps.find((x) => x.call_id === a.call_id && x.ok === true)
    if (!step?.arguments) continue
    if (a.type === 'set_map_view') {
      const fields = [
        'view',
        'provider',
        'dataset_id',
        'names',
        'lines',
        'playing',
        'loop',
        'speed',
        'contours',
        'longitude',
        'latitude',
      ] as const
      if (
        step.name === a.type &&
        fields.some((k) => a[k] !== undefined) &&
        fields.every((k) => a[k] === step.arguments[k]) &&
        (a.longitude === undefined) === (a.latitude === undefined) &&
        !(a.longitude !== undefined && a.view === 'globe')
      )
        result.push(a)
    } else if (a.type === 'focus_region') {
      if (
        step.name === 'region_info' &&
        typeof step.arguments.region_id === 'string' &&
        (step.arguments.region_id.trim() === a.region_id ||
          names.get(step.arguments.region_id.trim().toLowerCase()) === a.region_id)
      )
        result.push(a)
    } else if (
      step.name === 'point_timeseries' &&
      a.type === 'series_card' &&
      validCard(a) &&
      a.presentation === step.arguments.card &&
      a.start + a.span <= 15 &&
      a.start - 7 === (step.arguments.start_offset ?? -7) &&
      a.start + a.span - 8 === (step.arguments.end_offset ?? 7) &&
      step.arguments.dataset_id === a.series.dataset_id &&
      matchesCell(step.arguments, a.series.cell.center) &&
      (step.arguments.base_date === undefined || step.arguments.base_date === a.series.baseline.date) &&
      (step.arguments.depth_m === undefined || step.arguments.depth_m === a.series.depth_m) &&
      result.filter((i) => i.type === 'series_card').length < 2
    )
      result.push(a)
    else if (a.type === 'inspect_point') {
      const card = result.find((i): i is Card => i.type === 'series_card' && i.call_id === a.call_id)
      // Without a card the live grid version is still verified by resolvePoint before moving.
      if (
        !card &&
        step.name === 'point_timeseries' &&
        (step.arguments.card ?? 'none') === 'none' &&
        step.arguments.show_on_map === true &&
        matchesCell(step.arguments, a.center) &&
        step.arguments.dataset_id === a.dataset_id &&
        (step.arguments.forecast_id ?? null) === a.forecast_id &&
        (step.arguments.base_date === undefined || step.arguments.base_date === a.day) &&
        (step.arguments.depth_m === undefined || step.arguments.depth_m === a.depth_m)
      )
        result.push(a)
      else if (
        card &&
        a.dataset_id === card.series.dataset_id &&
        a.day === card.series.baseline.date &&
        a.depth_m === card.series.depth_m &&
        a.center.every((n, j) => n === card.series.cell.center[j]) &&
        a.forecast_id === (step.arguments.forecast_id ?? null) &&
        (a.forecast_id
          ? card.series.forecast_history.series.some(
              (r) => r.forecast_id === a.forecast_id && r.values[7] !== null,
            )
          : card.series.baseline.value !== null) &&
        card.versions[a.forecast_id ?? 'source']?.[a.day] === a.data_version
      )
        result.push(a)
    }
  }
  return result
}
function matchesCell(args: NonNullable<ToolStep['arguments']>, center: number[]) {
  const tolerance = 1 / 24 + 1e-6
  return (
    typeof args.longitude === 'number' &&
    typeof args.latitude === 'number' &&
    Math.abs(args.latitude - center[1]) <= tolerance &&
    Math.abs(((args.longitude - center[0] + 540) % 360) - 180) <= tolerance
  )
}
export function automatic(items: Attachment[], steps: ToolStep[]) {
  const requests = steps.filter((s) => s.ok === true && s.arguments?.show_on_map === true)
  const targets = items.filter(
    (item): item is QueryTarget =>
      item.type !== 'series_card' &&
      item.type !== 'set_map_view' &&
      requests.some((s) => s.call_id === item.call_id),
  )
  if (targets.length !== 1) return
  const target = targets[0]
  if (requests.length === 1) return target
  if (target.type === 'inspect_point') {
    // Multiple variables or dates can describe the same grid point.
    if (
      requests.every(
        ({ name, arguments: args }) => name === 'point_timeseries' && matchesCell(args, target.center),
      )
    )
      return target
    return
  }
  // A follow-up read of the region's own label position is the same destination.
  const samples = seas.filter((row) => row[4] === target.region_id)
  if (
    requests.every(
      (step) =>
        step.call_id === target.call_id ||
        (step.name === 'point_timeseries' &&
          samples.some(([x, y]) => {
            const { longitude, latitude } = step.arguments
            return (
              typeof longitude === 'number' &&
              typeof latitude === 'number' &&
              Math.abs(x - longitude) <= 1 / 24 &&
              Math.abs(y - latitude) <= 1 / 24
            )
          })),
    )
  )
    return target
}

// Each fragment has already been checked against its successful tool call.
// Apply only the final value of each switch, including explicit false values.
export function mapActions(items: Attachment[], steps: ToolStep[]) {
  let action: ViewAction | undefined
  for (const item of items) {
    if (item.type !== 'set_map_view') continue
    action = Object.assign(action ?? {}, item)
    if (item.view === 'globe') {
      delete action.longitude
      delete action.latitude
    } else if (item.longitude !== undefined) action.view = 'flat'
  }
  const auto = automatic(items, steps)
  const region = items.find((a) => a.type === 'focus_region')
  const point = items.find((a) => a.type === 'inspect_point')
  const pin: Target | undefined =
    action?.longitude !== undefined && action.latitude !== undefined
      ? { type: 'pin_point', center: [action.longitude, action.latitude], region_id: region?.region_id }
      : undefined
  return {
    action,
    target: pin ?? auto ?? region ?? point,
    apply: !!(pin ?? auto) && action?.view !== 'globe',
  }
}
