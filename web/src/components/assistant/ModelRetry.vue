<script setup lang="ts">
import { ref, watch } from 'vue'
import { useIntervalFn } from '@vueuse/core'
import type { RetryInfo } from '../../data/assistant'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps<{ state: RetryInfo }>()
const seconds = ref(0)
let deadline = 0
const { pause, resume } = useIntervalFn(
  () => {
    seconds.value = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
    if (!seconds.value) pause()
  },
  250,
  { immediate: false },
)
watch(
  () => props.state,
  (state) => {
    seconds.value = state.delay_seconds
    deadline = Date.now() + state.delay_seconds * 1000
    resume()
  },
  { immediate: true },
)
</script>
<template>
  <div class="model-retry asst-wait" role="status">
    <AppIcon name="refresh" />
    <span>{{ seconds ? '等待重试' : '正在重连' }} {{ state.attempt }}/{{ state.max_retries }}</span>
    <time v-if="seconds" aria-live="off">{{ seconds }} 秒</time>
  </div>
</template>
