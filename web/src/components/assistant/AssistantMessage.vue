<script lang="ts">
import { defineAsyncComponent } from 'vue'
const SeriesCard = defineAsyncComponent(() => import('./SeriesCard.vue'))
</script>
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { useIntersectionObserver } from '@vueuse/core'
import 'katex/dist/katex.min.css'
import ModelRetry from './ModelRetry.vue'
import type { Entry, RetryInfo } from '../../data/assistant'
import { renderMarkdown } from '../../data/markdown'
import { typewriter } from '../../ui/assistantActivity'
import AppIcon from '../common/AppIcon.vue'
import ToolActivity from './ToolActivity.vue'

const article = ref<HTMLElement>()
const props = defineProps<{
  entry: Entry
  messageId: number
  streaming: boolean
  error?: string
  retry?: RetryInfo
}>()
const emit = defineEmits<{ progress: [] }>()
const text = ref<HTMLElement>()
const typing = ref(props.streaming)
const html = computed(() => renderMarkdown(props.entry.text, String(props.messageId)))
const seen = ref(false)
watch(
  () => props.entry.attachments?.length,
  (count, _, cleanup) => {
    if (!count || seen.value) return
    const { stop } = useIntersectionObserver(article, ([entry]) => {
      if (entry?.isIntersecting) {
        seen.value = true
        stop()
      }
    })
    cleanup(stop)
  },
  { immediate: true },
)
const clock = ref(0)
const start = performance.now()
let timer: number | undefined
watch(
  () => props.streaming && !props.error,
  (active) => {
    clearInterval(timer)
    if (active)
      timer = window.setInterval(() => {
        clock.value = Math.floor((performance.now() - start) / 1000)
      }, 1000)
  },
  { immediate: true },
)
onBeforeUnmount(() => clearInterval(timer))
const elapsed = computed(() =>
  props.entry.duration != null ? Math.max(1, Math.round(props.entry.duration / 1000)) : clock.value,
)
const label = computed(
  () => (elapsed.value >= 60 ? Math.floor(elapsed.value / 60) + '分 ' : '') + (elapsed.value % 60) + '秒',
)
const controller = new AbortController()
onBeforeUnmount(() => controller.abort())
onMounted(() => {
  if (!typing.value || !text.value) return
  const writer = typewriter(text.value, () => emit('progress'), controller.signal)
  watch(
    () => [props.entry.text, props.streaming, props.error],
    async () => {
      if (props.error) {
        controller.abort()
        return
      }
      if (props.streaming) {
        if (props.entry.text) writer.update(props.entry.text)
        return
      }
      await writer.complete(props.entry.text)
      typing.value = false
    },
    { immediate: true },
  )
})
watch(typing, () => emit('progress'), { flush: 'post' })
</script>
<template>
  <div ref="article" class="asst-turn" role="group" aria-label="智能助手">
    <ToolActivity
      v-if="entry.tools?.length"
      :steps="entry.tools"
      :elapsed="label"
      :running-turn="streaming && !error"
    />
    <div
      v-if="typing && !entry.text && !retry && !error && !entry.tools?.some((s) => s.ok === undefined)"
      class="asst-wait"
      role="status"
    >
      <AppIcon name="spark" /> {{ entry.tools?.length ? '整理回答' : '正在思考'
      }}<time v-if="elapsed && !entry.tools?.length">{{ label }}</time>
    </div>
    <div v-if="error" class="asst-error" role="alert">
      <AppIcon name="info" /><span>{{ error }}</span>
    </div>
    <div v-else-if="typing" v-show="!!entry.text" ref="text" class="asst-ai asst-typing"></div>
    <div v-else class="asst-ai" :class="{ 'asst-blocked': entry.blocked }" v-html="html"></div>
    <template v-if="seen && !typing && !error">
      <template v-for="item in entry.attachments" :key="item.id"
        ><SeriesCard v-if="item.type === 'series_card'" :card="item"
      /></template>
    </template>
    <ModelRetry v-if="retry && !error" :state="retry" />
  </div>
</template>
