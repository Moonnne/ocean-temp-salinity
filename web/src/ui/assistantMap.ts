import { ref, shallowRef, watch } from 'vue'
import type { ToolStep } from '../data/assistant'
import { useSidebar } from './assistant'
import { freezeMap, locate, mapKey, displayView } from '../app'
import { mapActions, regionBounds, type Target, type Attachment, type ViewAction } from '../data/attachments'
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
  async function go(id: number, action?: ViewAction) {
    const target = targets.value.get(id)
    if (!target || busy.value) return
    let box =
      target.type === 'focus_region' ? regionBounds(target.region_id) : [...target.center, ...target.center]
    if (target.type === 'pin_point' && target.region_id) {
      const bounds = regionBounds(target.region_id)
      const [west, south, east, north] = bounds
      const [lon, lat] = target.center
      if (
        lat >= south &&
        lat <= north &&
        (west <= east ? lon >= west && lon <= east : lon >= west || lon <= east)
      )
        box = bounds
    }
    const controller = (job = new AbortController())
    busy.value = id
    try {
      if (applied.value === id && undo) {
        if (!(await undo(controller.signal))) {
          if (!controller.signal.aborted) toast('地图正在更新，请稍后重试')
          return
        }
        applied.value = 0
        undo = undefined
        if (sidebar.drawer) sidebar.close()
        return
      }
      const nextUndo = await locate(
        target,
        box,
        AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
        () => sidebar.open,
        action,
      )
      if (controller.signal.aborted) return
      undo = nextUndo
      applied.value = undo ? id : 0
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
        const { target, action, apply } = mapActions(items, steps)
        if (target) targets.value = new Map([...targets.value].slice(-29)).set(id, target)
        if (
          key &&
          key === mapKey() &&
          stamp === epoch &&
          Date.now() - started < 120000 &&
          sidebar.open &&
          !busy.value
        ) {
          if (apply) void go(id, action)
          else if (action) {
            const controller = (job = new AbortController())
            busy.value = id
            void displayView(action, controller.signal)
              .then(() => {
                if (controller.signal.aborted) return
                if (action.view && key !== mapKey()) {
                  applied.value = 0
                  undo = undefined
                }
                if (sidebar.drawer) sidebar.close()
              })
              .catch((err) => {
                if (!controller.signal.aborted) toast((err as Error).message)
              })
              .finally(() => {
                if (job === controller) busy.value = 0
              })
          }
        }
      },
    }
  }
  return { targets, go, applied, busy, begin, stop, reset }
}
