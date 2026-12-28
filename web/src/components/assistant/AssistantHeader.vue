<script setup lang="ts">
import { useAssistant } from '../../stores/assistant'
const chat = useAssistant()
defineEmits<{ close: [] }>()
</script>
<template>
  <header>
    <strong>智能 AI 助手</strong>
    <button
      class="assistant-history"
      :disabled="!chat.ready"
      :aria-expanded="!!chat.history"
      title="会话历史"
      @click="chat.history ? chat.back() : chat.list()"
    >
      {{ chat.history ? '返回' : '历史' }}
    </button>
    <button
      class="assistant-new"
      :disabled="!chat.ready"
      title="新建对话"
      aria-label="新建对话"
      @click="chat.select()"
    >
      ＋
    </button>
    <button class="assistant-close" aria-label="收起" @click="$emit('close')">×</button>
  </header>
</template>
