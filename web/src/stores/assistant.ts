import { assistantMap } from '../ui/assistantMap'
import { defineStore } from 'pinia'
import { computed, ref, shallowRef, onScopeDispose } from 'vue'
import { Conversations, newConversation, type Preview } from '../data/conversations'
import { ask, clearSession, type Entry, type ToolStep, type RetryInfo } from '../data/assistant'

export const useAssistant = defineStore('assistant', () => {
  const map = assistantMap()
  const archive = new Conversations()
  // Keep saved records cloneable by IndexedDB. Only the current turn changes during streaming.
  const current = shallowRef(newConversation())
  const ready = ref(false)
  const notice = ref('')
  const history = shallowRef<Preview[] | null>(null)
  const pending = ref(false)
  const retry = shallowRef<RetryInfo>()
  const partial = ref('')
  const turn = shallowRef<{ question: Entry; answer: Entry }>()
  const ids = new WeakMap<Entry, number>()
  let serial = 0
  function key(entry: Entry) {
    if (!ids.has(entry)) ids.set(entry, ++serial)
    return ids.get(entry)!
  }
  const saved = computed(() =>
    current.value.entries.map((entry) => ({ id: key(entry), entry, streaming: false, error: '' })),
  )
  const messages = computed(() => {
    if (!turn.value) return saved.value
    const { question, answer } = turn.value
    return [
      ...saved.value,
      { id: key(question), entry: question, streaming: false, error: '' },
      {
        id: key(answer),
        entry: { ...answer, text: partial.value, tools: tools.value },
        streaming: true,
        error: error.value,
      },
    ]
  })
  const tools = shallowRef<ToolStep[]>([])
  const error = ref('')
  let navigation = 0
  let controller: AbortController | undefined

  async function restore() {
    try {
      await archive.open()
      current.value = await archive.current()
    } catch {
      notice.value = archive.persistent ? '无法恢复旧记录' : '浏览器存储不可用，本次对话仅在内存保存'
    } finally {
      ready.value = true
    }
  }
  void restore()
  function cancel() {
    map.stop()
    retry.value = undefined
    controller?.abort()
    controller = undefined
    pending.value = false
    turn.value = undefined
    partial.value = ''
    tools.value = []
    error.value = ''
  }
  onScopeDispose(() => {
    cancel()
    archive.close()
  })

  function back() {
    navigation++
    history.value = null
  }
  async function list() {
    map.stop()
    const n = ++navigation
    try {
      const previews = await archive.list()
      if (n === navigation) history.value = previews
    } catch {
      notice.value = '无法读取会话历史'
    }
  }
  async function select(id?: string) {
    if (id === current.value.id) {
      back()
      return
    }
    const n = ++navigation
    try {
      const next = id ? await archive.get(id) : newConversation()
      if (n !== navigation) return
      if (!next) {
        await list()
        return
      }
      cancel()
      map.reset()
      current.value = next
      archive.select(next.id)
      back()
    } catch {
      notice.value = '无法读取会话'
    }
  }
  async function remove(id: string) {
    if (current.value.id === id) cancel()
    try {
      await archive.remove(id)
      if (current.value.id === id) await select()
      if (history.value) await list()
    } catch {
      notice.value = '删除失败，请重试'
      return
    }
    try {
      await clearSession(id)
    } catch {
      notice.value = '本地已删除，服务端暂时无法连接，记忆将自动过期'
    }
  }

  async function submit(message: string) {
    if (!ready.value || pending.value || !message.trim()) return
    cancel()
    const started = performance.now()
    const action = map.begin(message)
    const request = new AbortController()
    controller = request
    const signal = request.signal
    const thread = current.value
    const question: Entry = { role: 'user', text: message.trim() }
    const answer: Entry = { role: 'assistant', text: '' }
    turn.value = { question, answer }
    pending.value = true
    try {
      const result = await ask(
        question.text,
        thread.entries,
        thread.id,
        signal,
        (text) => {
          if (!signal.aborted) partial.value = text
        },
        (step) => {
          if (signal.aborted) return
          tools.value = tools.value.some((s) => s.call_id === step.call_id)
            ? tools.value.map((s) => (s.call_id === step.call_id ? step : s))
            : [...tools.value, step]
        },
        (state) => {
          if (!signal.aborted) retry.value = state
        },
        action.context,
      )
      if (signal.aborted) return
      Object.assign(answer, { text: result.text, blocked: result.blocked, tools: result.tools })
      answer.duration = Math.round(performance.now() - started)
      if (result.attachments?.length) {
        answer.attachments = result.attachments.filter((a) => a.type === 'series_card')
        action.finish(key(answer), result.attachments, result.tools)
      }
      const next = { ...thread, entries: [...thread.entries, question, answer] }
      archive.select(thread.id)
      const save = archive.save(next).catch(() => {
        notice.value = '无法保存历史，请检查浏览器可用空间'
      })
      // Keep the same entry identity and tool disclosure while the component finishes typing.
      current.value = next
      turn.value = undefined
      partial.value = ''
      tools.value = []
      await save
      if (!signal.aborted && history.value) void list()
    } catch (e) {
      if (signal.aborted) return
      tools.value = tools.value.map((s) =>
        s.ok === undefined ? { ...s, ok: false, summary: '请求中断' } : s,
      )
      error.value = (e as Error).message
    } finally {
      if (controller === request) {
        retry.value = undefined
        pending.value = false
        controller = undefined
      }
    }
  }

  return {
    map,
    current,
    ready,
    notice,
    history,
    pending,
    retry,
    messages,
    select,
    list,
    back,
    remove,
    submit,
    cancel,
  }
})
