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
  <div class="model-retry" role="status">
    <AppIcon name="refresh" />
    <span>{{ seconds ? '等待重试' : '正在重连' }} {{ state.attempt }}/{{ state.max_retries }}</span>
    <time v-if="seconds" aria-live="off">{{ seconds }} 秒</time>
  </div>
</template>
<style scoped>
.model-retry {
  display: flex;
  align-items: center;
  align-self: flex-start;
  gap: 8px;
  padding: 8px 12px;
  color: var(--control-text);
  font-size: 13px;
  border: 1px solid var(--bubble-line);
  border-radius: var(--control);
  background: var(--bubble-fill);
}
.model-retry i,
time {
  color: var(--accent);
}
@media (prefers-reduced-motion: no-preference) {
  .model-retry i {
    animation: asstSpin 1.6s linear infinite;
  }
}
</style>
