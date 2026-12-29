import { EventSourceParserStream } from 'eventsource-parser/stream'
import { attachments, type Attachment, type MapContext } from './attachments'
import { send } from './api'

export type ToolStep = {
  call_id: string
  name: string
  arguments: Record<string, string | number | boolean>
  ok?: boolean
  duration_ms?: number
  summary?: string
}
export type Entry = {
  role: 'user' | 'assistant'
  text: string
  blocked?: boolean
  tools?: ToolStep[]
  attachments?: Attachment[]
  duration?: number
}
type Answer = {
  text: string
  blocked: boolean
  session: string
  tools: ToolStep[]
  attachments?: Attachment[]
}
export type RetryInfo = { attempt: number; max_retries: number; delay_seconds: number }
type RetryUpdate = (retry?: RetryInfo) => void
type Progress = (step: ToolStep) => void
class MissingHistory extends Error {}

// Only send complete, accepted exchanges. Old local logs can contain interrupted turns.
export function historyFor(entries: Entry[]) {
  const history = []
  for (let i = 1; i < entries.length; i++) {
    const question = entries[i - 1]
    const answer = entries[i]
    if (question.role !== 'user' || answer.role !== 'assistant' || answer.blocked) continue
    if ([question, answer].some((item) => !item.text.trim() || item.text.length > 4000)) continue
    for (const item of [question, answer]) history.push({ role: item.role, content: item.text })
  }
  return history.slice(-20)
}

export async function readAnswer(
  stream: ReadableStream<Uint8Array<ArrayBuffer>>,
  update: (text: string) => void,
  progress: Progress = () => {},
  retry?: RetryUpdate,
  expected?: { session: string; context: MapContext },
): Promise<Answer> {
  const reader = stream
    .pipeThrough(new TextDecoderStream())
    .pipeThrough(new EventSourceParserStream({ maxBufferSize: 2 * 1024 * 1024 }))
    .getReader()
  let text = ''
  let waiting = false
  const steps = new Map<string, ToolStep>()
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) throw Error('助手响应中断，请重试')
      const event = JSON.parse(value.data)
      if (event.type === 'retry') {
        const { attempt, max_retries, delay_seconds } = event
        if (
          ![attempt, max_retries, delay_seconds].every(Number.isSafeInteger) ||
          attempt < 1 ||
          attempt > max_retries ||
          delay_seconds < 1
        )
          throw Error('助手响应格式错误')
        waiting = true
        retry?.({ attempt, max_retries, delay_seconds })
        continue
      }
      if (waiting) {
        retry?.()
        waiting = false
      }
      if (event.type === 'error') throw Error(event.message || '上游服务异常')
      if (event.type === 'history_required') throw new MissingHistory()
      if (event.type === 'tool_start' || event.type === 'tool_end') {
        if (event.type === 'tool_end') steps.set(event.call_id, event)
        progress(event)
        continue
      }
      if (event.type === 'done' && typeof event.reply === 'string' && event.reply.trim()) {
        const tools = Array.from(steps.values())
        const valid =
          expected &&
          !event.blocked &&
          expected.session === event.session_id &&
          expected.context.request_id === event.request_id &&
          expected.context.revision === event.revision
        return {
          ...(valid ? { attachments: attachments(event.attachments, tools) } : {}),
          text: event.reply,
          session: event.session_id,
          blocked: Boolean(event.blocked),
          tools,
        }
      }
      if ((event.type !== 'delta' && event.type !== 'replace') || typeof event.text !== 'string')
        throw Error('助手响应格式错误')
      text = event.type === 'replace' ? event.text : text + event.text
      update(text)
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export async function ask(
  message: string,
  entries: Entry[],
  session: string,
  signal: AbortSignal,
  update: (text: string) => void,
  progress: Progress,
  retry?: RetryUpdate,
  context?: MapContext,
) {
  async function request(restore: boolean) {
    const response = await send('/assistant/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({
        message,
        session_id: session,
        map_context: context,
        resume: !restore && entries.length > 0,
        history: restore ? historyFor(entries) : undefined,
      }),
      signal,
    })
    if (!response.body || !response.headers.get('content-type')?.includes('text/event-stream'))
      throw Error('助手响应格式错误')
    return readAnswer(response.body, update, progress, retry, context ? { session, context } : undefined)
  }
  try {
    return await request(false)
  } catch (error) {
    if (!(error instanceof MissingHistory)) throw error
    signal.throwIfAborted()
    return request(true)
  }
}

export async function clearSession(id: string) {
  await send('/assistant/sessions/clear', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: id }),
    signal: AbortSignal.timeout(8000),
  })
}
