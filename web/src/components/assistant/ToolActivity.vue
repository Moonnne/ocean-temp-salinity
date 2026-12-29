<script setup lang="ts">
import { computed } from 'vue'
import type { ToolStep } from '../../data/assistant'
import { names, fields } from '../../ui/assistantActivity'
const props = defineProps<{ steps: ToolStep[]; elapsed: string; runningTurn: boolean }>()
const running = computed(() => props.steps.find((s) => s.ok === undefined))
const failed = computed(() => props.steps.filter((s) => s.ok === false).length)
const duration = (ms: number) =>
  ms >= 1000 ? (ms / 1000).toFixed(2) + ' s' : ms < 1 ? '<1 ms' : Math.round(ms) + ' ms'
</script>
<template>
  <details class="asst-duration" open>
    <summary>{{ runningTurn ? '已用时' : '用时' }} {{ elapsed }}</summary>
    <details class="asst-activity" :class="{ running: !!running }">
      <summary>
        <template v-if="running">正在{{ names[running.name] ?? '调用工具' }}</template
        ><template v-else
          >已执行 {{ steps.length }} 项操作{{ failed ? ' · ' + failed + ' 项失败' : '' }}</template
        >
      </summary>
      <details
        v-for="step of steps"
        :key="step.call_id"
        :data-state="step.ok === undefined ? 'running' : step.ok ? 'success' : 'failed'"
      >
        <summary>
          <span>{{ names[step.name] ?? '工具调用' }}</span
          ><small>{{ step.ok === undefined ? '执行中' : step.ok ? '完成' : '失败' }}</small>
          <time v-if="step.duration_ms !== undefined">{{ duration(step.duration_ms) }}</time>
        </summary>
        <dl>
          <template v-for="(value, key) in step.arguments" :key="key"
            ><dt>{{ fields[key] ?? key }}</dt>
            <dd>
              {{ typeof value === 'boolean' ? (value ? '是' : '否') : value }}
            </dd></template
          >
          <template v-if="step.summary"
            ><dt>结果</dt>
            <dd>{{ step.summary }}</dd></template
          >
        </dl>
      </details>
    </details>
  </details>
</template>
