<script setup lang="ts">
import AssistantScroll from './AssistantScroll.vue'
import AppIcon from '../common/AppIcon.vue'
import { useAssistant } from '../../stores/assistant'
import { ref } from 'vue'
import {
  AlertDialogRoot,
  AlertDialogPortal,
  AlertDialogOverlay,
  AlertDialogContent,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogCancel,
} from 'reka-ui'

const chat = useAssistant()

const selected = ref('')
function remove() {
  if (selected.value) void chat.remove(selected.value)
  selected.value = ''
}
</script>
<template>
  <AssistantScroll v-if="chat.history"
    ><div class="asst-history">
      <p v-if="!chat.history.length" class="assistant-hint">暂无历史对话</p>
      <div v-for="item in chat.history" :key="item.id" class="asst-history-row">
        <button
          class="asst-open-thread"
          :class="{ selected: chat.current.id === item.id }"
          :title="item.title"
          @click="chat.select(item.id)"
        >
          <span>{{ item.title }}</span
          ><time>{{ new Date(item.updated).toLocaleString('zh-CN', { hour12: false }) }}</time>
        </button>
        <button
          class="asst-delete"
          :aria-label="'删除' + item.title"
          title="删除对话"
          @click="selected = item.id"
        >
          <AppIcon name="trash" />
        </button>
      </div>
    </div> </AssistantScroll
  ><AlertDialogRoot :open="!!selected" @update:open="!$event && (selected = '')">
    <AlertDialogPortal>
      <AlertDialogOverlay class="history-shade" />
      <AlertDialogContent class="history-confirm" @escape-key-down="$event.stopPropagation()">
        <AlertDialogTitle>删除这段对话？</AlertDialogTitle>
        <AlertDialogDescription>对话和工具记录将一起删除。</AlertDialogDescription>
        <div>
          <AlertDialogCancel>取消</AlertDialogCancel><button type="button" @click="remove">删除</button>
        </div>
      </AlertDialogContent>
    </AlertDialogPortal>
  </AlertDialogRoot>
</template>
<style scoped>
.history-shade {
  position: fixed;
  inset: 0;
  z-index: 40;
  background: #030b1b55;
}
.history-confirm {
  position: fixed;
  z-index: 41;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: min(330px, calc(100vw - 24px));
  padding: 20px;
  border: var(--stroke);
  background: var(--chrome);
  border-radius: var(--panel);
  color: var(--text-1);
}
.history-confirm h2 {
  font-size: var(--lg);
  margin: 0;
}
.history-confirm p {
  color: var(--text-2);
}
.history-confirm div {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.history-confirm button {
  padding: 8px 16px;
  border-radius: var(--control);
  background: var(--accent-soft);
}
.history-confirm button:last-child {
  color: var(--danger);
}
</style>
