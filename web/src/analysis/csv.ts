import type { Series } from '../data/types'
import type { Profile } from './profileData'
import { alignSeries } from './series'
type Row = (string | number | null)[]
export function downloadSeries(data: Series) {
  const { dates, predictions, observations } = alignSeries(data)
  const rows: Row[] = [
    [
      'date_utc',
      'longitude',
      'latitude',
      'depth_m',
      'units',
      'source',
      ...predictions.map((s) => [s.provider, s.method, s.forecast_id].join('/')),
    ],
  ]
  dates.forEach((date, i) => {
    rows.push([
      date,
      ...data.cell.center,
      data.depth_m,
      data.units,
      observations[i],
      ...predictions.map((s) => s.values[i]),
    ])
  })
  download(data.variable + '-' + data.baseline.date + '-series', rows)
}
export function downloadProfile({ meta: m, center, values }: Profile) {
  download(m.variable + '-' + m.selected_time.slice(0, 10) + '-profile', [
    ['time_utc', 'longitude', 'latitude', 'depth_m', 'units', 'forecast_id', m.variable],
    ...values.map((v, i) => [m.selected_time, ...center, m.depths_m[i], m.units, m.forecast_id ?? '', v]),
  ])
}
function download(name: string, rows: Row[]) {
  function quote(v: Row[number]) {
    if (v === null) return ''
    const s = typeof v === 'string' && /^[=+@\-\t\r]/.test(v) ? "'" + v : String(v)
    return '"' + s.replaceAll('"', '""') + '"'
  }
  const csv = '\uFEFF' + rows.map((row) => row.map(quote).join(',')).join('\r\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  a.download = name + '.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
