<script setup lang="ts">
import { computed, ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import { alignSeries, sampleStatistics } from '../../analysis/series'
import { fmt, locationLabel, providers, runLabel, styles, unitLabel } from '../../ui/format'
import type { Card } from '../../data/attachments'

const props = defineProps<{ card: Card }>()
const data = props.card.series,
  aligned = alignSeries(data)
const first = props.card.start
const dates = aligned.dates.slice(first, first + props.card.span)
const unit = unitLabel(data.units)
const index = ref(Math.max(0, Math.min(dates.length - 1, 7 - first)))
const ticks = [...new Set([0, Math.floor((dates.length - 1) / 2), dates.length - 1])]
const hidden = ref(new Set<string>())
const lines = [
  { key: 'source', color: 'var(--text-1)', name: '源场', short: '源场', values: aligned.observations },
  ...aligned.predictions.map((run) => ({
    key: run.forecast_id,
    color: 'var(--' + run.provider + ')',
    name: runLabel(run),
    short:
      aligned.predictions.filter((other) => other.provider === run.provider).length === 1
        ? providers[run.provider]
        : runLabel(run),
    values: run.values,
  })),
]
  .map((l) => ({ ...l, values: l.values.slice(first, first + dates.length) }))
  .filter((l) => l.values.some((v) => v !== null))
const statistics = props.card.presentation === 'statistics'
const selected = ref(0)
const summary = computed(() => sampleStatistics(lines[selected.value]?.values ?? []))
const shown = computed(() => lines.filter((l) => !hidden.value.has(l.key)))
const range = computed(() => {
  const nums = shown.value.flatMap((l) => l.values).filter((n): n is number => n !== null)
  const min = Math.min(...nums),
    max = Math.max(...nums)
  return { min: min === max ? min - 0.01 : min, max: min === max ? max + 0.01 : max }
})
const x = (i: number) => 48 + (i * 242) / Math.max(1, dates.length - 1)
const y = (v: number) => 96 - ((v - range.value.min) * 82) / (range.value.max - range.value.min)
function path(values: (number | null)[]) {
  return values
    .map((v, i) => (v === null ? '' : (values[i - 1] == null ? 'M' : 'L') + x(i) + ' ' + y(v)))
    .join(' ')
}
function move(e: PointerEvent) {
  const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
  if (e.type === 'pointerdown') (e.currentTarget as SVGSVGElement).setPointerCapture(e.pointerId)
  index.value = Math.min(
    dates.length - 1,
    Math.max(0, Math.round(((((e.clientX - r.left) * 302) / r.width - 48) * (dates.length - 1)) / 242)),
  )
}
function toggle(key: string) {
  if (!hidden.value.delete(key) && shown.value.length > 1) hidden.value.add(key)
}
</script>
<template>
  <section class="series-card" :title="'快照 · ' + card.saved_at.slice(0, 10) + ' UTC'">
    <div class="card-title">
      <AppIcon :name="styles[data.variable].icon ?? 'layers'" />
      <strong>{{ styles[data.variable].label }}</strong>
      <span>{{ data.depth_m.toFixed(3) }} m</span>
    </div>
    <div class="card-meta">{{ locationLabel(data.cell.center) }}</div>
    <template v-if="lines.length">
      <div class="reading">
        <time>{{ statistics && dates.length > 1 ? dates[0] + ' – ' + dates.at(-1) : dates[index] }} UTC</time
        ><span>{{ unit }}</span>
      </div>
      <template v-if="statistics">
        <div v-if="lines.length > 1" class="series-choice">
          <button
            v-for="(line, i) in lines"
            :key="line.key"
            :title="line.name"
            :aria-pressed="selected === i"
            @click="selected = i"
          >
            {{ line.short }}
          </button>
        </div>
        <div v-else class="card-meta">{{ lines[0].name }}</div>
        <div v-if="summary" class="stats">
          <div>
            最低<b>{{ fmt(summary.min) }}</b>
          </div>
          <div>
            平均<b>{{ fmt(summary.mean) }}</b>
          </div>
          <div>
            最高<b>{{ fmt(summary.max) }}</b>
          </div>
        </div>
        <small v-if="summary && summary.count < dates.length"
          >有效样本 {{ summary.count }} / {{ dates.length }}</small
        >
      </template>
      <template v-else>
        <svg
          v-if="dates.length > 1"
          viewBox="0 0 302 121"
          tabindex="0"
          role="slider"
          aria-label="逐日读数"
          :aria-valuemin="0"
          :aria-valuemax="dates.length - 1"
          :aria-valuenow="index"
          :aria-valuetext="
            dates[index] + ' ' + shown.map((l) => l.name + fmt(l.values[index]) + unit).join(' ')
          "
          @keydown.left.prevent="index = Math.max(0, index - 1)"
          @keydown.right.prevent="index = Math.min(dates.length - 1, index + 1)"
          @pointermove="move"
          @pointerdown="move"
        >
          <g v-for="v in [range.min, (range.min + range.max) / 2, range.max]" :key="v">
            <line x1="48" x2="290" :y1="y(v)" :y2="y(v)" stroke="var(--line)" />
            <text x="41" text-anchor="end" :y="y(v) + 4">{{ fmt(v) }}</text>
          </g>
          <text
            v-for="i in ticks"
            :key="i"
            :x="x(i)"
            y="116"
            :text-anchor="i === dates.length - 1 ? 'end' : 'middle'"
          >
            {{ dates[i].slice(5) }}
          </text>
          <line :x1="x(index)" :x2="x(index)" y1="6" y2="101" stroke="var(--text-2)" stroke-dasharray="3 3" />
          <g v-for="l in shown" :key="l.key" :stroke="l.color">
            <path :d="path(l.values)" stroke-width="2" fill="none" stroke-linejoin="round" />
            <template v-for="(v, i) in l.values" :key="i">
              <circle
                v-if="v !== null"
                :cx="x(i)"
                :cy="y(v)"
                :r="i === index ? 3.6 : 1.7"
                :fill="i === index ? 'var(--surface)' : l.color"
                stroke-width="1.5"
              />
            </template>
          </g>
        </svg>
        <div class="legend">
          <button v-for="l in lines" :key="l.key" :aria-pressed="!hidden.has(l.key)" @click="toggle(l.key)">
            <i :style="{ background: l.color }" /><span :title="l.name">{{ l.short }}</span
            ><b>{{ fmt(l.values[index]) }}</b>
          </button>
        </div>
      </template>
    </template>
    <p v-else>所选时段缺测</p>
  </section>
</template>
<style scoped>
.series-card {
  width: 96%;
  font-size: var(--sm);
  font-variant-numeric: tabular-nums;
  min-width: 0;
}
.card-title,
.reading,
button {
  display: flex;
  align-items: center;
  gap: 7px;
}
.card-title :deep(svg) {
  width: 17px;
  height: 17px;
  color: var(--accent);
}
.card-title strong {
  font-size: var(--md);
}
.card-title span,
.reading span,
button b {
  flex-shrink: 0;
  white-space: nowrap;
  margin-left: auto;
}
.card-meta,
small,
.card-title span,
.reading,
.stats {
  color: var(--text-2);
  font-size: 12px;
}
.reading {
  margin-top: 8px;
  border-top: var(--stroke);
  padding-top: 7px;
}
time {
  color: var(--accent);
}
svg[role='slider'] {
  display: block;
  width: 100%;
  height: auto;
  aspect-ratio: 302 / 121;
  touch-action: pan-y;
  cursor: crosshair;
  margin: 4px 0 8px;
}
text {
  font-size: 12px;
  stroke: none;
  fill: var(--text-2);
}
button {
  background: none;
  border: 0;
  border-radius: 9px;
  color: inherit;
  min-height: 28px;
  min-width: 0;
  gap: 5px;
  padding: 4px 6px;
  font-size: 12px;
}
.legend {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(123px, 100%), 1fr));
  gap: 5px;
}
.legend button {
  background: color-mix(in srgb, var(--text-1) 5%, transparent);
}
.legend span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.legend button[aria-pressed='false'] {
  opacity: 0.48;
}
button:hover {
  color: var(--accent);
}
.legend i {
  width: 8px;
  height: 8px;
  flex-shrink: 0;
  border-radius: 50%;
}
.series-choice {
  display: flex;
  gap: 3px;
  flex-wrap: wrap;
  margin-top: 5px;
}
.series-choice button {
  color: var(--text-2);
}
.series-choice button[aria-pressed='true'] {
  background: color-mix(in srgb, var(--accent) 13%, transparent);
  color: var(--accent);
}
.stats {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
  text-align: center;
  margin: 8px 0 2px;
}
.stats div {
  border-radius: 10px;
  background: color-mix(in srgb, var(--text-1) 5%, transparent);
  padding: 6px 0;
}
.stats b {
  display: block;
  color: var(--text-1);
  font-size: var(--md);
}
</style>
