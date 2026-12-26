import type { Entry } from './assistant'

export type Conversation = { id: string; title: string; updated: number; entries: Entry[] }
export type Preview = Omit<Conversation, 'entries'>
const activeKey = 'ots-assistant-active'
const legacyKey = 'ots-assistant-log'
const validId = /^[a-f0-9]{32}$/

export function newConversation(): Conversation {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  const id = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
  return { id, title: '', updated: 0, entries: [] }
}

function transaction<T>(
  db: IDBDatabase,
  stores: string[],
  mode: IDBTransactionMode,
  work: (tx: IDBTransaction) => IDBRequest<T>,
) {
  return new Promise<T>((resolve, reject) => {
    const tx = db.transaction(stores, mode)
    tx.onabort = () => reject(tx.error ?? Error('会话保存失败'))
    const result = work(tx)
    tx.oncomplete = () => resolve(result.result)
  })
}

// Read titles independently. Only the active thread's messages are hydrated.
export class Conversations {
  private db?: IDBDatabase
  private transient = new Map<string, Conversation>()
  get persistent() {
    return Boolean(this.db)
  }

  async open() {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open('ots-assistant', 1)
      req.onupgradeneeded = () => {
        req.result.createObjectStore('titles', { keyPath: 'id' })
        req.result.createObjectStore('threads', { keyPath: 'id' })
      }
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => reject(req.error)
    })
    db.onversionchange = () => {
      db.close()
      this.db = undefined
    }
    this.db = db
    await this.migrate()
  }

  private async migrate() {
    let raw: string | null
    try {
      raw = localStorage.getItem(legacyKey)
    } catch {
      return
    }
    if (raw) {
      const old: unknown = JSON.parse(raw)
      if (!Array.isArray(old)) return
      const entries = old
        .filter((e) => e && typeof e.text === 'string' && ['user', 'assistant'].includes(e.role))
        .slice(-60)
      if (entries.length) {
        const thread = newConversation()
        const id = document.cookie.match(/(?:^|;\s*)ots_assistant_session=([0-9a-f]{32})(?:;|$)/)?.[1]
        if (id && validId.test(id)) thread.id = id
        thread.entries = entries
        thread.title = entries.find((e) => e.role === 'user')?.text.slice(0, 36) || '历史对话'
        await this.save(thread)
        this.select(thread.id)
      }
      localStorage.removeItem(legacyKey)
    }
    document.cookie = 'ots_assistant_session=; path=/; max-age=0; SameSite=Lax'
  }

  select(id: string) {
    try {
      localStorage.setItem(activeKey, id)
    } catch {
      /* private browsing */
    }
  }
  async current() {
    let id: string | null = null
    try {
      id = localStorage.getItem(activeKey)
    } catch {
      /* private browsing */
    }
    if (id && validId.test(id)) return (await this.get(id)) ?? newConversation()
    return newConversation()
  }
  async list(): Promise<Preview[]> {
    const items: Preview[] = this.db
      ? await transaction(this.db, ['titles'], 'readonly', (tx) => tx.objectStore('titles').getAll())
      : Array.from(this.transient.values(), ({ id, updated, title }) => ({ id, updated, title }))
    return items.sort((a, b) => b.updated - a.updated)
  }
  async get(id: string): Promise<Conversation | undefined> {
    return this.db
      ? transaction(this.db, ['threads'], 'readonly', (tx) => tx.objectStore('threads').get(id))
      : this.transient.get(id)
  }
  async save(thread: Conversation) {
    thread.updated = Date.now()
    thread.entries = thread.entries.slice(-60)
    if (!thread.title) thread.title = thread.entries[0]?.text.slice(0, 36) || '新对话'
    if (!this.db) {
      this.transient.delete(thread.id)
      this.transient.set(thread.id, thread)
      if (this.transient.size > 10) this.transient.delete(this.transient.keys().next().value!)
      return
    }
    const { id, title, updated } = thread
    await transaction(this.db, ['titles', 'threads'], 'readwrite', (tx) => {
      tx.objectStore('titles').put({ id, title, updated })
      return tx.objectStore('threads').put(thread)
    })
  }
  async remove(id: string) {
    if (!this.db) {
      this.transient.delete(id)
      return
    }
    await transaction(this.db, ['titles', 'threads'], 'readwrite', (tx) => {
      tx.objectStore('titles').delete(id)
      return tx.objectStore('threads').delete(id)
    })
  }
}
