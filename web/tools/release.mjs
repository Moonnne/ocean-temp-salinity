import { mkdtempSync, mkdirSync, readFileSync, existsSync, cpSync } from 'node:fs'
import { join } from 'node:path'
import { build } from 'vite'
import { hasTiles, prepareMaps } from './prepare-maps.mjs'
import { publish } from '../publish.mjs'

// Every release gets an isolated folder. Never remove files from a running dashboard.
const atlas = prepareMaps('maps/osm', process.env.OTS_OSM)
mkdirSync('.tmp', { recursive: true })
const outDir = mkdtempSync('.tmp/dashboard-')
await build({ build: { outDir, emptyOutDir: false, manifest: true } })
if (atlas === 'bundled') cpSync('dist/osm', join(outDir, 'osm'), { recursive: true })
publish(outDir)
const manifest = JSON.parse(readFileSync(join(outDir, '.vite/manifest.json'), 'utf8'))
const entry = manifest['index.html']
const html = readFileSync(join(outDir, 'index.html'), 'utf8')
if (!entry || !html.includes('/dashboard/' + entry.file)) throw Error('Dashboard entry mismatch')
for (const item of Object.values(manifest)) {
  for (const file of [item.file, ...(item.assets ?? []), ...(item.css ?? [])]) {
    if (!existsSync(join(outDir, file))) throw Error('Missing dashboard asset: ' + file)
  }
  for (const dependency of [...(item.imports ?? []), ...(item.dynamicImports ?? [])]) {
    if (!manifest[dependency]) throw Error('Missing dashboard chunk: ' + dependency)
  }
}
if (!existsSync(join(outDir, 'countries-10m.json.gz'))) throw Error('Natural Earth atlas missing')
if (atlas !== 'fallback' && !hasTiles(join(outDir, 'osm'))) throw Error('Incomplete OSM atlas')
console.log('Verified dashboard (' + atlas + '): ' + outDir)
