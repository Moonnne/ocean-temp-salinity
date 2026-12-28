<script setup lang="ts">
import { useAssistant } from '../../stores/assistant'
import { ref, watch } from 'vue'
import AssistantWelcome from './AssistantWelcome.vue'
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
  () => [chat.ready, chat.history, chat.current.id],
  () => {
    if (props.visible && chat.ready && !chat.history) {
      if (chat.messages.length) follow(true)
      else if (log.value) log.value.scrollTop = 0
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
    <AssistantWelcome v-if="!chat.messages.length && chat.ready" />
    <template v-for="row in chat.messages" :key="row.id">
      <div v-if="row.entry.role === 'user'" class="asst-me" role="group" aria-label="你">
        {{ row.entry.text }}
      </div>
      <AssistantMessage
        v-else
        :entry="row.entry"
        :streaming="row.streaming"
        :error="row.error"
        :retry="row.streaming ? chat.retry : undefined"
        @progress="follow()"
      />
    </template>
  </div>
</template>
