<script setup lang="ts">
import { useAssistant } from '../../stores/assistant'
import { useSidebar } from '../../ui/assistant'
import AppIcon from '../common/AppIcon.vue'
const chat = useAssistant(),
  sidebar = useSidebar()
defineEmits<{ close: [] }>()
</script>
<template>
  <header>
    <strong><AppIcon name="spark" />{{ chat.history ? '会话历史' : '智能助手' }}</strong>
    <button
      class="assistant-history"
      :disabled="!chat.ready"
      :aria-expanded="!!chat.history"
      :title="chat.history ? '返回' : '会话历史'"
      @click="chat.history ? chat.back() : chat.list()"
    >
      <AppIcon :name="chat.history ? 'back' : 'history'" />
    </button>
    <button class="assistant-new" :disabled="!chat.ready" title="新建对话" @click="chat.select()">
      <AppIcon name="plus" />
    </button>
    <button
      class="assistant-flip"
      :title="sidebar.side === 'left' ? '移到右侧' : '移到左侧'"
      @click="sidebar.flip"
    >
      <AppIcon :name="sidebar.side === 'left' ? 'rightPanel' : 'leftPanel'" />
    </button>
    <button class="assistant-close" title="收起助手" @click="$emit('close')"><AppIcon name="close" /></button>
  </header>
</template>
