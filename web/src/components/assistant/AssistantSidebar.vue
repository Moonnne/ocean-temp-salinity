<script setup lang="ts">
import { ref, watch, shallowRef } from 'vue'
import { useEventListener } from '@vueuse/core'
import { useSidebar } from '../../ui/assistant'
import '../../styles/assistant.css'
import AppIcon from '../common/AppIcon.vue'
const AssistantPanel = shallowRef<(typeof import('./AssistantPanel.vue'))['default']>()
const failed = ref(false)
let pending = false
async function loadPanel() {
  if (pending || AssistantPanel.value) return
  pending = true
  failed.value = false
  try {
    AssistantPanel.value = (await import('./AssistantPanel.vue')).default
  } catch {
    failed.value = true
  } finally {
    pending = false
  }
}
const sidebar = useSidebar()
const area = ref<HTMLElement>()
function keyboard() {
  const view = window.visualViewport
  if (!area.value || !view) return
  const mobile = sidebar.drawer && view.scale === 1
  area.value.style.setProperty('--keyboard-height', mobile ? view.height + 'px' : '100dvh')
  area.value.style.setProperty('--keyboard-top', mobile ? view.offsetTop + 'px' : '0px')
}
useEventListener(window.visualViewport, 'resize', keyboard)
useEventListener(window.visualViewport, 'scroll', keyboard)
watch(() => [sidebar.drawer, sidebar.open], keyboard, { flush: 'post' })
const offset = ref(0)
let origin = 0
const resizing = ref(false)
watch(
  () => sidebar.open,
  (value) => {
    if (value) void loadPanel()
  },
  { immediate: true },
)
function begin(e: PointerEvent) {
  if (!e.isPrimary || e.button !== 0) return
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  origin = e.clientX
  resizing.value = true
}
function move(e: PointerEvent) {
  if (!resizing.value || !e.isPrimary) return
  const sign = sidebar.side === 'left' ? 1 : -1
  const target = Math.min(sidebar.max, Math.max(300, sidebar.size + sign * (e.clientX - origin)))
  offset.value = sign * (target - sidebar.size)
}
function end(commit: boolean) {
  if (commit && resizing.value)
    sidebar.resize(sidebar.size + (sidebar.side === 'left' ? 1 : -1) * offset.value)
  resizing.value = false
  offset.value = 0
}
function step(delta: number) {
  sidebar.resize(sidebar.size + (sidebar.side === 'left' ? delta : -delta))
}
</script>
<template>
  <Transition name="sidebar">
    <aside
      v-show="sidebar.open"
      id="assistant"
      ref="area"
      :class="{ drawer: sidebar.drawer }"
      :data-side="sidebar.side"
      :style="{ '--sidebar-size': sidebar.size + 'px' }"
      aria-label="智能助手"
      :inert="!sidebar.open"
      @keydown.esc.stop="sidebar.close"
    >
      <div
        v-if="!sidebar.drawer"
        class="splitter"
        :class="{ resizing }"
        tabindex="0"
        role="separator"
        aria-orientation="vertical"
        aria-label="侧栏宽度"
        :aria-valuemin="300"
        :aria-valuemax="sidebar.max"
        :aria-valuenow="sidebar.size"
        :style="{ transform: 'translateX(' + offset + 'px)' }"
        @pointerdown="begin"
        @pointermove="move"
        @pointerup="end(true)"
        @lostpointercapture="end(false)"
        @dblclick="sidebar.resize(360)"
        @keydown.left.prevent="step(-20)"
        @keydown.right.prevent="step(20)"
        @keydown.home.prevent="sidebar.resize(300)"
        @keydown.end.prevent="sidebar.resize(sidebar.max)"
      />
      <AssistantPanel v-if="AssistantPanel" :visible="sidebar.open" @close="sidebar.close" />
      <div v-else class="assistant-loading" role="status">
        <span>{{ failed ? '助手加载失败' : '正在加载助手…' }}</span>
        <button v-if="failed" title="重新加载" @click="loadPanel"><AppIcon name="refresh" /></button>
        <button title="收起助手" @click="sidebar.close"><AppIcon name="close" /></button>
      </div>
    </aside>
  </Transition>
</template>
