<script setup lang="ts">
import { useAssistant } from '../../stores/assistant'
import { ref, watch, nextTick } from 'vue'

const chat = useAssistant()
const props = defineProps<{ visible: boolean }>()
const emit = defineEmits<{ sent: [] }>()
const field = ref<HTMLInputElement>()
const message = ref('')
watch(
  () => [props.visible, chat.ready, chat.history, chat.current.id],
  () => {
    if (props.visible && chat.ready && !chat.history) field.value?.focus()
  },
  { flush: 'post', immediate: true },
)
watch(
  () => chat.current.id,
  () => {
    message.value = ''
  },
)
function submit() {
  if (chat.pending || !message.value.trim() || !chat.ready) return
  void chat.submit(message.value)
  message.value = ''
  void nextTick(() => emit('sent'))
}
</script>
<template>
  <form class="assistant-form" :hidden="!!chat.history" @submit.prevent="submit">
    <input
      ref="field"
      v-model="message"
      :disabled="!chat.ready"
      maxlength="4000"
      placeholder="问点数据相关的问题…"
      aria-label="消息"
      autocomplete="off"
    />
    <button type="submit" :disabled="!chat.ready || chat.pending">发送</button>
  </form>
</template>
