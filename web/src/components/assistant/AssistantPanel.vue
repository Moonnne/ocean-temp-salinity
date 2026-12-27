<script setup lang="ts">
import { computed, ref, watch, nextTick, onBeforeUnmount } from 'vue'
import { useAssistant } from '../../stores/assistant'
import { renderMarkdown } from '../../data/markdown'
import { typewriter } from '../../ui/assistantActivity'
import ToolActivity from './ToolActivity.vue'

const props = defineProps<{ visible: boolean }>()
defineEmits<{ close: [] }>()
const chat = useAssistant()
const cache = new WeakMap<object, string>()
const html = computed(() =>
  chat.current.entries.map((entry) => {
    if (entry.role !== 'assistant') return ''
    let output = cache.get(entry)
    if (output === undefined) {
      output = renderMarkdown(entry.text)
      cache.set(entry, output)
    }
    return output
  }),
)
const field = ref<HTMLInputElement>()
const log = ref<HTMLElement>()
const answer = ref<HTMLElement>()
const message = ref('')
function follow(force = false) {
  const box = log.value
  if (box && (force || box.scrollHeight - box.scrollTop - box.clientHeight < 80))
    box.scrollTop = box.scrollHeight
}
watch(
  () => [props.visible, chat.ready, chat.history],
  () => {
    if (props.visible && chat.ready && !chat.history) {
      field.value?.focus()
      follow(true)
    }
  },
  { flush: 'post', immediate: true },
)
watch(
  () => chat.current.id,
  () => {
    message.value = ''
  },
)
watch(
  () => chat.tools,
  () => follow(),
  { flush: 'post' },
)
onBeforeUnmount(() => chat.cancel())
async function remove(id: string) {
  if (confirm('删除这段对话和工具记录？')) await chat.remove(id)
}
async function submit() {
  if (chat.pending || !message.value.trim() || !chat.ready) return
  const prompt = message.value
  message.value = ''
  let writer: ReturnType<typeof typewriter> | undefined
  const done = chat.submit(prompt, (text, final, signal) => {
    if (!answer.value) return
    writer ??= typewriter(answer.value, () => follow(), signal)
    if (final) return writer.complete(text)
    writer.update(text)
  })
  await nextTick()
  follow(true)
  await done
  writer?.stop()
  await nextTick()
  follow()
}
</script>
<template>
  <section class="assistant-panel" aria-label="智能 AI 助手" @keydown.esc.stop="$emit('close')">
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
    <div class="asst-notice" role="status">{{ chat.notice }}</div>
    <div v-if="chat.history" class="asst-history">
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
        <button class="asst-delete" :aria-label="'删除' + item.title" @click="remove(item.id)">删除</button>
      </div>
    </div>
    <div ref="log" role="log" class="assistant-log" :hidden="!!chat.history" :key="chat.current.id">
      <p v-if="!chat.current.entries.length && !chat.question" class="assistant-hint">
        可以问：南海的水温怎么样、某个格点的表层盐度、现在有哪些预报来源。
      </p>
      <template v-for="(entry, i) in chat.current.entries" :key="i">
        <div v-if="entry.role === 'user'" class="asst-me">{{ entry.text }}</div>
        <div v-else class="asst-turn">
          <ToolActivity v-if="entry.tools?.length" :steps="entry.tools" />
          <div class="asst-ai" :class="{ 'asst-blocked': entry.blocked }" v-html="html[i]"></div></div
      ></template>
      <template v-if="chat.question">
        <div class="asst-me">{{ chat.question }}</div>
        <div class="asst-turn">
          <ToolActivity v-if="chat.tools.length" :steps="chat.tools" />
          <div v-if="chat.error" class="asst-meta asst-error">出错：{{ chat.error }}</div>
          <div v-else ref="answer" class="asst-ai asst-typing">正在查询…</div>
        </div></template
      >
    </div>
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
  </section>
</template>
