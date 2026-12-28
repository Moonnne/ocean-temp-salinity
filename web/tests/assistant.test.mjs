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
          { type: 'done', reply: '温度和盐度', session_id: session, tool_calls: [completed] },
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
  assert.deepEqual(result.tools, [completed])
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
