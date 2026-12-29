export interface Preferences {
  dockClosed?: boolean
  smooth?: boolean
  contours?: boolean
  names?: boolean
  center?: number[]
  zoom?: number
  world?: boolean
  viewMode?: 'globe' | 'flat'
  rotation?: number[]
  spin?: boolean
  velocity?: number
  westward?: boolean
  dataset?: string
  mode?: string
  forecastId?: string
  point?: number[]
  depth?: number
  colorDataset?: string
  cmoceanPalette?: string
  minimum?: number
  maximum?: number
  steps?: string
  lines?: boolean
}
const key = 'ots-map-view'
export function readPrefs(): Preferences {
  try {
    const part = document.cookie.split('; ').find((x) => x.startsWith(key + '='))
    if (!part) return {}
    const prefs: Preferences = JSON.parse(decodeURIComponent(part.slice(key.length + 1)))
    for (const name of ['center', 'point'] as const) {
      const coords = prefs[name]
      if (
        !Array.isArray(coords) ||
        coords.length !== 2 ||
        !coords.every(Number.isFinite) ||
        Math.abs(coords[1]) > 90
      ) {
        delete prefs[name]
      }
    }
    if (!Number.isFinite(prefs.depth) || prefs.depth! < 0) delete prefs.depth
    return prefs
  } catch {
    return {}
  }
}
export function savePrefs(prefs?: Preferences) {
  try {
    document.cookie =
      key +
      '=' +
      (prefs ? encodeURIComponent(JSON.stringify(prefs)) : '') +
      '; Path=/; Max-Age=' +
      (prefs ? 31536000 : 0) +
      '; SameSite=Lax'
  } catch {
    /* Browsers may disable cookies for local files. */
  }
}
