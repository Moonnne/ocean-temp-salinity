<script setup lang="ts">
import AssistantScroll from './AssistantScroll.vue'
import { useAssistant } from '../../stores/assistant'
import { useResizeObserver } from '@vueuse/core'
import { ref, watch } from 'vue'
import AssistantWelcome from './AssistantWelcome.vue'
import AppIcon from '../common/AppIcon.vue'
import { useCatalog } from '../../stores/catalog'
import { selectDataset } from '../../app'
import { styles } from '../../ui/format'
import AssistantMessage from './AssistantMessage.vue'

const chat = useAssistant()
const catalog = useCatalog()
function region(id: number) {
  const target = chat.map.targets.get(id)
  return target?.type === 'focus_region' ? target.region_id : null
}
const props = defineProps<{ visible: boolean }>()
const log = ref<HTMLElement>()
let stick = true
function viewport() {
  return log.value?.closest<HTMLElement>('.chat-scroll-view')
}
function onScroll() {
  const box = viewport()
  if (box?.clientHeight) stick = box.scrollHeight - box.scrollTop - box.clientHeight < 64
}
useResizeObserver(log, () => {
  if (stick) follow(true)
})
defineExpose({ follow })
function follow(force = false) {
  const box = viewport()
  if (box && (force || box.scrollHeight - box.scrollTop - box.clientHeight < 80))
    box.scrollTop = box.scrollHeight
}
watch(
  () => [chat.ready, chat.history, chat.current.id],
  () => {
    if (props.visible && chat.ready && !chat.history) {
      if (chat.messages.length) follow(true)
      else log.value?.closest('.chat-scroll-view')?.scrollTo(0, 0)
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
  <AssistantScroll @scroll.capture="onScroll" v-show="!chat.history" :key="chat.current.id"
    ><div ref="log" role="log" class="assistant-log">
      <AssistantWelcome v-if="!chat.messages.length && chat.ready" />
      <template v-for="row in chat.messages" :key="row.id">
        <div v-if="row.entry.role === 'user'" class="asst-me" role="group" aria-label="你">
          {{ row.entry.text }}
        </div>
        <AssistantMessage
          v-else
          :entry="row.entry"
          :message-id="row.id"
          :streaming="row.streaming"
          :error="row.error"
          :retry="row.streaming ? chat.retry : undefined"
          @progress="follow()"
        />
        <div class="assistant-actions" v-if="chat.map.targets.has(row.id)">
          <button :disabled="!!chat.map.busy" @click="chat.map.go(row.id)">
            <AppIcon :name="row.id === chat.map.applied ? 'reset' : 'place'" />
            {{
              row.id === chat.map.busy
                ? '定位中…'
                : row.id === chat.map.applied
                  ? '撤销定位'
                  : region(row.id)
                    ? '定位' + region(row.id)
                    : '在地图查看'
            }}
          </button>
          <template v-if="region(row.id)">
            <button
              v-for="d in catalog.directory.entries"
              :key="d.dataset_id"
              :title="styles[d.variable]?.label"
              :aria-label="styles[d.variable]?.label"
              @click="selectDataset(d)"
            >
              <AppIcon :name="styles[d.variable]?.icon" />
            </button>
          </template>
        </div>
      </template></div
  ></AssistantScroll>
</template>
