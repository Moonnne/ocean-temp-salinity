import type { Prediction, Series, Meta } from '../data/types'

// Join by UTC valid date and series identity. Never synthesize a baseline prediction.
export function alignSeries(data: Series) {
  const { history, baseline, forecast, forecast_history, source_after } = data
  const dates = [...history.dates, baseline.date, ...forecast.dates]
  const after = new Map(source_after.dates.map((date, i) => [date, source_after.values[i]]))
  const observations = [
    ...history.values,
    baseline.value,
    ...forecast.dates.map((date) => after.get(date) ?? null),
  ]
  const indices = new Map(dates.map((date, i) => [date, i]))
  const lines = new Map<string, Prediction>()
  for (const window of [forecast, forecast_history]) {
    if (!window) continue
    for (const run of window.series) {
      const line = lines.get(run.forecast_id) ?? { ...run, values: dates.map(() => null) }
      window.dates.forEach((date, j) => {
        const i = indices.get(date)
        if (i !== undefined) line.values[i] = run.values[j] ?? null
      })
      lines.set(run.forecast_id, line)
    }
  }
  return { dates, observations, predictions: Array.from(lines.values()) }
}

type Stamp = Pick<Meta, 'selected_time' | 'forecast_id'>

// Use each frame's own source, especially when playback crosses into the forecast.
export function frameSample(series: ReturnType<typeof alignSeries>, left: Stamp, right?: Stamp, weight = 0) {
  const index = (frame: Stamp) => series.dates.indexOf(frame.selected_time.slice(0, 10))
  function read(frame: Stamp, i: number) {
    const values = frame.forecast_id
      ? series.predictions.find((p) => p.forecast_id === frame.forecast_id)?.values
      : series.observations
    return values?.[i] ?? null
  }
  const i = index(left),
    a = read(left, i)
  if (!weight || !right) return { position: i, time: left.selected_time, value: a }
  const j = index(right),
    b = read(right, j)
  const t = Date.parse(left.selected_time),
    end = Date.parse(right.selected_time)
  const time = new Date(t + (end - t) * weight).toISOString()
  const value = a !== null && b !== null && j === i + 1 && end - t <= 86400000 ? a + (b - a) * weight : null
  return { position: i + (j - i) * weight, time, value }
}

// Compute only from the visible dates of one source. Never interpolate or pool forecasts.
export function sampleStatistics(samples: (number | null)[]) {
  const values = samples.filter((n): n is number => n !== null && Number.isFinite(n))
  if (!values.length) return
  return {
    count: values.length,
    min: Math.min(...values),
    mean: values.reduce((a, b) => a + b, 0) / values.length,
    max: Math.max(...values),
  }
}
