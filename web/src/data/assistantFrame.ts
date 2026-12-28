import type { Target } from './attachments'
import type { Forecast, Meta } from './types'
import type { Directory } from './catalog'
import { metadata } from './api'
import { dailyTime } from './timeline'

// Resolve the actual timestamp and validate the snapshot before moving the camera.
export async function resolvePoint(
  target: Extract<Target, { type: 'inspect_point' }>,
  directory: Directory,
  current: Meta | undefined,
  preferred: Forecast | undefined,
  signal: AbortSignal,
) {
  const id = target.dataset_id
  const dataset = directory.entries.find((item) => item.dataset_id === id)
  if (!dataset) throw Error('数据集不可用')
  const forecasts = directory.forecasts.filter((f) => f.dataset_id === id)
  const selected = target.forecast_id
    ? forecasts.find((f) => f.forecast_id === target.forecast_id)
    : (forecasts.find((f) => f.provider === preferred?.provider) ?? forecasts[0])
  const hasSource = directory.sources.some((d) => d.dataset_id === id)
  if (target.forecast_id ? !selected : !hasSource) throw Error('所选数据已失效')
  const reuse = current?.dataset_id === id
  const source = !hasSource ? undefined : reuse ? current : await metadata(id, undefined, signal)
  const dates = target.forecast_id ? selected?.times : source?.times
  const time = dailyTime(dates ?? [], target.day)
  if (!time) throw Error('所选日期的数据已变化，请刷新目录')
  const params = new URLSearchParams({ time })
  if (target.forecast_id) params.set('forecast_id', target.forecast_id)
  const meta =
    !reuse && !target.forecast_id && source?.selected_time === time
      ? source
      : await metadata(id, params, signal)
  if (
    meta.version !== target.data_version ||
    meta.selected_time !== time ||
    (meta.forecast_id ?? null) !== target.forecast_id ||
    !meta.depths_m.includes(target.depth_m)
  )
    throw Error('数据已更新，请重新查询')
  if (target.forecast_id && selected?.versions[time] !== meta.version) throw Error('预报已更新，请刷新目录')
  return { dataset, source, selected, meta, depth: target.depth_m }
}
