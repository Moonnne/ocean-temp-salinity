import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

export function hasTiles(dir) {
  try {
    const keys = JSON.parse(readFileSync(join(dir, 'index.json'), 'utf8'))
    const files = new Set(
      readdirSync(dir, { withFileTypes: true })
        .filter((entry) => entry.isFile())
        .map((entry) => entry.name),
    )
    return Array.isArray(keys) && keys.length > 0 && keys.every((key) => files.has(key + '.bin.gz'))
  } catch {
    return false
  }
}

export function prepareMaps(dir, mode, run = spawnSync, bundled = 'dist/osm') {
  if (hasTiles(dir)) return 'cached'
  // A portable dashboard may already include the entire atlas. Vite preserves dist.
  if (hasTiles(bundled) && !existsSync(join(dir, 'index.json'))) return 'bundled'
  if (mode === 'local') return 'fallback'
  console.log(
    'Preparing OSM coastlines. First build may download ~900 MiB. Set OTS_OSM=local for offline builds.',
  )
  const result = run(
    'uv',
    [
      'run',
      '--no-project',
      '--python',
      '3.12',
      '--with',
      'shapely>=2,<3',
      '--with',
      'numpy',
      '--with',
      'orjson',
      'python',
      '-B',
      'tools/build_atlas.py',
      '--osm-only',
    ],
    { stdio: 'inherit', windowsHide: true },
  )
  if (result.error) console.warn(result.error.message)
  return result.status === 0 && hasTiles(dir) ? 'built' : 'fallback'
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const result = prepareMaps('maps/osm', process.env.OTS_OSM)
  console.log(result === 'fallback' ? 'Using Natural Earth coastlines.' : 'OSM coastlines: ' + result)
}
