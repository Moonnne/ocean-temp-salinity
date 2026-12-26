import '../styles/assistant.css'

import { ask, clearSession, type Entry, type ToolStep } from '../data/assistant'
import { Conversations, newConversation, type Conversation } from '../data/conversations'
import { activity, typewriter } from './assistantActivity'

function storage<T>(action: () => T) {
  try {
    return action()
  } catch {
    // Browser storage may be disabled. Keep the current session usable.
    return undefined
  }
}

const positionKey = 'ots-assistant-position'
const intro = '我是智能 AI 助手，可以帮你查平台上的温度、盐度、预报和数据集。'
const placeholder = '问点数据相关的问题…'

function node<K extends keyof HTMLElementTagNameMap>(tag: K, className = '', text = '') {
  const item = document.createElement(tag)
  if (className) item.className = className
  if (text) item.textContent = text
  return item
}

// 行内标记：加粗、行内代码、斜体，全部按文本节点插入，模型输出不会变成标签。
function inline(text: string) {
  const fragment = document.createDocumentFragment()
  let index = 0
  for (const match of text.matchAll(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g)) {
    if (match.index > index) fragment.append(text.slice(index, match.index))
    const token = match[0]
    const item = token.startsWith('**')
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

const cells = (row: string) =>
  row
    .replace(/^\||\|$/g, '')
    .split('|')
    .map((cell) => cell.trim())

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
  const history = node('button', 'assistant-history', '历史')
  history.title = '会话历史'
  const create = node('button', 'assistant-new', '＋')
  create.title = '新建对话'
  create.setAttribute('aria-label', create.title)
  const close = node('button', 'assistant-close', '×')
  close.type = 'button'
  close.setAttribute('aria-label', '收起')
  head.append(node('strong', '', '智能 AI 助手'), history, create, close)

  const log = node('div', 'assistant-log')
  log.setAttribute('role', 'log')
  const hint = node(
    'p',
    'assistant-hint',
    '可以问：南海的水温怎么样、某个格点的表层盐度、现在有哪些预报来源。',
  )
  const list = node('div', 'asst-history')
  list.hidden = true
  const notice = node('div', 'asst-notice')
  notice.setAttribute('role', 'status')
  const archive = new Conversations()
  let current = newConversation()
  let pending: AbortController | undefined
  let navigating = 0

  function show(entry: Entry) {
    if (entry.role === 'user') {
      log.append(node('div', 'asst-me', entry.text))
      return
    }
    const turn = node('div', 'asst-turn')
    if (entry.tools?.length) {
      const chain = activity()
      entry.tools.forEach(chain.update)
      turn.append(chain.root)
    }
    const bubble = node('div', entry.blocked ? 'asst-ai asst-blocked' : 'asst-ai')
    bubble.append(blocks(entry.text))
    turn.append(bubble)
    log.append(turn)
  }
  function render() {
    log.replaceChildren()
    if (!current.entries.length) log.append(hint)
    else current.entries.forEach(show)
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

  panel.append(head, notice, list, log, form)
  shell.append(tip, panel, fab)
  document.body.append(shell)

  // 位置：默认右下角，拖动后记住。
  const place = (left: number, top: number) => {
    const width = 56
    shell.style.left = Math.min(Math.max(8, left), window.innerWidth - width - 8) + 'px'
    shell.style.top = Math.min(Math.max(8, top), window.innerHeight - width - 8) + 'px'
    const x = parseFloat(shell.style.left)
    const y = parseFloat(shell.style.top)
    const panelWidth = Math.min(386, window.innerWidth - 28)
    const below = y < window.innerHeight / 2 - 28
    const height = Math.min(510, window.innerHeight * 0.62, below ? window.innerHeight - y - 74 : y - 18)
    panel.style.width = panelWidth + 'px'
    panel.style.height = Math.max(0, height) + 'px'
    panel.style.right = 'auto'
    panel.style.left =
      Math.max(12 - x, Math.min(62 - panelWidth, window.innerWidth - 12 - x - panelWidth)) + 'px'
    shell.classList.toggle('drop-up', below)
    shell.classList.toggle('tip-right', parseFloat(shell.style.left) < 260)
  }
  const saved = storage(() => localStorage.getItem(positionKey))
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
      const position = [parseFloat(shell.style.left), parseFloat(shell.style.top)].join(',')
      storage(() => localStorage.setItem(positionKey, position))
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
  function historyMode(open: boolean) {
    list.hidden = !open
    log.hidden = form.hidden = open
    history.textContent = open ? '返回' : '历史'
    history.setAttribute('aria-expanded', String(open))
    if (!open) field.focus()
  }

  function activate(thread: Conversation) {
    navigating++
    pending?.abort()
    pending = undefined
    current = thread
    archive.select(thread.id)
    send.disabled = false
    field.value = ''
    historyMode(false)
    render()
  }

  async function showHistory() {
    const revision = ++navigating
    historyMode(true)
    list.replaceChildren()
    try {
      const items = await archive.list()
      if (revision !== navigating) return
      if (!items.length) list.append(node('p', 'assistant-hint', '暂无历史对话'))
      for (const item of items) {
        const row = node('div', 'asst-history-row')
        const open = node('button', 'asst-open-thread')
        open.classList.toggle('selected', item.id === current.id)
        open.append(
          node('span', '', item.title),
          node('time', '', new Date(item.updated).toLocaleString('zh-CN', { hour12: false })),
        )
        open.title = item.title
        open.onclick = async () => {
          if (item.id === current.id) {
            historyMode(false)
            return
          }
          try {
            const thread = await archive.get(item.id)
            if (revision === navigating) activate(thread ?? newConversation())
          } catch {
            notice.textContent = '无法读取会话'
          }
        }
        const remove = node('button', 'asst-delete', '删除')
        remove.setAttribute('aria-label', '删除会话 ' + item.title)
        remove.onclick = async () => {
          if (!confirm('删除这段对话和工具记录？')) return
          remove.disabled = true
          if (item.id === current.id) pending?.abort()
          try {
            await archive.remove(item.id)
            if (current.id === item.id) activate(newConversation())
            if (!list.hidden) await showHistory()
            await clearSession(item.id).catch(() => {
              notice.textContent = '本地已删除，服务端暂时无法连接，记忆将自动过期'
            })
          } catch {
            remove.disabled = false
            notice.textContent = '删除失败，请重试'
          }
        }
        row.append(open, remove)
        list.append(row)
      }
    } catch {
      notice.textContent = '无法读取会话历史'
    }
  }

  history.onclick = () => {
    if (list.hidden) void showHistory()
    else {
      navigating++
      historyMode(false)
    }
  }
  create.onclick = () => activate(newConversation())
  field.disabled = history.disabled = create.disabled = send.disabled = true
  async function restore() {
    try {
      await archive.open()
      current = await archive.current()
    } catch {
      notice.textContent = archive.persistent ? '无法恢复旧记录' : '浏览器存储不可用，本次对话仅在内存保存'
    } finally {
      field.disabled = history.disabled = create.disabled = send.disabled = false
      render()
    }
  }
  void restore()

  window.setTimeout(showTip, 4000)
  window.setInterval(() => {
    if (panel.hidden) showTip()
  }, 300000)

  form.addEventListener('submit', async (event) => {
    event.preventDefault()
    const message = field.value.trim()
    if (!message || pending) return
    const request = new AbortController()
    pending = request
    const thread = current
    send.disabled = true
    field.value = ''
    hint.remove()
    const turn = node('div', 'asst-turn')
    const answer = node('div', 'asst-ai', '正在查询…')
    const chain = activity()
    chain.root.hidden = true
    turn.append(chain.root, answer)
    log.append(node('div', 'asst-me', message), turn)
    log.scrollTop = log.scrollHeight
    const follow = () => {
      if (log.scrollHeight - log.scrollTop - log.clientHeight < 80) log.scrollTop = log.scrollHeight
    }
    const writer = typewriter(answer, follow, request.signal)
    let executing: ToolStep | undefined
    try {
      const result = await ask(message, thread.entries, thread.id, request.signal, writer.update, (step) => {
        if (request.signal.aborted) return
        chain.root.hidden = false
        chain.update(step)
        executing = step.ok === undefined ? step : undefined
        follow()
      })
      if (request.signal.aborted) return
      thread.entries.push(
        { role: 'user', text: message },
        { role: 'assistant', text: result.text, blocked: result.blocked, tools: result.tools },
      )
      const save = archive.save(thread).catch(() => {
        notice.textContent = '无法保存历史，请检查浏览器可用空间'
      })
      archive.select(thread.id)
      await Promise.all([save, writer.complete(result.text)])
      if (request.signal.aborted) return
      answer.className = result.blocked ? 'asst-ai asst-blocked' : 'asst-ai'
      answer.replaceChildren(blocks(result.text))
      while (log.childElementCount > 60) log.firstElementChild?.remove()
      follow()
    } catch (error) {
      if (request.signal.aborted) return
      if (executing) chain.update({ ...executing, ok: false, summary: '请求中断' })
      answer.className = 'asst-meta asst-error'
      answer.textContent = '出错：' + (error as Error).message
    } finally {
      writer.stop()
      if (pending === request) {
        pending = undefined
        send.disabled = false
      }
    }
  })
}
