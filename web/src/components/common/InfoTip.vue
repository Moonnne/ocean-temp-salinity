<script setup lang="ts">
import { ref } from 'vue'
import { useTimeoutFn } from '@vueuse/core'
import { PopoverRoot, PopoverAnchor, PopoverContent, PopoverPortal } from 'reka-ui'
import AppIcon from './AppIcon.vue'
defineProps<{ label: string }>()
const open = ref(false),
  pinned = ref(false)
const hide = () => {
  open.value = false
  pinned.value = false
}
const timer = useTimeoutFn(
  () => {
    if (!pinned.value) hide()
  },
  160,
  { immediate: false },
)
function hover(e: PointerEvent) {
  if (e.pointerType === 'mouse') {
    timer.stop()
    open.value = true
  }
}
function toggle() {
  if (pinned.value) hide()
  else {
    pinned.value = true
    open.value = true
  }
}
</script>
<template>
  <PopoverRoot :open="open" @update:open="!$event && hide()">
    <PopoverAnchor as-child>
      <button
        type="button"
        class="info-tip"
        :aria-label="label"
        :aria-expanded="open"
        @pointerenter="hover"
        @pointerleave="timer.start()"
        @keydown.esc.stop="hide"
        @click="toggle"
      >
        <AppIcon name="info" />
      </button>
    </PopoverAnchor>
    <PopoverPortal
      ><PopoverContent
        class="hint-popover"
        :aria-label="label"
        :side-offset="6"
        :collision-padding="10"
        @pointerenter="timer.stop"
        @pointerleave="timer.start()"
        @open-auto-focus.prevent
        @close-auto-focus.prevent
        @escape-key-down="$event.stopPropagation()"
        @interact-outside="($event.target as Element)?.closest?.('.info-tip') && $event.preventDefault()"
        ><slot /></PopoverContent
    ></PopoverPortal>
  </PopoverRoot>
</template>
