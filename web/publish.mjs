import {readFileSync, writeFileSync, readdirSync} from 'node:fs'
if (readdirSync('dist').join() !== 'index.html') throw Error('Expected single HTML output')
const html = readFileSync('dist/index.html','utf8')
const licenses = ['ol/LICENSE.md','world-atlas/LICENSE','topojson-client/LICENSE','@fontsource/barlow/LICENSE']
  .map(file => file+'\n'+readFileSync('node_modules/'+file,'utf8'))
licenses.push('cmocean 4.0.3\n'+readFileSync('src/palettes/LICENSE.txt','utf8'))
const notices = '<!--\nNatural Earth land (1:50m) via world-atlas\n'+licenses.join('\n').replaceAll('--','- -')+'\n-->'
writeFileSync('field-map.html',(html+'\n'+notices+'\n').replaceAll('\r\n','\n'))
