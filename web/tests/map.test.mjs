import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { prepareMaps } from '../tools/prepare-maps.mjs'

const vite = await createServer({
  configFile: false,
  optimizeDeps: { noDiscovery: true },
  cacheDir: 'node_modules/.vite-tests',
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: 'custom',
})
after(() => vite.close())
const { Timeline, sequence, playbackWindow } = await vite.ssrLoadModule('/src/data/timeline.ts')
const { bounds, near, mapBuffer, panTransform } = await vite.ssrLoadModule('/src/map/world.ts')
const { probe } = await vite.ssrLoadModule('/src/map/grid.ts')
const { binary } = await vite.ssrLoadModule('/src/data/api.ts')
const { discover, forecastsChanged } = await vite.ssrLoadModule('/src/data/catalog.ts')
const { alignSeries, frameSample } = await vite.ssrLoadModule('/src/analysis/series.ts')
const { tileKeys } = await vite.ssrLoadModule('/src/map/coastalTiles.ts')
const { covers } = await vite.ssrLoadModule('/src/map/contours.ts')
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
  const settings = { lines: false, names: true, scale: 1, left: 0, right: 0, top: 0, bottom: 800 }
  geography(ctx, 120, 32, 0.01, settings, 1000, 800)
  geography(ctx, 133, 34, 0.01, settings, 1000, 800)
  for (const name of ['东海', 'East China Sea', '黑潮区', 'Kuroshio']) assert.ok(labels.includes(name), name)
})
test('atlas retains bilingual marine data and filters minor cities only', async () => {
  const { readFile } = await import('node:fs/promises')
  const places = JSON.parse(await readFile(new URL('../src/map/places.json', import.meta.url), 'utf8'))
  assert.ok(places.some(([, , , kind, cn, en]) => kind === 0 && cn === '东海' && en === 'East China Sea'))
  assert.ok(places.some(([, , , kind, cn, en]) => kind === 2 && cn === '上海' && en === 'Shanghai'))
  assert.ok(places.filter((row) => row[3] === 2).every((row) => row[2] >= 5))
})

test('archive date selection keeps the nearest available window and chooses a real day', () => {
  const window = playbackWindow(source, undefined, 'source', '2027-03-01')
  assert.equal(window.baseDate, '2026-12-03')
  assert.equal(window.seq.times[window.index], times[2])
  assert.equal(playbackWindow(undefined, undefined, 'source', '2026-12-01').index, -1)
})

test('switching to a source-only dataset clears choices without destroying the provider host', async (t) => {
  const { providerButtons } = await vite.ssrLoadModule('/src/ui/dock.ts')
  const cleared = []
  const previous = globalThis.document
  t.after(() => {
    if (previous === undefined) delete globalThis.document
    else globalThis.document = previous
  })
  globalThis.document = { getElementById: (id) => ({ replaceChildren: () => cleared.push(id) }) }
  providerButtons([], undefined, 'source', () => {})
  assert.deepEqual(cleared, ['provider', 'method'])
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
  assert.equal(mapBuffer(size, [-180, -90, 180, 90]).x, 0)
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
