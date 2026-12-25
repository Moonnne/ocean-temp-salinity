import { button, input, select, element as el } from './dom'
import type { Dataset } from '../data/types'
import { styles } from './format'
import { colorScale } from '../palette'
import type { Preferences } from '../data/preferences'
import { palettePicker } from './workbench'

export function layerControls(prefs: Preferences, changed: () => void) {
  let scale = colorScale('thermal', -2, 35, 256, 0)
  const updatePalette = palettePicker()
  let smooth = prefs.smooth ?? true
  input('contours').checked = prefs.contours ?? true
  input('names').checked = prefs.names ?? true

  function colors() {
    updatePalette()
    button('smooth').ariaPressed = String(smooth)
    button('raw').ariaPressed = String(!smooth)
    const lo = input('low'),
      hi = input('high')
    hi.setCustomValidity('')
    try {
      scale = colorScale(
        select('palette').value,
        lo.valueAsNumber,
        hi.valueAsNumber,
        +select('steps').value,
        100 - Number(input('opacity').value),
      )
    } catch (e) {
      hi.setCustomValidity((e as Error).message)
      hi.reportValidity()
      return
    }
    el('percent').textContent = input('opacity').value + '%'
    el('ramp').style.background = scale.gradient
    el('ticks').replaceChildren(
      ...Array.from({ length: 5 }, (_, i) => {
        const tick = document.createElement('span')
        tick.textContent = (scale.minimum + ((scale.maximum - scale.minimum) * i) / 4).toFixed(2)
        return tick
      }),
    )
    changed()
  }
  function resetColors(ds: Dataset, initial: boolean) {
    const style = styles[ds.variable] ?? { palette: 'gray', range: [0, 1] }
    const keep = initial && (prefs.colorDataset ?? 'global-salinity') === ds.dataset_id
    const valid = keep && Number.isFinite(prefs.minimum) && prefs.maximum! > prefs.minimum!
    select('palette').value =
      keep && Array.from(select('palette').options).some((o) => o.value === prefs.cmoceanPalette)
        ? prefs.cmoceanPalette!
        : style.palette
    input('low').value = String(valid ? prefs.minimum : style.range[0])
    input('high').value = String(valid ? prefs.maximum : style.range[1])
    if (initial) {
      if (['256', '6', '12', '24'].includes(prefs.steps!)) select('steps').value = prefs.steps!
      input('opacity').value = String(100 - Number(prefs.opacity ?? 0))
      input('lines').checked = prefs.lines ?? true
    }
    colors()
  }

  for (const id of ['palette', 'steps', 'opacity', 'low', 'high']) el(id).oninput = colors
  for (const id of ['lines', 'contours', 'names'])
    input(id).onchange = () => {
      changed()
    }
  button('smooth').onclick = () => {
    smooth = true
    colors()
  }
  button('raw').onclick = () => {
    smooth = false
    colors()
  }

  return {
    resetColors,
    current: () => ({ scale, smooth }),
    preferences: () => ({
      cmoceanPalette: select('palette').value,
      smooth,
      names: input('names').checked,
      contours: input('contours').checked,
      minimum: scale.minimum,
      maximum: scale.maximum,
      steps: select('steps').value,
      opacity: String(100 - Number(input('opacity').value)),
      lines: input('lines').checked,
    }),
  }
}
