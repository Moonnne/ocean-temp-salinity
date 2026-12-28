<script setup lang="ts">
import { useAssistant } from '../../stores/assistant'
import { ref, watch } from 'vue'
import AssistantMessage from './AssistantMessage.vue'

const chat = useAssistant()
const props = defineProps<{ visible: boolean }>()
const log = ref<HTMLElement>()
defineExpose({ follow })
function follow(force = false) {
  const box = log.value
  if (box && (force || box.scrollHeight - box.scrollTop - box.clientHeight < 80))
    box.scrollTop = box.scrollHeight
}
watch(
  () => [props.visible, chat.ready, chat.history, chat.current.id],
  () => {
    if (props.visible && chat.ready && !chat.history) {
      follow(true)
    }
  },
  { flush: 'post', immediate: true },
)
watch(
  () => chat.messages,
  () => follow(),
  { flush: 'post' },
)
</script>
<template>
  <div ref="log" role="log" class="assistant-log" :hidden="!!chat.history" :key="chat.current.id">
    <p v-if="!chat.messages.length" class="assistant-hint">
      可以问：南海的水温怎么样、某个格点的表层盐度、现在有哪些预报来源。
    </p>
    <template v-for="row in chat.messages" :key="row.id">
      <div v-if="row.entry.role === 'user'" class="asst-me">{{ row.entry.text }}</div>
      <AssistantMessage
        v-else
        :entry="row.entry"
        :streaming="row.streaming"
        :error="row.error"
        @progress="follow()"
      />
    </template>
  </div>
</template>
