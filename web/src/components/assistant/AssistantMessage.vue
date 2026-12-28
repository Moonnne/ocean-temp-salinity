<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import ModelRetry from './ModelRetry.vue'
import type { Entry, RetryInfo } from '../../data/assistant'
import { renderMarkdown } from '../../data/markdown'
import { typewriter } from '../../ui/assistantActivity'
import AppIcon from '../common/AppIcon.vue'
import ToolActivity from './ToolActivity.vue'

const props = defineProps<{ entry: Entry; streaming: boolean; error?: string; retry?: RetryInfo }>()
const emit = defineEmits<{ progress: [] }>()
const text = ref<HTMLElement>()
const typing = ref(props.streaming)
const html = computed(() => renderMarkdown(props.entry.text))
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
  <div class="asst-turn" role="group" aria-label="智能助手">
    <ToolActivity v-if="entry.tools?.length" :steps="entry.tools" />
    <div v-if="error" class="asst-error" role="alert">
      <AppIcon name="info" /><span>{{ error }}</span>
    </div>
    <div v-else-if="typing" v-show="!retry || entry.text" ref="text" class="asst-ai asst-typing">
      正在查询…
    </div>
    <div v-else class="asst-ai" :class="{ 'asst-blocked': entry.blocked }" v-html="html"></div>
    <ModelRetry v-if="retry && !error" :state="retry" />
  </div>
</template>
