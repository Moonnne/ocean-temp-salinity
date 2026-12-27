import { element as el } from './dom'

export function scaleBar(res: number, lat: number, minRes: number) {
  const km = res * 111.195 * Math.max(0.01, Math.cos((lat * Math.PI) / 180))
  // At the zoom limit aim for 10 km, using shorter distances near the poles.
  const target = Math.min(144 * km, 10 * (res / minRes))
  const mag = 10 ** Math.floor(Math.log10(target)),
    length = mag * ([5, 2, 1].find((n) => mag * n <= target) ?? 1)
  const bar = el('scaleBar')
  const width = Math.round(length / km) + 'px'
  const text = +length.toPrecision(4) + ' km'
  if (bar.style.width !== width) bar.style.width = width
  if (bar.textContent !== text) bar.textContent = text
}
