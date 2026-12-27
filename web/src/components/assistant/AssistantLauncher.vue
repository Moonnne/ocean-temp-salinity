<script setup lang="ts">
import { ref, defineAsyncComponent } from 'vue'
import { onKeyStroke, useIntervalFn, useTimeoutFn } from '@vueuse/core'
import { useAssistantPosition } from '../../ui/assistant'
import '../../styles/assistant.css'

const AssistantPanel = defineAsyncComponent(() => import('./AssistantPanel.vue'))
const opened = ref(false)
const loaded = ref(false)
const tip = ref(false)
const { point, below, style, down, move, up, wasDrag } = useAssistantPosition()
const { start: hide } = useTimeoutFn(
  () => {
    tip.value = false
  },
  9000,
  { immediate: false },
)
function showTip() {
  if (!opened.value) {
    tip.value = true
    hide()
  }
}
useTimeoutFn(showTip, 4000)
useIntervalFn(showTip, 300000)
function toggle() {
  tip.value = false
  loaded.value = true
  opened.value = !opened.value
}
onKeyStroke('Escape', () => {
  opened.value = false
})
</script>
<template>
  <div
    class="assistant"
    :class="{ 'drop-up': below, 'tip-right': point.x < 260 }"
    :style="{ left: point.x + 'px', top: point.y + 'px' }"
  >
    <button v-if="tip" type="button" class="assistant-tip" @click="toggle">
      我是智能 AI 助手，可以帮你查平台上的温度、盐度、预报和数据集。
    </button>
    <Transition name="assistant-fade">
      <AssistantPanel v-if="loaded" v-show="opened" :visible="opened" :style="style" @close="toggle" />
    </Transition>
    <button
      type="button"
      title="智能 AI 助手"
      aria-label="智能 AI 助手"
      class="assistant-fab"
      :aria-expanded="opened"
      @pointerdown="down"
      @pointermove="move"
      @pointerup="up"
      @pointercancel="up"
      @click="(!$event.detail || !wasDrag()) && toggle()"
    >
      <svg
        viewBox="0 0 24 24"
        aria-hidden="true"
        fill="none"
        stroke="currentColor"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
      >
        <path d="M11.4 3.4 13 8.2l4.8 1.6-4.8 1.6-1.6 4.8-1.6-4.8L5 9.8l4.8-1.6Z" />
        <path d="M18.3 14.6l.8 2.1 2.1.8-2.1.8-.8 2.1-.8-2.1-2.1-.8 2.1-.8Z" />
      </svg>
    </button>
  </div>
</template>
