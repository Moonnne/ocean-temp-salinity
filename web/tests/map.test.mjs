import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import { createPinia } from 'pinia'
import { createServer } from 'vite'
import { checkAtlas, checkLabels } from '../tools/check-atlas.mjs'
import { prepareMaps } from '../tools/prepare-maps.mjs'

const vite = await createServer({
  configFile: false,
  optimizeDeps: { noDiscovery: true },
  cacheDir: 'node_modules/.vite-tests',
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
  appType: 'custom',
})
after(() => vite.close())
const { Timeline, sequence, playbackWindow } = await vite.ssrLoadModule('/src/data/timeline.ts')
const { bounds, near, mapBuffer, panTransform } = await vite.ssrLoadModule('/src/map/world.ts')
const { probe } = await vite.ssrLoadModule('/src/map/grid.ts')
const { binary } = await vite.ssrLoadModule('/src/data/api.ts')
const { discover, forecastsChanged } = await vite.ssrLoadModule('/src/data/catalog.ts')
const { alignSeries, frameSample } = await vite.ssrLoadModule('/src/analysis/series.ts')
const { tileKeys, CoastIndex, decodeCoast } = await vite.ssrLoadModule('/src/map/coastalTiles.ts')
const { covers, sampleGrid } = await vite.ssrLoadModule('/src/map/contours.ts')
const { segments } = await vite.ssrLoadModule('/src/map/segments.ts')
const { interpolationIssue } = await vite.ssrLoadModule('/src/data/timeline.ts')
const { geography } = await vite.ssrLoadModule('/src/map/cartography.ts')

const times = [1, 2, 3].map((n) => '2026-12-0' + n + 'T00:00:00Z')
const source = {
  times,
  dataset_id: 'temperature',
  variable: 'thetao',
  version: '1',
  selected_time: times[0],
  longitude_edges: [-180, 0, 180],
  latitude_edges: [90, -90],
  depths_m: [0.5, 186],
  block_size: 1,
  grid_id: 'g',
}

test('overlapping days prefer the source without hiding forecast-only days', () => {
  const forecast = { times: times.slice(1) }
  const seq = sequence({ ...source, times: times.slice(0, 2) }, forecast, 'combined')
  assert.deepEqual(seq.times, times)
  assert.equal(seq.split, 2)
  assert.deepEqual(sequence(undefined, forecast, 'forecast').times, forecast.times)
})
test('world bounds and probes wrap across the date line', () => {
  assert.deepEqual(bounds([890, -120, 910, 120]), [170, -90, -170, 90])
  assert.equal(near(-179, 181), 181)
  const tile = { factor: 1, values: [31], width: 1, source_col_start: 0, source_row_start: 0 }
  const left = { metadata: source, tiles: new Map([['1/0/0', tile]]), factor: 1 }
  assert.equal(probe({ left }, [181, 0]).value, 31)
  assert.equal(probe({ left }, [181, 95]), null)
})
test('missing native blocks never silently sample cached averages', () => {
  const left = {
    metadata: source,
    factor: 1,
    tiles: new Map([
      ['3/0/0', { factor: 3, width: 1, values: [30], source_col_start: 0, source_row_start: 0 }],
    ]),
  }
  assert.equal(probe({ left }, [1, 0]), null)
})
test('pan after seek requests only new blocks and isolates days and levels', async (t) => {
  const downloads = []
  let cols = [0],
    extent = [-90, 0, -80, 1],
    done,
    fail
  globalThis.cancelAnimationFrame = () => {}
  t.after(() => {
    delete globalThis.cancelAnimationFrame
  })
  t.mock.method(globalThis, 'fetch', async (url) => {
    const u = new URL(url, 'http://local')
    if (u.pathname.endsWith('/metadata'))
      return Response.json({ code: 0, data: { ...source, selected_time: u.searchParams.get('time') } })
    if (u.pathname.endsWith('/field'))
      return Response.json({
        code: 0,
        data: {
          scale_factor: 1,
          factor: 1,
          blocks: cols.map((col) => ({
            width: 1,
            height: 1,
            block_row: 0,
            block_col: col,
            bbox: extent,
            url: '/api/v1/field/block?col=' + col,
          })),
        },
      })
    downloads.push(u.searchParams.get('col'))
    return new Response(new Float32Array([21]), { headers: { 'content-type': 'application/octet-stream' } })
  })
  const timeline = new Timeline(
    () => ({ extent, resolution: 0.01, center: [0, 0] }),
    (s, i, msg) => (s ? done() : fail(Error(msg))),
    () => {},
    () => {},
  )
  timeline.configure('temperature', sequence(source, undefined, 'source'), source, 0.5)
  const run = (command) =>
    new Promise((resolve, reject) => {
      done = resolve
      fail = reject
      command()
    })
  await run(() => timeline.seek(1))
  cols = [0, 1]
  extent = [-10, 0, 10, 1]
  await run(() => timeline.reload())
  assert.deepEqual(downloads, ['0', '1'])
  await run(() => timeline.seek(2))
  timeline.configure('temperature', sequence(source, undefined, 'source'), source, 186)
  await run(() => timeline.seek(2))
  assert.equal(downloads.length, 6)
})

test('changing projection during a pending seek uses the requested day and isolates globe sampling', async (t) => {
  const { globeView } = await vite.ssrLoadModule('/src/map/projection.ts')
  const view = { extent: [10, 10, 15, 15], center: [12, 12], resolution: 0.08 }
  const scales = []
  globalThis.cancelAnimationFrame = () => {}
  t.after(() => {
    delete globalThis.cancelAnimationFrame
  })
  t.mock.method(globalThis, 'fetch', async (url) => {
    const u = new URL(url, 'http://local')
    if (u.pathname.endsWith('/metadata'))
      return Response.json({ code: 0, data: { ...source, selected_time: u.searchParams.get('time') } })
    scales.push(u.searchParams.get('previous_scale'))
    return Response.json({ code: 0, data: { factor: 1, scale_factor: 1, blocks: [] } })
  })
  const timeline = new Timeline(
    () => view,
    () => {},
    () => {},
    () => {},
  )
  timeline.configure('temperature', sequence(source, undefined, 'source'), source, 0.5)
  await timeline.seek(0)
  timeline.seek(1)
  timeline.stop()
  const signal = new AbortController().signal
  const prepared = await timeline.prepare(globeView, signal)
  assert.equal(prepared.metadata.selected_time, times[1])
  assert.equal(timeline.matches(1, source), false)
  assert.equal(timeline.matches(1, { ...prepared.metadata, forecast_id: 'other' }), false)
  await timeline.prepare(view, signal)
  assert.deepEqual(scales, [null, null, '0.08'])
})
test('an aborted transfer is never started by a late caller', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => {
    throw Error('unexpected request')
  })
  await assert.rejects(binary('/field/block', AbortSignal.abort()))
  assert.equal(fetch.mock.callCount(), 0)
})

const dataset = { dataset_id: 'temperature', variable: 'thetao' }
const forecast = { ...dataset, provider: 'model', method: 'test', versions: { today: '1' } }
test('one catalog can fail without losing the other, both failing remains an error', async (t) => {
  let unavailable = 'forecasts'
  t.mock.method(globalThis, 'fetch', async (url) =>
    url.endsWith(unavailable)
      ? new Response(null, { status: 503 })
      : Response.json({ code: 0, data: url.endsWith('forecasts') ? [forecast] : [dataset] }),
  )
  const sources = await discover()
  assert.equal(sources.entries.length, 1)
  assert.ok(sources.warning)
  unavailable = 'datasets'
  const predictions = await discover()
  assert.equal(predictions.forecasts.length, 1)
  assert.equal(predictions.sources.length, 0)
  assert.ok(forecastsChanged(sources, predictions, dataset.dataset_id))
  unavailable = ''
  await assert.rejects(discover())
})
test('a conditional 304 keeps the cached forecast, a new version invalidates it', async (t) => {
  let tag
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    if (url.endsWith('datasets')) return Response.json({ code: 0, data: [dataset] })
    tag = init.headers['If-None-Match']
    return tag
      ? new Response(null, { status: 304 })
      : Response.json({ code: 0, data: [forecast] }, { headers: { ETag: 'version' } })
  })
  const first = await discover(),
    next = await discover(first)
  assert.equal(tag, 'version')
  assert.equal(next.forecasts, first.forecasts)
  const newer = { ...first, forecasts: [{ ...forecast, versions: { today: '2' } }] }
  assert.ok(forecastsChanged(next, newer, dataset.dataset_id))
  assert.equal(forecastsChanged(next, newer, 'salinity'), false)
})

test('historical and future predictions align by date and stable ID, never by array position', () => {
  const a = { ...forecast, forecast_id: 'a' },
    b = { ...forecast, forecast_id: 'b', method: 'other' }
  const data = {
    history: { dates: ['01', '02'], values: [1, 2] },
    baseline: { date: '03', value: 3 },
    forecast_history: {
      dates: ['02', '03'],
      series: [
        { ...b, values: [6, 7] },
        { ...a, values: [5, null] },
      ],
    },
    source_after: { dates: ['04'], values: [4] },
    forecast: { dates: ['04'], series: [{ ...a, values: [8] }] },
  }
  const { dates, predictions, observations } = alignSeries(data)
  assert.deepEqual(dates, ['01', '02', '03', '04'])
  assert.deepEqual(observations, [1, 2, 3, 4])
  assert.deepEqual(predictions.find((p) => p.forecast_id === 'a').values, [null, 5, null, 8])
  assert.deepEqual(predictions.find((p) => p.forecast_id === 'b').values, [null, 6, 7, null])
})

test('calendar selects a 15-day UTC window across year boundaries without losing forecasts', () => {
  const list = Array.from({ length: 19 }, (_, i) => new Date(Date.UTC(2026, 11, 23 + i)).toISOString())
  const seq = sequence({ times: list.slice(0, 12) }, { times: list.slice(10) }, 'combined', '2027-01-01')
  assert.deepEqual(seq.times, list.slice(2, 17))
  assert.equal(seq.split, 10)
  assert.equal(seq.times[7].slice(0, 10), '2027-01-01')
})

test('point readout follows real days and blends the actual source and forecast frames', () => {
  const left = { selected_time: times[0] },
    right = { selected_time: times[1], forecast_id: 'a' }
  const aligned = {
    dates: times.map((t) => t.slice(0, 10)),
    observations: [4, 5, null],
    predictions: [{ forecast_id: 'a', values: [3, 8, null] }],
  }
  assert.equal(frameSample(aligned, left).value, 4)
  assert.equal(frameSample(aligned, right).value, 8)
  assert.equal(frameSample(aligned, { ...right, forecast_id: undefined }).value, 5)
  const mid = frameSample(aligned, left, right, 0.25)
  assert.equal(mid.value, 5)
  assert.equal(mid.position, 0.25)
  assert.equal(mid.time, '2026-12-01T06:00:00.000Z')
  assert.equal(frameSample(aligned, right, { ...right, selected_time: times[2] }, 0.3).value, null)
  assert.equal(frameSample(aligned, left, { ...right, forecast_id: 'missing' }, 0.5).value, null)
})
test('map hover uses the same interpolation as the rendered cell and respects missing values', () => {
  const frame = (v) => ({
    metadata: source,
    factor: 1,
    tiles: new Map([
      ['1/0/0', { factor: 1, values: [v], width: 1, source_col_start: 0, source_row_start: 0 }],
    ]),
  })
  assert.equal(probe({ left: frame(4), right: frame(8), weight: 0.25 }, [-179, 0]).value, 5)
  assert.ok(Number.isNaN(probe({ left: frame(4), right: frame(NaN), weight: 0.25 }, [-179, 0]).value))
})

test('coastal tiles wrap and exclude touching neighbours', () => {
  assert.deepEqual([...tileKeys([175, 0, 185, 5])], ['35_0', '-36_0'])
  assert.deepEqual([...tileKeys([-185, 0, -175, 5])], ['35_0', '-36_0'])
})
test('contour cache tolerates wrapped drags and requests a refresh after overscan', () => {
  const cache = { west: 174, north: 10, w: 120, h: 120, r: 0.1 }
  const view = { west: -185, north: 9, w: 100, h: 100, r: 0.1 }
  assert.ok(covers(cache, view))
  assert.equal(covers(cache, { ...view, west: -180 }), false)
})
test('marching squares breaks at missing values and resolves saddle cells', () => {
  const run = (data) => segments({ xs: [0, 1], ys: [0, 1], data, minimum: 1, maximum: 1, interval: 1 }).minor
  assert.deepEqual([...run([0, 2, 0, 2])], [0.5, 0, 0.5, 1])
  assert.equal(run([NaN, 2, 0, 2]).length, 0)
  assert.equal(run([0, 2, 2, 0]).length, 8)
})
test('different grids, depth levels or scale factors cannot be blended', () => {
  const left = { factor: 1, depthIndex: 0, metadata: source }
  const right = { ...left, metadata: { ...source, selected_time: times[1] } }
  assert.equal(interpolationIssue(left, right), '')
  assert.ok(interpolationIssue(left, { ...right, factor: 3 }))
  assert.ok(interpolationIssue(left, { ...right, depthIndex: 1 }))
  assert.ok(interpolationIssue(left, { ...right, metadata: { ...right.metadata, grid_id: 'new' } }))
})
test('marine names and current names retain both languages without a city index', () => {
  const labels = []
  const ctx = {
    save() {},
    restore() {},
    measureText: (s) => ({ width: s.length * 7 }),
    strokeText() {},
    fillText: (s) => labels.push(s),
  }
  const settings = {
    lines: false,
    names: true,
    scale: 1,
    left: 0,
    sidebarInset: 0,
    right: 0,
    top: 0,
    bottom: 800,
  }
  geography(ctx, 120, 32, 0.01, settings, 1000, 800, { getPropertyValue: () => '#fff' })
  geography(ctx, 133, 34, 0.01, settings, 1000, 800, { getPropertyValue: () => '#fff' })
  for (const name of ['东海', 'East China Sea', '黑潮区', 'Kuroshio']) assert.ok(labels.includes(name), name)
  labels.length = 0
  geography(ctx, 120, 32, 0.01, { ...settings, left: 960, sidebarInset: 960 }, 1000, 800, {
    getPropertyValue: () => '#fff',
  })
  assert.ok(!labels.includes('东海'))
})
test('atlas retains bilingual marine data and filters minor cities only', async () => {
  const { readFile } = await import('node:fs/promises')
  const places = [
    ...JSON.parse(await readFile(new URL('../../server/assistant/regions.json', import.meta.url), 'utf8')),
    ...JSON.parse(await readFile(new URL('../src/map/places.json', import.meta.url), 'utf8')),
  ]
  assert.ok(places.some(([, , , kind, cn, en]) => kind === 0 && cn === '东海' && en === 'East China Sea'))
  assert.ok(places.some(([, , , kind, cn, en]) => kind === 2 && cn === '上海' && en === 'Shanghai'))
  assert.ok(places.filter((row) => row[3] === 2).every((row) => row[2] >= 5))
})

test('map builds reject a second hierarchy for a province and retain sea labels', async () => {
  checkAtlas()
  const { readFile } = await import('node:fs/promises')
  const rows = [
    ...JSON.parse(await readFile(new URL('../../server/assistant/regions.json', import.meta.url), 'utf8')),
    ...JSON.parse(await readFile(new URL('../src/map/places.json', import.meta.url), 'utf8')),
  ]
  const { PlaceKind, places } = await vite.ssrLoadModule('/src/map/placeNames.ts')
  assert.ok(places.some(([, , , name, en]) => name === '台湾东部海域' && en === 'East of Taiwan'))
  const province = rows.find((row) => row[4] === '台湾')
  assert.equal(province[3], PlaceKind.Province)
  assert.equal(rows.find((row) => row[4] === '台北')[3], PlaceKind.ProvincialCenter)
  assert.throws(
    () => checkLabels([...rows, [province[0], province[1], 5, PlaceKind.Country, '测试', 'test']]),
    /行政层级/,
  )
  province[4] = '测试'
  assert.throws(() => checkLabels(rows), /台湾/)
})

test('atlas geometry accepts land-only topology at every scale', async () => {
  const { readFile } = await import('node:fs/promises')
  const { unpackGeometry } = await vite.ssrLoadModule('/src/map/geometry.ts')
  for (const scale of [110, 50, 10]) {
    const file = new URL('../node_modules/world-atlas/land-' + scale + 'm.json', import.meta.url)
    const topology = JSON.parse(await readFile(file, 'utf8'))
    assert.deepEqual(Object.keys(topology.objects), ['land'])
    const coords = unpackGeometry(topology)
    assert.ok(coords.length > 0 && coords.every(Number.isFinite))
  }
})

test('archive date selection keeps the nearest available window and chooses a real day', () => {
  const window = playbackWindow(source, undefined, 'source', '2027-03-01')
  assert.equal(window.baseDate, '2026-12-03')
  assert.equal(window.seq.times[window.index], times[2])
  assert.equal(playbackWindow(undefined, undefined, 'source', '2026-12-01').index, -1)
})

test('source-only datasets clear providers and timeline keeps every frame across a month boundary', async () => {
  const { providerChoices, dateLabels } = await vite.ssrLoadModule('/src/ui/dock.ts')
  assert.deepEqual(providerChoices([]), [])
  assert.deepEqual(
    providerChoices([{ provider: 'model' }, { provider: 'algorithm' }, { provider: 'model' }]),
    ['algorithm', 'model'],
  )
  const times = Array.from({ length: 15 }, (_, i) => new Date(Date.UTC(2026, 11, 24 + i)).toISOString())
  for (const width of [180, 196, 280, 294, 480, 518, 840]) {
    const ticks = dateLabels(times, width)
    assert.equal(ticks.labels.length, 15)
    assert.deepEqual(ticks.labels.slice(7, 9), width >= 294 ? ['12/31', '01/01'] : ['31', '01'])
    assert.equal(ticks.stagger, width < 196)
    assert.equal(ticks.tilted, width >= 196 && width < 518)
  }
  assert.deepEqual(dateLabels([], 0).labels, [])
  assert.deepEqual(dateLabels(times.slice(0, 1), 500).labels, ['12/24'])
})

test('map buffers translate across the dateline and reject exposed or oversized frames', () => {
  const size = [1200, 800]
  const b = mapBuffer(size, [174, -4, 186, 4])
  const shift = panTransform(b, size, [-185, -3.5, -173, 4.5])
  assert.ok(Math.abs(shift.x + b.x + 100) < 1e-6)
  assert.ok(Math.abs(shift.y + b.y - 50) < 1e-6)
  assert.equal(panTransform(b, size, [178, -4, 190, 4]), undefined)
  assert.equal(panTransform(b, [1280, 800], [174, -4, 186, 4]), undefined)
  assert.equal(panTransform(b, size, [177, -2, 183, 2]), undefined)
  const world = mapBuffer(size, [-180, -120, 180, 120])
  assert.ok(panTransform(world, size, [-150, -120, 210, 120]))
  assert.ok(panTransform(world, size, [-198, -132, 198, 132]))
  assert.equal(panTransform(world, size, [-270, -180, 270, 180]), undefined)
})

test('both directory tags are reused without refetching metadata', async (t) => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    const tag = init.headers['If-None-Match']
    calls.push([url, tag])
    return tag
      ? new Response(null, { status: 304 })
      : Response.json(
          { code: 0, data: url.endsWith('datasets') ? [dataset] : [forecast] },
          { headers: { ETag: url } },
        )
  })
  const first = await discover()
  const next = await discover(first)
  assert.equal(next.sources, first.sources)
  assert.equal(next.forecasts, first.forecasts)
  assert.deepEqual(
    calls.slice(2),
    ['/api/v1/datasets', '/api/v1/forecasts'].map((url) => [url, url]),
  )
})

test('missing maps allow offline builds and failed compilers fall back to Natural Earth', () => {
  const runs = []
  const run = (cmd, args) => {
    runs.push([cmd, args.at(-1)])
    return { status: 1 }
  }
  assert.equal(prepareMaps('tests', 'local', run, 'tests'), 'fallback')
  assert.equal(runs.length, 0)
  assert.equal(prepareMaps('tests', undefined, run, 'tests'), 'fallback')
  assert.deepEqual(runs, [['uv', '--osm-only']])
})

test('land index uses the same even-odd parity for coasts, islands and holes', () => {
  const coast = new CoastIndex()
  for (const half of [2, 1, 0.25]) {
    coast.edge(-half, -half, -half, half)
    coast.edge(half, half, half, -half)
  }
  assert.deepEqual(
    [0, 0.5, 1, 1.5, 2, 2.5].map((y) => coast.contains(0, y)),
    [true, false, true, true, false, false],
  )
  assert.equal(coast.contains(-3, 0), false)
})
function sampleField(factor, values) {
  const width = 360,
    block_size = 4
  const metadata = {
    width,
    block_size,
    variable: 'thetao',
    longitude_edges: Array.from({ length: 361 }, (_, i) => i - 180),
    latitude_edges: Array.from({ length: 2 * factor + 1 }, (_, i) => factor - i),
  }
  const tiles = new Map()
  for (const [column, row] of values)
    tiles.set(factor + '/0/' + column, {
      width: row.length,
      source_col_start: column * block_size * factor,
      source_row_start: 0,
      values: new Float32Array([...row, ...row]),
    })
  return { factor, metadata, tiles }
}
test('full contour sampling preserves a one-cell peak across blocks, and stops at missing cells', () => {
  const view = { west: -178, north: 1, w: 2, h: 1, r: 2 }
  const values = [
    [0, [0, 0, 0, 0]],
    [1, [8, 0, NaN, 8]],
  ]
  const s = sampleGrid(view, sampleField(1, values), { minimum: 4, maximum: 4 })
  assert.deepEqual([...s.xs], [-0.25, 0.25, 0.75, 1.25, 1.75, 2.25])
  assert.deepEqual([...s.data.slice(0, 6)], [0, 0, 0, 8, 0, NaN])
  const lines = segments({ ...s, interval: 4 }).minor
  assert.deepEqual([...lines], [1, 0.25, 1, 0.75, 1.5, 0.25, 1.5, 0.75])
})
test('overview samples align across the date line and interpolate only finite pairs', () => {
  const view = { west: 177, north: 3, w: 6, h: 6, r: 1 }
  const a = sampleField(3, [
    [29, [1, 2, 3, 4]],
    [0, [6, 7, 8, 9]],
  ])
  const b = sampleField(3, [
    [29, [1, 2, 3, 6]],
    [0, [8, NaN, 8, 9]],
  ])
  const s = sampleGrid(view, a, { minimum: 0, maximum: 10 }, b, 0.5)
  assert.deepEqual([...s.xs], [-1.5, 1.5, 4.5, 7.5])
  assert.deepEqual([...s.data.slice(0, 4)], [3, 5, 7, NaN])
})

test('magnified smooth isolines follow the bilinear field instead of a chord', () => {
  const input = { xs: [0, 64], ys: [0, 64], data: [0, 0, 0, 4], minimum: 1, maximum: 1, interval: 1 }
  assert.equal(segments(input).minor.length, 4)
  const curve = segments({ ...input, smooth: true }).minor
  assert.ok(curve.length > 4)
  for (let i = 0; i < curve.length; i += 2) {
    assert.ok(Math.abs((4 * curve[i] * curve[i + 1]) / (64 * 64) - 1) < 1e-6)
  }
  assert.equal(segments({ ...input, smooth: true, data: [0, 0, NaN, 4] }).minor.length, 0)
})

test('coast tiles join each ring to its own start without repeatedly closing the full path', (t) => {
  const previous = globalThis.Path2D
  t.after(() => {
    if (previous) globalThis.Path2D = previous
    else delete globalThis.Path2D
  })
  const calls = []
  globalThis.Path2D = class {
    moveTo(x, y) {
      calls.push(['M', x, y])
    }
    lineTo(x, y) {
      calls.push(['L', x, y])
    }
  }
  const data = new Int32Array([
    3, 0, 0, 100000, 0, 0, 100000, 3, 200000, 200000, 300000, 200000, 200000, 300000,
  ])
  decodeCoast(data.buffer)
  assert.deepEqual(calls[3], ['L', 0, 0])
  assert.deepEqual(calls[4], ['M', 2, 2])
  assert.deepEqual(calls[7], ['L', 2, 2])
})

test('chart lines keep different methods separate without inventing values on missing days', async () => {
  const { chartLines } = await vite.ssrLoadModule('/src/analysis/chart.ts')
  const lines = chartLines({
    observations: [0, 2, null],
    predictions: ['v2', 'custom'].map((method) => ({
      provider: 'model',
      method,
      forecast_id: 'model/' + method,
      values: [null, 3, 5],
    })),
  })
  assert.deepEqual(
    lines.map((l) => l.key),
    ['source', 'model/v2', 'model/custom'],
  )
  assert.deepEqual(lines[0].values, [0, 2, null])
  assert.deepEqual(lines[1].values, [null, 3, 5])
  assert.equal(lines[2].name, 'AI 模型 · custom')
})
test('point store follows interpolation without changing the daily score or chart samples', async () => {
  const { usePoint } = await vite.ssrLoadModule('/src/analysis/points.ts')
  const point = usePoint(createPinia())
  const [a, b] = times.map((t) => t.slice(0, 10))
  point.series = {
    history: { dates: [], values: [] },
    baseline: { date: a, value: 10 },
    forecast: { dates: [b], series: [{ forecast_id: 'f', values: [14] }] },
    source_after: { dates: [], values: [] },
    comparison: { daily: { [a]: { mae: 0.2 } } },
  }
  const left = { metadata: { selected_time: times[0] } },
    right = { metadata: { selected_time: times[1], forecast_id: 'f' } }
  const samples = point.aligned
  point.follow({ left, right, weight: 0.25 })
  assert.equal(point.day, a)
  assert.equal(point.sample.value, 11)
  assert.equal(point.sample.estimated, true)
  assert.equal(point.series.comparison.daily[point.day].mae, 0.2)
  assert.equal(point.aligned, samples)
  assert.deepEqual(samples.observations, [10, null])
  point.follow({ left: right, weight: 0 })
  assert.equal(point.day, b)
  assert.equal(point.sample.value, 14)
  assert.equal(point.sample.estimated, false)
  point.clear()
  assert.equal(point.sample, undefined)
  point.$dispose()
})
test('map scale and hover updates are local to a mounted map', async () => {
  const { useMapOverlay } = await vite.ssrLoadModule('/src/ui/workbench.ts')
  const overlay = useMapOverlay(),
    other = useMapOverlay()
  overlay.scaleBar(0.001, 0, 0.001)
  assert.equal(overlay.text.value, '10 km')
  assert.equal(other.text.value, '')
  overlay.hover.value = { data: { value: 1, box: [0, 0, 1, 1] }, weight: 0 }
  overlay.updateValue(0, 0.25)
  assert.equal(overlay.hover.value.data.value, 0)
  assert.equal(overlay.hover.value.weight, 0.25)
  assert.equal(other.hover.value, undefined)
})

test('appearance only accepts known tokens, bounded dimensions and full hex colors', async () => {
  const { normalize, defaults } = await vite.ssrLoadModule('/src/ui/appearance.ts')
  assert.deepEqual(normalize(null), defaults)
  const input = normalize({
    skin: '__proto__',
    dark: 'url(https://test.invalid)',
    radius: 150,
    glass: 'true',
    image: 1,
    shadow: -5,
    spacing: NaN,
    border: 999,
    intensity: 30,
  })
  assert.equal(input.dark, defaults.dark)
  assert.equal(input.skin, 'ocean')
  assert.equal(input.glass, false)
  assert.equal(input.image, false)
  assert.deepEqual(
    [input.radius, input.shadow, input.spacing, input.border, input.intensity],
    [30, 0, 0, 45, 20],
  )
})
test('light and dark custom colors stay separate, with independent contrast fallback', async () => {
  const { colors, normalize } = await vite.ssrLoadModule('/src/ui/appearance.ts')
  const p = normalize({
    skin: 'custom',
    dark: '#111111',
    light: '#195489',
    panelLight: '#ffffff',
    panelDark: '#eeeeee',
  })
  assert.equal(colors(p, true).accent, '#195489')
  assert.equal(colors(p, true).adjusted, false)
  assert.equal(colors(p, false).adjusted, true)
  assert.equal(colors(p, false).panel, '#111b2e')
  assert.deepEqual(colors({ ...p, glass: true }, false), colors(p, false))
})

test('palette steps encode solid colors for valid ocean samples', async () => {
  const { tables, colorScale } = await vite.ssrLoadModule('/src/palette.ts')
  tables.set(
    'test',
    Array.from({ length: 256 }, (_, i) => [i, 0, 255 - i]),
  )
  try {
    for (const steps of [6, 12, 24, 256]) {
      const { colorTable } = colorScale('test', 0, 10, steps)
      assert.equal(colorTable.length, 4 * steps)
      assert.ok(colorTable.every((byte, i) => i % 4 !== 3 || byte === 255))
    }
  } finally {
    tables.delete('test')
  }
})
test('incomplete color edits retain the preceding valid theme settings', async () => {
  const { normalize, defaults } = await vite.ssrLoadModule('/src/ui/appearance.ts')
  const old = { ...defaults, dark: '#abc123' }
  const next = normalize({ ...old, dark: '#ab', glass: true }, old)
  assert.equal(next.dark, old.dark)
  assert.equal(next.glass, true)
  assert.equal(normalize({ ...next, dark: '#fefefe' }, next).dark, '#fefefe')
})

test('daily selection preserves a non-midnight source and rejects ambiguous intraday times', async () => {
  const { dailyTime } = await vite.ssrLoadModule('/src/data/timeline.ts')
  const day = '2026-12-05',
    noon = day + 'T12:00:00Z',
    midnight = day + 'T00:00:00Z'
  assert.equal(dailyTime([noon], day), noon)
  assert.equal(dailyTime([noon, midnight], day), midnight)
  assert.equal(dailyTime([noon, day + 'T18:00:00Z'], day), undefined)
})

test('globe texture rows follow the clipped polar cap and the partial last block', async () => {
  const { textureGrid } = await vite.ssrLoadModule('/src/map/grid.ts')
  const grid = {
    width: 4320,
    longitude_edges: [-180 - 1 / 24],
    latitude_edges: [90, 90 - 1 / 24, -80 - 1 / 24],
  }
  for (const factor of [1, 3]) {
    const [, north, cols, end] = textureGrid(grid, factor)
    const row = (latitude) => ((north - latitude) * cols) / 360
    assert.equal(Math.floor(row(90)), 0)
    assert.equal(Math.floor(row(89.77)), Math.floor(((90 + 1 / 24 - 89.77) * 12) / factor))
    assert.ok(Math.abs(end - 2041 / factor) < 1e-7)
  }
})

test('Dock and assistant set playback state without toggling or restarting repeated commands', async () => {
  const { transport } = await vite.ssrLoadModule('/src/ui/dock.ts')
  const { useControls } = await vite.ssrLoadModule('/src/stores/controls.ts')
  const ui = useControls(createPinia())
  ui.busy = false
  const calls = []
  const timeline = {
    index: 2,
    seq: { times },
    playing: false,
    loop: false,
    speed: 1,
    seek(i, playing) {
      calls.push([i, playing])
      this.index = i
      this.playing = playing
    },
  }
  const player = transport(timeline, () => {})
  player.playback({ playing: true, loop: true, speed: 2 })
  player.playback({ playing: true, loop: true, speed: 2 })
  assert.deepEqual(calls, [[0, true]])
  assert.equal(ui.speed, '2')
  assert.equal(ui.loop, true)
  player.playback({ speed: 0.25, loop: false })
  assert.equal(timeline.speed, 0.25)
  assert.equal(ui.loop, false)
  assert.equal(timeline.playing, true)
  player.playback({ playing: false })
  player.playback({ playing: false })
  assert.deepEqual(calls, [
    [0, true],
    [0, false],
  ])
  player.speed('5')
  player.loop()
  player.toggle()
  assert.deepEqual([timeline.playing, timeline.speed, timeline.loop], [true, 5, true])
  player.toggle()
  timeline.seq.times = [times[0]]
  player.playback({ playing: true })
  assert.equal(timeline.playing, false)
})
