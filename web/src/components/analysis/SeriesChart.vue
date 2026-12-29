<script setup lang="ts">
import { usePoint } from '../../analysis/points'
import { unitLabel, fmt } from '../../ui/format'
import { computed, ref, shallowRef, watchPostEffect, nextTick } from 'vue'
import { useElementSize } from '@vueuse/core'
import { drawChart, chartLines } from '../../analysis/chart'
import type { alignSeries } from '../../analysis/series'
import DailyValues from './DailyValues.vue'
import ForecastErrors from './ForecastErrors.vue'

const point = usePoint()
const props = defineProps<{ aligned: ReturnType<typeof alignSeries>; base: number }>()
const plot = ref<SVGSVGElement>(),
  tip = ref<HTMLElement>()
const { width, height } = useElementSize(plot, { width: 0, height: 0 }, { box: 'border-box' })
const lines = computed(() => chartLines(props.aligned))
const unit = computed(() => unitLabel(point.series?.units ?? ''))
const chart = shallowRef<ReturnType<typeof drawChart>>()
const selected = ref(-1)
async function inspect(i: number, fraction: number) {
  if (i === selected.value) return
  selected.value = i
  if (i < 0) return
  await nextTick()
  if (selected.value !== i || !tip.value || !plot.value) return
  const el = tip.value,
    box = plot.value.getBoundingClientRect()
  const area = plot.value.closest('.map-space')!.getBoundingClientRect()
  const side = (plot.value.closest('aside')?.getBoundingClientRect().left ?? 0) - el.offsetWidth - 12
  const anchor = box.left + fraction * box.width
  const start = side > area.left + 8 ? side : anchor + (fraction > 0.5 ? -el.offsetWidth - 12 : 12)
  el.style.left = Math.max(area.left + 4, Math.min(area.right - el.offsetWidth - 4, start)) + 'px'
  el.style.top =
    Math.max(4, Math.min(innerHeight - el.offsetHeight - 4, box.top + (box.height - el.offsetHeight) / 2)) +
    'px'
}
watchPostEffect(() => {
  if (!width.value || !height.value || !plot.value) return
  selected.value = -1
  chart.value = drawChart(plot.value, props.aligned, props.base, lines.value, point.hidden, inspect)
})
watchPostEffect(() => {
  const sample = point.sample
  if (sample) chart.value?.cursor(sample.position, sample.weight ? null : sample.value)
})
function toggle(id: string) {
  if (point.hidden.has(id)) point.hidden.delete(id)
  else point.hidden.add(id)
}
defineExpose({ dismiss: () => chart.value?.dismiss() })
</script>
<template>
  <div class="sectionTitle">
    <h3>历史与预测</h3>
    <span id="chartUnits">{{ unit }}</span>
  </div>
  <div id="series">
    <svg
      ref="plot"
      id="plot"
      role="img"
      aria-label="源场与预报对比，虚线为历史预报，实线为未来预报"
      tabindex="0"
    ></svg>
  </div>
  <div id="keys" aria-label="切换曲线">
    <button
      v-for="line in lines"
      :key="line.key"
      :title="line.title + (line.key === 'source' ? '' : ' · 虚线为历史预报')"
      :style="{ '--curve': line.color }"
      :aria-pressed="!point.hidden.has(line.key)"
      @click="toggle(line.key)"
    >
      {{ line.name }}
    </button>
  </div>
  <ForecastErrors v-if="point.series" :series="point.series" :day="point.day" />
  <DailyValues :unit="unit" :dates="aligned.dates" :base="base" :lines="lines" />
  <Teleport to="body"
    ><div ref="tip" id="tooltip" role="tooltip" :hidden="selected < 0">
      <template v-if="selected >= 0"
        ><strong>{{ aligned.dates[selected] }} · {{ unit }}</strong>
        <template v-for="line in lines" :key="line.key"
          ><div v-if="!point.hidden.has(line.key)" :style="{ '--curve': line.color }">
            {{ line.name }}<b>{{ fmt(line.values[selected]) }}</b>
          </div></template
        ></template
      >
    </div></Teleport
  >
</template>
