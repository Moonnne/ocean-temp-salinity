import '../styles/assistant.css'

type Frame = {
  type: 'delta' | 'tool' | 'replace' | 'done' | 'error'
  text?: string
  name?: string
  ok?: boolean
  message?: string
  reply?: string
  session_id?: string
  blocked?: boolean
}

const sessionCookie = 'ots_assistant_session'
const positionKey = 'ots-assistant-position'
const logKey = 'ots-assistant-log'
const maxEntries = 60
const intro = '我是智能 AI 助手，可以帮你查平台上的温度、盐度、预报和数据集。'
const placeholder = '问点数据相关的问题…'

type Entry = { role: 'user' | 'assistant'; text: string; blocked?: boolean }

function loadLog(): Entry[] {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(logKey) || '[]')
    if (!Array.isArray(raw)) return []
    return raw
      .filter(
        (item): item is Entry =>
          Boolean(item) &&
          (item.role === 'user' || item.role === 'assistant') &&
          typeof item.text === 'string',
      )
      .slice(-maxEntries)
  } catch {
    return []
  }
}

function node<K extends keyof HTMLElementTagNameMap>(tag: K, className = '', text = '') {
  const item = document.createElement(tag)
  if (className) item.className = className
  if (text) item.textContent = text
  return item
}

const cookie = (name: string) => {
  const hit = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'))
  return hit ? decodeURIComponent(hit[1]) : ''
}
const keepSession = (id: string) => {
  document.cookie = `${sessionCookie}=${encodeURIComponent(id)}; path=/; max-age=2592000; SameSite=Lax`
}
const dropSession = () => {
  document.cookie = `${sessionCookie}=; path=/; max-age=0; SameSite=Lax`
}

// 行内标记：加粗、行内代码、斜体，全部按文本节点插入，模型输出不会变成标签。
function inline(text: string) {
  const fragment = document.createDocumentFragment()
  let index = 0
  for (const match of text.matchAll(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g)) {
    if (match.index > index) fragment.append(text.slice(index, match.index))
    const token = match[0]
    const item =
      token.startsWith('**')
        ? node('strong', '', token.slice(2, -2))
        : token.startsWith('`')
          ? node('code', '', token.slice(1, -1))
          : node('em', '', token.slice(1, -1))
    fragment.append(item)
    index = match.index + token.length
  }
  if (index < text.length) fragment.append(text.slice(index))
  return fragment
}

const cells = (row: string) => row.replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim())

// 把回答按行拆成标题、列表、表格与段落，避免整段文字挤在一起。
function blocks(text: string) {
  const box = document.createDocumentFragment()
  const lines = text.replace(/\r/g, '').split('\n')
  let list: HTMLElement | null = null
  let ordered = false
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i].trim()
    if (!raw) {
      list = null
      continue
    }
    if (/^\|.*\|$/.test(raw) && /^\|[\s:|-]+\|$/.test((lines[i + 1] || '').trim())) {
      list = null
      const table = node('table')
      const head = node('tr')
      for (const cell of cells(raw)) {
        const th = node('th')
        th.append(inline(cell))
        head.append(th)
      }
      table.append(head)
      i += 2
      while (i < lines.length && /^\|.*\|$/.test(lines[i].trim())) {
        const row = node('tr')
        for (const cell of cells(lines[i].trim())) {
          const td = node('td')
          td.append(inline(cell))
          row.append(td)
        }
        table.append(row)
        i++
      }
      i--
      box.append(table)
      continue
    }
    const heading = raw.match(/^#{1,6}\s+(.*)$/) || raw.match(/^\*\*([^*]+)\*\*$/)
    if (heading) {
      list = null
      const title = node('h3')
      title.append(inline(heading[1]))
      box.append(title)
      continue
    }
    const bullet = raw.match(/^[-*•]\s+(.*)$/)
    const numbered = raw.match(/^\d+[.)]\s+(.*)$/)
    if (bullet || numbered) {
      const wantOrdered = Boolean(numbered)
      if (!list || ordered !== wantOrdered) {
        list = node(wantOrdered ? 'ol' : 'ul')
        ordered = wantOrdered
        box.append(list)
      }
      const item = node('li')
      item.append(inline((bullet || numbered)![1]))
      list.append(item)
      continue
    }
    list = null
    const paragraph = node('p')
    paragraph.append(inline(raw))
    box.append(paragraph)
  }
  return box
}

const iconMarkup = `
<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6"
  stroke-linecap="round" stroke-linejoin="round">
  <path d="M11.4 3.4 13 8.2l4.8 1.6-4.8 1.6-1.6 4.8-1.6-4.8L5 9.8l4.8-1.6Z"/>
  <path d="M18.3 14.6l.8 2.1 2.1.8-2.1.8-.8 2.1-.8-2.1-2.1-.8 2.1-.8Z"/>
</svg>`

export function initAssistant() {
  if (document.querySelector('.assistant')) return
  const shell = node('div', 'assistant')
  const fab = node('button', 'assistant-fab')
  fab.type = 'button'
  fab.title = '智能 AI 助手'
  fab.setAttribute('aria-label', '智能 AI 助手')
  fab.setAttribute('aria-expanded', 'false')
  fab.innerHTML = iconMarkup

  const tip = node('button', 'assistant-tip', intro)
  tip.type = 'button'
  tip.hidden = true

  const panel = node('section', 'assistant-panel')
  panel.hidden = true
  panel.setAttribute('aria-label', '智能 AI 助手')

  const head = node('header')
  const reset = node('button', 'assistant-reset', '清空对话')
  reset.type = 'button'
  const close = node('button', 'assistant-close', '×')
  close.type = 'button'
  close.setAttribute('aria-label', '收起')
  head.append(node('strong', '', '智能 AI 助手'), reset, close)

  const log = node('div', 'assistant-log')
  log.setAttribute('role', 'log')
  const hint = node(
    'p',
    'assistant-hint',
    '可以问：南海的水温怎么样、2026-12-20 东经120 北纬20 表层盐度、现在有哪些预报批次。',
  )
  log.append(hint)

  // 对话内容存本地，刷新后重新渲染；越界提示也一并保留。
  let entries = loadLog()
  const persist = () => {
    entries = entries.slice(-maxEntries)
    try {
      localStorage.setItem(logKey, JSON.stringify(entries))
    } catch {
      // 存储已满时放弃缓存，不影响对话
    }
  }
  const show = (entry: Entry) => {
    if (entry.role === 'user') {
      log.append(node('div', 'asst-me', entry.text))
      return
    }
    const bubble = node('div', entry.blocked ? 'asst-ai asst-blocked' : 'asst-ai')
    bubble.append(blocks(entry.text))
    log.append(bubble)
  }
  if (entries.length) {
    hint.remove()
    entries.forEach(show)
    log.scrollTop = log.scrollHeight
  }

  const form = node('form', 'assistant-form')
  const field = node('input')
  field.maxLength = 4000
  field.placeholder = placeholder
  field.autocomplete = 'off'
  const send = node('button', '', '发送')
  send.type = 'submit'
  form.append(field, send)

  panel.append(head, log, form)
  shell.append(tip, panel, fab)
  document.body.append(shell)

  // 位置：默认右下角，拖动后记住。
  const place = (left: number, top: number) => {
    const width = 56
    shell.style.left = Math.min(Math.max(8, left), window.innerWidth - width - 8) + 'px'
    shell.style.top = Math.min(Math.max(8, top), window.innerHeight - width - 8) + 'px'
    shell.classList.toggle('drop-up', parseFloat(shell.style.top) < 360)
    shell.classList.toggle('tip-right', parseFloat(shell.style.left) < 260)
  }
  const saved = localStorage.getItem(positionKey)
  if (saved) {
    const [left, top] = saved.split(',').map(Number)
    if (Number.isFinite(left) && Number.isFinite(top)) place(left, top)
  }
  if (!shell.style.left) place(window.innerWidth - 84, window.innerHeight - 150)
  window.addEventListener('resize', () => {
    place(parseFloat(shell.style.left), parseFloat(shell.style.top))
  })

  let drag: { x: number; y: number; left: number; top: number; moved: boolean } | null = null
  let suppress = false
  fab.addEventListener('pointerdown', (event) => {
    drag = {
      x: event.clientX,
      y: event.clientY,
      left: parseFloat(shell.style.left),
      top: parseFloat(shell.style.top),
      moved: false,
    }
    fab.setPointerCapture(event.pointerId)
  })
  fab.addEventListener('pointermove', (event) => {
    if (!drag) return
    const dx = event.clientX - drag.x
    const dy = event.clientY - drag.y
    if (!drag.moved && Math.hypot(dx, dy) < 4) return
    drag.moved = true
    place(drag.left + dx, drag.top + dy)
  })
  fab.addEventListener('pointerup', () => {
    if (drag?.moved) {
      suppress = true
      localStorage.setItem(positionKey, `${parseFloat(shell.style.left)},${parseFloat(shell.style.top)}`)
    }
    drag = null
  })

  let tipTimer = 0
  const hideTip = () => {
    tip.hidden = true
  }
  const showTip = () => {
    if (!panel.hidden || !tip.hidden) return
    tip.hidden = false
    clearTimeout(tipTimer)
    tipTimer = window.setTimeout(hideTip, 9000)
  }

  const toggle = (open: boolean) => {
    panel.hidden = !open
    fab.setAttribute('aria-expanded', String(open))
    hideTip()
    if (open) {
      field.focus()
      log.scrollTop = log.scrollHeight
    }
  }
  fab.addEventListener('click', () => {
    if (suppress) {
      suppress = false
      return
    }
    toggle(panel.hidden)
  })
  tip.addEventListener('click', () => toggle(true))
  close.addEventListener('click', () => toggle(false))
  window.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !panel.hidden) toggle(false)
  })
  reset.addEventListener('click', () => {
    dropSession()
    entries = []
    localStorage.removeItem(logKey)
    log.replaceChildren(hint)
    field.focus()
  })

  // 进入页面后自动介绍一次，此后每五分钟在未展开时提醒。
  window.setTimeout(showTip, 4000)
  window.setInterval(() => {
    if (panel.hidden) showTip()
  }, 300000)

  const append = (className: string, text = '') => {
    const item = node('div', className, text)
    log.append(item)
    log.scrollTop = log.scrollHeight
    return item
  }

  const stream = async (message: string, answer: HTMLElement) => {
    const body: Record<string, unknown> = { message }
    const session = cookie(sessionCookie)
    if (session) body.session_id = session
    // 服务端会话过期或重启后，用本地记录恢复上文。
    const history = entries
      .slice(0, -1)
      .slice(-20)
      .map((entry) => ({ role: entry.role, content: entry.text }))
    if (history.length) body.history = history
    const response = await fetch('/api/v1/assistant/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(body),
    })
    if (!response.ok) {
      const payload = (await response.json().catch(() => ({}))) as { message?: string }
      if (response.status === 503)
        throw Error('助手未配置或上游不可用，请检查 config.yaml 的 assistant.api_key')
      throw Error(payload.message || 'HTTP ' + response.status)
    }
    const reader = response.body!.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let text = ''
    let result: { text: string; blocked?: boolean } | null = null
    const handle = (frame: Frame) => {
      if (frame.type === 'delta') {
        text += frame.text ?? ''
        answer.textContent = text
      } else if (frame.type === 'replace') {
        text = frame.text ?? ''
        answer.textContent = text
      } else if (frame.type === 'done') {
        if (frame.session_id) keepSession(frame.session_id)
        text = frame.reply || text
        result = { text: text || '（空回答）', blocked: Boolean(frame.blocked) }
        answer.className = frame.blocked ? 'asst-ai asst-blocked' : 'asst-ai'
        answer.replaceChildren(blocks(result.text))
      } else if (frame.type === 'error') {
        answer.className = 'asst-meta asst-error'
        answer.textContent = '出错：' + (frame.message || '上游服务异常')
      }
      log.scrollTop = log.scrollHeight
    }
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let split = buffer.indexOf('\n\n')
      while (split >= 0) {
        const frame = buffer.slice(0, split).trim()
        buffer = buffer.slice(split + 2)
        if (frame.startsWith('data:')) {
          try {
            handle(JSON.parse(frame.slice(5).trim()) as Frame)
          } catch {
            // 忽略无法解析的帧
          }
        }
        split = buffer.indexOf('\n\n')
      }
    }
    if (!result) {
      text = text || '（无回答）'
      answer.textContent = text
      result = { text }
    }
    return result
  }

  let busy = false
  form.addEventListener('submit', async (event) => {
    event.preventDefault()
    const message = field.value.trim()
    if (!message || busy) return
    busy = true
    send.disabled = true
    field.value = ''
    hint.remove()
    entries.push({ role: 'user', text: message })
    persist()
    append('asst-me', message)
    const answer = append('asst-ai', '正在查询…')
    try {
      const result = await stream(message, answer)
      entries.push({ role: 'assistant', text: result.text, blocked: result.blocked })
      persist()
    } catch (error) {
      answer.className = 'asst-meta asst-error'
      answer.textContent = '出错：' + (error as Error).message
    } finally {
      busy = false
      send.disabled = false
      log.scrollTop = log.scrollHeight
    }
  })
}
