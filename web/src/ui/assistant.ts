import { computed, ref, nextTick, watch } from 'vue'
import { defineStore } from 'pinia'
import { useLocalStorage, useWindowSize } from '@vueuse/core'

export const useSidebar = defineStore('sidebar', () => {
  const { width } = useWindowSize()
  const open = ref(false)
  const side = useLocalStorage<'left' | 'right'>('ots-sidebar-side', 'right')
  const preferred = useLocalStorage('ots-sidebar-width', 360)
  const drawer = computed(() => width.value < 940)
  const max = computed(() => Math.max(300, Math.min(520, width.value - 640)))
  const size = computed(() =>
    Math.min(max.value, Math.max(300, Number.isFinite(preferred.value) ? preferred.value : 360)),
  )
  function flip() {
    side.value = side.value === 'left' ? 'right' : 'left'
  }
  function resize(value: number) {
    preferred.value = Math.round(Math.min(max.value, Math.max(300, value)))
  }
  function close() {
    open.value = false
  }
  watch(open, async (show) => {
    if (!show) {
      await nextTick()
      document.getElementById('assistantToggle')?.focus({ preventScroll: true })
    }
  })
  return { open, drawer, side, max, size, flip, resize, close }
})
