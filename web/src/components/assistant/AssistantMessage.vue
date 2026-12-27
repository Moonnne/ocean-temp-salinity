<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { Entry } from '../../data/assistant'
import { renderMarkdown } from '../../data/markdown'
import { typewriter } from '../../ui/assistantActivity'
import ToolActivity from './ToolActivity.vue'

const props = defineProps<{ entry: Entry; streaming: boolean; error?: string }>()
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
  <div class="asst-turn">
    <ToolActivity v-if="entry.tools?.length" :steps="entry.tools" />
    <div v-if="error" class="asst-meta asst-error">出错：{{ error }}</div>
    <div v-else-if="typing" ref="text" class="asst-ai asst-typing">正在查询…</div>
    <div v-else class="asst-ai" :class="{ 'asst-blocked': entry.blocked }" v-html="html"></div>
  </div>
</template>
