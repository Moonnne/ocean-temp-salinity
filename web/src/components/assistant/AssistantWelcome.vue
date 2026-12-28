<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import { useAssistant } from '../../stores/assistant'
const chat = useAssistant()
const prompts = [
  ['layers', '目前有哪些温盐数据？'],
  ['temp', '南海 115°E、15°N 近一周的表层水温如何变化？'],
  ['drop', '有哪些可用的盐度预报？'],
] as const
</script>
<template>
  <section class="welcome" aria-label="新对话">
    <AppIcon class="welcome-mark" name="spark" />
    <h2>你好，想了解哪片海域？</h2>
    <button
      v-for="[icon, question] in prompts"
      :key="question"
      :disabled="chat.pending || !chat.ready"
      @click="chat.submit(question)"
    >
      <AppIcon :name="icon" /><span>{{ question }}</span
      ><AppIcon name="right" />
    </button>
  </section>
</template>
<style scoped>
.assistant-log .welcome {
  width: 100%;
  max-width: 380px;
  margin: auto;
  padding-block: 14px;
  display: grid;
  gap: 10px;
}
.welcome-mark {
  justify-self: center;
  color: var(--accent);
}
.welcome-mark :deep(svg) {
  width: 42px;
  height: 42px;
  stroke-width: 1.6;
}
.welcome h2 {
  font-size: 18px;
  font-weight: 600;
  line-height: 1.45;
  text-align: center;
  margin: 5px 0 14px;
}
.welcome button {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  padding: 14px;
  min-height: 52px;
  color: var(--text-1);
  font-size: 14px;
  text-align: left;
  line-height: 1.55;
  white-space: normal;
  border: var(--stroke);
  border-radius: calc(var(--control) + 4px);
  background: color-mix(in srgb, var(--surface) 74%, transparent);
  transition:
    background 140ms,
    border-color 140ms;
}
.welcome button i {
  color: var(--accent);
}
.welcome button i:last-child {
  color: var(--text-2);
}
.welcome button:hover,
.welcome button:focus-visible {
  border-color: var(--focus-ring);
  background: var(--accent-soft);
}
</style>
