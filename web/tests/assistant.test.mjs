import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'

const vite = await createServer({
  configFile: false,
  optimizeDeps: { noDiscovery: true },
  cacheDir: 'node_modules/.vite-assistant-tests',
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
  appType: 'custom',
})
after(() => vite.close())
const { readAnswer, historyFor } = await vite.ssrLoadModule('/src/data/assistant.ts')

function stream(...events) {
  const raw = events.map((event) => 'data: ' + JSON.stringify(event) + '\r\n\r\n').join('')
  return new ReadableStream({
    start(controller) {
      for (const byte of new TextEncoder().encode(raw)) controller.enqueue(Uint8Array.of(byte))
      controller.close()
    },
  })
}

test('split UTF-8, replacements and terminal answer', async () => {
  const seen = []
  const answer = await readAnswer(
    stream(
      { type: 'delta', text: '海温' },
      { type: 'tool_start', call_id: '1', name: 'list_datasets', arguments: {} },
      { type: 'replace', text: '盐度' },
      { type: 'done', reply: '盐度', session_id: 'session' },
    ),
    (text) => seen.push(text),
  )
  assert.deepEqual(seen, ['海温', '盐度'])
  assert.deepEqual(answer, { text: '盐度', session: 'session', blocked: false, tools: [] })
})

test('retry is transient, preserving completed tools and partial text across model rounds', async () => {
  const tool = { type: 'tool_end', call_id: '1', name: 'point_timeseries', arguments: {}, ok: true }
  const retry = { type: 'retry', attempt: 1, max_retries: 5, delay_seconds: 2 }
  const states = [],
    updates = []
  const result = await readAnswer(
    stream(
      { type: 'delta', text: '查询' },
      tool,
      retry,
      { ...retry, attempt: 2, delay_seconds: 4 },
      { type: 'delta', text: '完成' },
      { type: 'done', session_id: 'id', reply: '查询完成' },
    ),
    (t) => updates.push(t),
    undefined,
    (r) => states.push(r?.attempt),
  )
  assert.deepEqual(states, [1, 2, undefined])
  assert.deepEqual(updates, ['查询', '查询完成'])
  assert.deepEqual(result.tools, [tool])
  await assert.rejects(
    readAnswer(stream({ ...retry, delay_seconds: 0 }), () => {}),
    /格式错误/,
  )
})

test('interrupted streams and errors never become completed answers', async () => {
  const partial = { type: 'delta', text: 'partial' }
  await assert.rejects(
    readAnswer(stream(partial), () => {}),
    /中断/,
  )
  await assert.rejects(
    readAnswer(stream(partial, { type: 'error', message: 'broken' }), () => {}),
    /broken/,
  )
})

test('only completed, unblocked exchanges are sent to the model', () => {
  const user = { role: 'user', text: '盐度' }
  const answer = { role: 'assistant', text: '结果' }
  const entries = [
    { role: 'user', text: 'incomplete' },
    user,
    answer,
    user,
    { ...answer, blocked: true },
    user,
    { ...answer, text: 'a'.repeat(4001) },
  ]
  assert.deepEqual(historyFor(entries), [
    { role: 'user', content: '盐度' },
    { role: 'assistant', content: '结果' },
  ])
  assert.equal(historyFor(Array(15).fill([user, answer]).flat()).length, 20)
})

test('restore missing context once without re-sending tool traces', async (t) => {
  const { ask } = await vite.ssrLoadModule('/src/data/assistant.ts')
  const requests = []
  const progress = []
  const tool = { call_id: '1', name: 'list_datasets', arguments: {} }
  const completed = { ...tool, ok: true, duration_ms: 3, summary: '共 2 个数据集' }
  const session = 'a'.repeat(32)
  t.mock.method(globalThis, 'fetch', async (_, request) => {
    const body = JSON.parse(request.body)
    requests.push(body)
    const events = body.resume
      ? stream({ type: 'history_required' })
      : stream(
          { type: 'tool_start', ...tool },
          { type: 'tool_end', ...completed },
          { type: 'done', reply: '温度和盐度', session_id: session },
        )
    return new Response(events, { headers: { 'Content-Type': 'text/event-stream' } })
  })
  const entries = [
    { role: 'user', text: '温度' },
    { role: 'assistant', text: '温度数据', tools: [completed] },
  ]
  const result = await ask(
    '有哪些数据集？',
    entries,
    session,
    new AbortController().signal,
    () => {},
    (step) => progress.push(step),
  )
  assert.equal(requests.length, 2)
  assert.equal(requests[0].resume, true)
  assert.ok(!('history' in requests[0]))
  assert.equal(requests[1].resume, false)
  assert.deepEqual(requests[1].history, [
    { role: 'user', content: '温度' },
    { role: 'assistant', content: '温度数据' },
  ])
  assert.deepEqual(progress, [
    { type: 'tool_start', ...tool },
    { type: 'tool_end', ...completed },
  ])
  assert.deepEqual(result.tools, [{ type: 'tool_end', ...completed }])
})

test('transient history remains bounded and supports deletion without IndexedDB', async () => {
  const { Conversations, newConversation } = await vite.ssrLoadModule('/src/data/conversations.ts')
  const archive = new Conversations()
  const threads = Array.from({ length: 11 }, () => newConversation())
  for (const thread of threads) {
    thread.entries = Array.from({ length: 62 }, (_, i) => ({
      role: i % 2 ? 'assistant' : 'user',
      text: String(i),
    }))
    await archive.save(thread)
  }
  const previews = await archive.list()
  assert.equal(previews.length, 10)
  assert.ok(!('entries' in previews[0]))
  assert.equal(await archive.get(threads[0].id), undefined)
  const last = threads.at(-1).id
  assert.equal((await archive.get(last)).entries.length, 60)
  await archive.remove(last)
  assert.equal(await archive.get(last), undefined)
})

test('SSE accepts comments and multi-line data, split into individual UTF-8 bytes', async () => {
  const payload =
    ': ping\r\n\r\nevent: message\r\ndata: {"type":"delta",\r\ndata: "text":"温度"}\r\n\r\ndata: {"type":"done","reply":"温度","session_id":"ok"}\r\n\r\n'
  const bytes = new ReadableStream({
    start(controller) {
      for (const byte of new TextEncoder().encode(payload)) controller.enqueue(Uint8Array.of(byte))
      controller.close()
    },
  })
  const seen = []
  const result = await readAnswer(bytes, (text) => seen.push(text))
  assert.deepEqual(seen, ['温度'])
  assert.equal(result.text, '温度')
})

test('Markdown renders tables and code without enabling HTML or network content', async () => {
  const { renderMarkdown } = await vite.ssrLoadModule('/src/data/markdown.ts')
  const body = renderMarkdown(
    '**预测**\n\n|海域|温度|\n|---|---|\n|南海|25|\n\n```txt\n<demo>\n```\n\n<img src=x> ![x](https://example.com/image) [链接](javascript:alert(1))',
  )
  assert.match(body, /<strong>预测<\/strong>/)
  assert.match(body, /<table>/)
  assert.match(body, /&lt;demo&gt;/)
  assert.doesNotMatch(body, /<img|<a\s|<script/)
})

test('only the final state of each streamed tool is retained without a redundant done trace', async () => {
  const tool = { call_id: 'one', name: 'dataset_metadata', arguments: { dataset_id: 'global-salinity' } }
  const end = { ...tool, type: 'tool_end', ok: true, duration_ms: 10 }
  const result = await readAnswer(
    stream({ ...tool, type: 'tool_start' }, end, { type: 'done', reply: '盐度' }),
    () => {},
  )
  assert.deepEqual(result.tools, [end])
})

test('Markdown, safe links, task lists, footnotes and LaTeX share one renderer', async () => {
  const { renderMarkdown } = await vite.ssrLoadModule('/src/data/markdown.ts')
  const text = '## 水温\n\n> **南海** ~~盐度~~\n\n- [x] 完成\n\n[来源](https://example.com)[^1]\n\n[^1]: 说明'
  assert.match(renderMarkdown('华南的**盐度（PSU）**值'), /<strong>盐度（PSU）<\/strong>/)
  const html = renderMarkdown(text)
  for (const tag of [
    '<h2',
    '<blockquote',
    '<strong',
    '<s>',
    'task-list-item',
    'footnote',
    'rel="noopener noreferrer nofollow"',
  ])
    assert.ok(html.includes(tag), tag)
  for (const math of ['$T^2$', '\\(S_0\\)', '$$\\frac{1}{2}$$', '\\[x^2\\]']) {
    assert.match(renderMarkdown(math), /class="katex"/)
  }
  assert.doesNotMatch(
    renderMarkdown('$\\href{javascript:alert(1)}{点}$\n\n$\\includegraphics{https://example.com/x}$'),
    /<a |<img /,
  )
})
test('map effects require matching session, request, revision and successful tool', async () => {
  const { automatic } = await vite.ssrLoadModule('/src/data/attachments.ts')
  const context = { request_id: 'r', revision: 5 }
  const tool = {
    type: 'tool_end',
    call_id: '1',
    name: 'region_info',
    ok: true,
    arguments: { region_id: '加勒比海', show_on_map: true },
  }
  const region = {
    call_id: '1',
    type: 'focus_region',
    id: '1-focus_region',
    version: 1,
    region_id: '加勒比海',
  }
  const done = {
    type: 'done',
    reply: '定位加勒比海',
    session_id: 's',
    ...context,
    attachments: [region, region],
  }
  const read = async (e = {}, step = tool) =>
    (
      await readAnswer(stream(step, { ...done, ...e }), () => {}, undefined, undefined, {
        session: 's',
        context,
      })
    ).attachments ?? []
  assert.deepEqual(await read(), [region])
  for (const bad of [
    { session_id: 'x' },
    { request_id: 'x' },
    { revision: 6 },
    { blocked: true },
    { attachments: [{ ...region, url: 'x' }] },
    { attachments: [{ ...region, type: 'script' }] },
  ])
    assert.deepEqual(await read(bad), [])
  assert.deepEqual(await read({}, { ...tool, ok: false }), [])
  assert.equal(automatic([region], [tool]), region)
  for (const show_on_map of [undefined, false, 'true']) {
    assert.equal(automatic([region], [{ ...tool, arguments: { ...tool.arguments, show_on_map } }]), undefined)
  }
  assert.equal(automatic([region], [{ ...tool, ok: false }]), undefined)
  assert.equal(automatic([region], [{ ...tool, call_id: '2' }]), undefined)
  assert.equal(automatic([region, { ...region, call_id: '2' }], [tool, { ...tool, call_id: '2' }]), undefined)
})

test('complete Markdown envelopes and LaTeX fences render, normal code remains literal', async () => {
  const { renderMarkdown } = await vite.ssrLoadModule('/src/data/markdown.ts')
  const fence = String.fromCharCode(96).repeat(3)
  const block = (lang, body) => fence + lang + '\n' + body + '\n' + fence
  assert.match(renderMarkdown(block('markdown', '**温度**')), /<strong>温度/)
  for (const lang of ['math', 'latex', 'tex'])
    assert.match(renderMarkdown(block(lang, 'x^2')), /katex-display/)
  assert.doesNotMatch(renderMarkdown(block('txt', '$x^2$')), /katex/)
})
test('only versioned valid grid data can target a cell, including zero and missing values', async () => {
  const { attachments } = await vite.ssrLoadModule('/src/data/attachments.ts')
  const day = '2026-12-28',
    dataset_id = 'global-temperature',
    center = [115, 15],
    depth_m = 0.494
  const dates = Array.from({ length: 15 }, (_, i) =>
    new Date(Date.parse(day) + (i - 7) * 86400000).toISOString().slice(0, 10),
  )
  const steps = [
    {
      call_id: '1',
      name: 'point_timeseries',
      ok: true,
      arguments: { dataset_id, longitude: 115, latitude: 15, start_offset: -6, end_offset: 0 },
    },
  ]
  const series = {
    dataset_id,
    depth_m,
    variable: 'thetao',
    units: 'degrees_C',
    cell: { center, bbox: [114, 14, 116, 16], factor: 1 },
    baseline: { date: day, value: 0 },
    history: { dates: dates.slice(0, 7), values: Array(7).fill(null) },
    source_after: { dates: dates.slice(8), values: Array(7).fill(null) },
    forecast_history: { dates: dates.slice(0, 8), series: [] },
    forecast: { dates: dates.slice(8), series: [] },
  }
  const card = {
    type: 'series_card',
    version: 1,
    id: '1-series_card',
    call_id: '1',
    saved_at: '2026-12-28T06:00:00Z',
    series,
    versions: { source: { [day]: 'v2' } },
    start: 1,
    span: 7,
  }
  const point = {
    type: 'inspect_point',
    version: 1,
    id: '1-inspect_point',
    call_id: '1',
    dataset_id,
    depth_m,
    day,
    center,
    data_version: 'v2',
    forecast_id: null,
  }
  assert.deepEqual(attachments([card, point], steps), [card, point])
  for (const change of [
    { data_version: 'v1' },
    { center: [110, 15] },
    { depth_m: 200 },
    { forecast_id: 'fc_' + 'a'.repeat(24) },
  ])
    assert.deepEqual(attachments([card, { ...point, ...change }], steps), [card])
  assert.deepEqual(attachments([point], steps), [])
  series.units = 'degC'
  assert.equal(attachments([card, point], steps).length, 2)
  series.units = 'PSS-78'
  assert.deepEqual(attachments([card, point], steps), [])
  series.units = 'degree_C'
  series.baseline.value = null
  assert.equal(attachments([card, point], steps).length, 1)
  series.history.values.pop()
  assert.deepEqual(attachments([card, point], steps), [])
})

test('marine lookup binds aliases to the shared map index and wraps the dateline', async () => {
  const { attachments, regionBounds } = await vite.ssrLoadModule('/src/data/attachments.ts')
  const tool = {
    call_id: '1',
    name: 'region_info',
    ok: true,
    arguments: { region_id: 'Bering Sea', show_on_map: true },
  }
  const action = { version: 1, call_id: '1', type: 'focus_region', id: '1-focus_region', region_id: '白令海' }
  assert.deepEqual(attachments([action], [tool]), [action])
  assert.deepEqual(attachments([{ ...action, region_id: '渤海' }], [tool]), [])
  const [west, , east] = regionBounds(action.region_id)
  assert(west > east)
  assert(regionBounds('阿拉伯海').every(Number.isFinite))
})
test('a fresh cross-layer response can serve as target metadata without a second fetch', async (t) => {
  const { resolvePoint } = await vite.ssrLoadModule('/src/data/assistantFrame.ts')
  const id = 'global-salinity',
    day = '2026-12-13',
    time = day + 'T12:00:00Z'
  const meta = { dataset_id: id, selected_time: time, times: [time], depths_m: [1], version: 'v3' }
  const target = { dataset_id: id, depth_m: 1, day, data_version: 'v3', forecast_id: null }
  const directory = { entries: [meta], sources: [meta], forecasts: [] }
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({ code: 0, data: meta }))
  const load = (target) => resolvePoint(target, directory, undefined, undefined, new AbortController().signal)
  assert.deepEqual((await load(target)).meta, meta)
  assert.equal(request.mock.callCount(), 1)
  await assert.rejects(load({ ...target, data_version: 'v2' }), /更新/)
})

test('an area and its own reference point share one destination, unrelated locations never do', async () => {
  const { automatic } = await vite.ssrLoadModule('/src/data/attachments.ts')
  const { readFile } = await import('node:fs/promises')
  const rows = JSON.parse(
    await readFile(new URL('../../server/assistant/regions.json', import.meta.url), 'utf8'),
  )
  const sample = rows.find((row) => row[4] === '阿拉伯海')
  const focus = { type: 'focus_region', region_id: sample[4], call_id: '1' }
  const region = {
    name: 'region_info',
    ok: true,
    call_id: '1',
    arguments: { show_on_map: true, region_id: sample[4] },
  }
  const point = {
    name: 'point_timeseries',
    ok: true,
    call_id: '2',
    arguments: { show_on_map: true, longitude: sample[0], latitude: sample[1] },
  }
  assert.equal(automatic([focus], [region, point]), focus)
  point.arguments.latitude += 5
  assert.equal(automatic([focus], [region, point]), undefined)
})
