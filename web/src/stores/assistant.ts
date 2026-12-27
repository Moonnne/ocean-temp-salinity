import { defineStore } from 'pinia'
import { ref, shallowRef, onScopeDispose } from 'vue'
import { Conversations, newConversation, type Preview } from '../data/conversations'
import { ask, clearSession, type ToolStep } from '../data/assistant'

export const useAssistant = defineStore('assistant', () => {
  const archive = new Conversations()
  // Keep saved records cloneable by IndexedDB. Only the current turn changes during streaming.
  const current = shallowRef(newConversation())
  const ready = ref(false)
  const notice = ref('')
  const history = shallowRef<Preview[] | null>(null)
  const pending = ref(false)
  const question = ref('')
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
    controller?.abort()
    controller = undefined
    pending.value = false
    question.value = ''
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

  async function submit(
    message: string,
    print: (text: string, final: boolean, signal: AbortSignal) => void | Promise<void>,
  ) {
    if (!ready.value || pending.value || !message.trim()) return
    cancel()
    const request = new AbortController()
    controller = request
    const signal = request.signal
    const thread = current.value
    question.value = message.trim()
    pending.value = true
    try {
      const result = await ask(
        question.value,
        thread.entries,
        thread.id,
        signal,
        (text) => {
          if (!signal.aborted) void print(text, false, signal)
        },
        (step) => {
          if (signal.aborted) return
          tools.value = tools.value.some((s) => s.call_id === step.call_id)
            ? tools.value.map((s) => (s.call_id === step.call_id ? step : s))
            : [...tools.value, step]
        },
      )
      if (signal.aborted) return
      const next = {
        ...thread,
        entries: [
          ...thread.entries,
          { role: 'user' as const, text: question.value },
          { role: 'assistant' as const, text: result.text, blocked: result.blocked, tools: result.tools },
        ],
      }
      archive.select(thread.id)
      const save = archive.save(next).catch(() => {
        notice.value = '无法保存历史，请检查浏览器可用空间'
      })
      await Promise.all([save, print(result.text, true, signal)])
      if (signal.aborted) return
      current.value = next
      question.value = ''
      if (history.value) void list()
    } catch (e) {
      if (signal.aborted) return
      tools.value = tools.value.map((s) =>
        s.ok === undefined ? { ...s, ok: false, summary: '请求中断' } : s,
      )
      error.value = (e as Error).message
    } finally {
      if (controller === request) {
        pending.value = false
        controller = undefined
      }
    }
  }

  return {
    current,
    ready,
    notice,
    history,
    pending,
    question,
    tools,
    error,
    select,
    list,
    back,
    remove,
    submit,
    cancel,
  }
})
