import { ref, shallowRef, watch } from 'vue'
import type { ToolStep } from '../data/assistant'
import { useSidebar } from './assistant'
import { freezeMap, locate, mapKey } from '../app'
import { automatic, regionBounds, type Target, type Attachment } from '../data/attachments'
import { newConversation } from '../data/conversations'
import { toast } from './display'

export function assistantMap() {
  const sidebar = useSidebar()
  const targets = shallowRef(new Map<number, Target>())
  const applied = ref(0),
    busy = ref(0)
  let undo: ((signal: AbortSignal) => Promise<boolean>) | undefined
  let job: AbortController | undefined
  let epoch = 0
  function stop() {
    ++epoch
    job?.abort()
    busy.value = 0
  }
  function reset() {
    stop()
    undo = undefined
    applied.value = 0
    targets.value = new Map()
  }
  watch(() => sidebar.open, stop, { flush: 'sync' })
  async function go(id: number) {
    const target = targets.value.get(id)
    if (!target || busy.value) return
    const box =
      target.type === 'focus_region' ? regionBounds(target.region_id) : [...target.center, ...target.center]
    const controller = (job = new AbortController())
    busy.value = id
    try {
      if (applied.value === id && undo) {
        if (!(await undo(controller.signal))) toast('地图已变化，保留当前视图')
        applied.value = 0
        undo = undefined
        return
      }
      undo = await locate(
        target,
        box,
        AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
        () => sidebar.open,
      )
      applied.value = id
      if (sidebar.drawer) sidebar.close()
    } catch (err) {
      if (!controller.signal.aborted)
        toast((err as Error).name === 'TimeoutError' ? '地图加载超时' : (err as Error).message)
    } finally {
      if (job === controller) busy.value = 0
    }
  }
  function begin(message: string) {
    const key = mapKey(),
      stamp = epoch,
      started = Date.now()
    const context = freezeMap(message, newConversation().id)
    return {
      context,
      finish(id: number, items: Attachment[], steps: ToolStep[]) {
        const auto = automatic(items, steps)
        const target =
          auto ??
          items.find((a): a is Target => a.type === 'focus_region') ??
          items.find((a): a is Target => a.type === 'inspect_point')
        if (!target) return
        targets.value = new Map([...targets.value].slice(-29)).set(id, target)
        if (
          key &&
          key === mapKey() &&
          stamp === epoch &&
          Date.now() - started < 120000 &&
          sidebar.open &&
          auto
        )
          void go(id)
      },
    }
  }
  return { targets, go, applied, busy, begin, stop, reset }
}
