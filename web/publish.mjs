import { pathToFileURL } from 'node:url'
import { readFileSync, writeFileSync } from 'node:fs'
const licenses = [
  'vue/LICENSE',
  '@internationalized/date/LICENSE',
  'lucide-vue-next/LICENSE',
  'pinia/LICENSE',
  '@vueuse/core/LICENSE',
  'reka-ui/LICENSE',
  'markdown-it/LICENSE',
  'markdown-it-footnote/LICENSE',
  'markdown-it-task-lists/LICENSE',
  'markdown-it-cjk-friendly/LICENSE',
  'get-east-asian-width/license',
  'katex/LICENSE',
  '@mdit/plugin-katex/LICENSE',
  '@mdit/plugin-tex/LICENSE',
  '@mdit/helper/LICENSE',
  'valibot/LICENSE.md',
  'eventsource-parser/LICENSE',
  'idb/LICENSE',
  'ol/LICENSE.md',
  'gl-matrix/LICENSE.md',
  'world-atlas/LICENSE',
  'topojson-client/LICENSE',
  '@fontsource/barlow/LICENSE',
].map((file) => file + '\n' + readFileSync('node_modules/' + file, 'utf8'))
licenses.push('cmocean 4.0.3\n' + readFileSync('src/palettes/LICENSE.txt', 'utf8'))
export function publish(outDir) {
  writeFileSync(
    outDir + '/assets/NOTICE.txt',
    [
      'Natural Earth via world-atlas and naturalearthdata.com',
      'Coastlines © OpenStreetMap contributors (ODbL) via osmdata.openstreetmap.de',
      'https://www.openstreetmap.org/copyright',
      ...licenses,
    ]
      .join('\n')
      .replaceAll('\r\n', '\n'),
  )
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) publish('dist')
