import { computed, ref, onMounted } from 'vue'
import { useControls } from '../stores/controls'
import { useWindowSize, useLocalStorage, useElementSize } from '@vueuse/core'

// Preserve the original left,top setting and clamp again on resize.
export function useAssistantPosition() {
  const { width, height } = useWindowSize()
  const controls = useControls()
  const dock = ref<HTMLElement>()
  onMounted(() => {
    dock.value = document.getElementById('dock') ?? undefined
  })
  const { height: dockHeight } = useElementSize(dock, { width: 0, height: 92 }, { box: 'border-box' })
  const position = useLocalStorage('ots-assistant-position', '')
  const coords = computed(() => {
    const values = position.value.split(',').map(Number)
    const [left, top] =
      values.length === 2 && values.every(Number.isFinite)
        ? values
        : [width.value - 176, height.value - (controls.dockClosed ? 0 : dockHeight.value) - 106]
    return {
      x: Math.max(8, Math.min(left, width.value - 64)),
      y: Math.max(8, Math.min(top, height.value - 64)),
    }
  })
  const draft = ref<{ x: number; y: number }>()
  const point = computed(() => draft.value ?? coords.value)
  const below = computed(() => point.value.y < height.value / 2 - 28)
  const style = computed(() => {
    const { x, y } = point.value
    const w = Math.min(386, width.value - 28)
    const h = Math.min(510, height.value * 0.62, below.value ? height.value - y - 74 : y - 18)
    return {
      width: w + 'px',
      height: Math.max(0, h) + 'px',
      right: 'auto',
      left: Math.max(12 - x, Math.min(62 - w, width.value - 12 - x)) + 'px',
    }
  })
  let start: { x: number; y: number; id: number } | undefined
  let moved = false
  function down(e: PointerEvent) {
    if (!e.isPrimary || e.button !== 0) return
    moved = false
    start = { x: e.clientX, y: e.clientY, id: e.pointerId }
    ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  }
  function move(e: PointerEvent) {
    if (!start || start.id !== e.pointerId) return
    const dx = e.clientX - start.x,
      dy = e.clientY - start.y
    if (!moved && Math.hypot(dx, dy) < 4) return
    moved = true
    draft.value = {
      x: Math.max(8, Math.min(coords.value.x + dx, width.value - 64)),
      y: Math.max(8, Math.min(coords.value.y + dy, height.value - 64)),
    }
  }
  function up(e: PointerEvent) {
    if (e.pointerId !== start?.id) return
    if (draft.value) position.value = draft.value.x + ',' + draft.value.y
    draft.value = undefined
    start = undefined
  }
  return { point, below, style, down, move, up, wasDrag: () => moved }
}
