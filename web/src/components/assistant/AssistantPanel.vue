<script setup lang="ts">
import { useAssistant } from '../../stores/assistant'
import { onBeforeUnmount, ref } from 'vue'
import AssistantHeader from './AssistantHeader.vue'
import ConversationHistory from './ConversationHistory.vue'
import ConversationLog from './ConversationLog.vue'
import MessageComposer from './MessageComposer.vue'

const chat = useAssistant()
defineProps<{ visible: boolean }>()
defineEmits<{ close: [] }>()
const log = ref<InstanceType<typeof ConversationLog>>()
onBeforeUnmount(() => chat.cancel())
</script>
<template>
  <section class="assistant-panel" aria-label="智能 AI 助手" @keydown.esc.stop="$emit('close')">
    <AssistantHeader @close="$emit('close')" />
    <div class="asst-notice" role="status">{{ chat.notice }}</div>
    <ConversationHistory />
    <ConversationLog ref="log" :visible="visible" />
    <MessageComposer :visible="visible" @sent="log?.follow(true)" />
  </section>
</template>
