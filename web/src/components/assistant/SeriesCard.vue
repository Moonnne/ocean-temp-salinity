<script setup lang="ts">
import { computed, ref } from 'vue'
import { alignSeries } from '../../analysis/series'
import { fmt, locationLabel, runLabel, styles, unitLabel } from '../../ui/format'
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
  { key: 'source', color: 'var(--text-1)', name: '源场', values: aligned.observations },
  ...aligned.predictions.map((run) => ({
    key: run.forecast_id,
    color: 'var(--' + run.provider + ')',
    name: runLabel(run),
    values: run.values,
  })),
]
  .map((l) => ({ ...l, values: l.values.slice(first, first + dates.length) }))
  .filter((l) => l.values.some((v) => v !== null))
const shown = computed(() => lines.filter((l) => !hidden.value.has(l.key)))
const range = computed(() => {
  const nums = shown.value.flatMap((l) => l.values).filter((n): n is number => n !== null)
  const min = Math.min(...nums),
    max = Math.max(...nums)
  return { min: min === max ? min - 0.01 : min, max: min === max ? max + 0.01 : max }
})
const x = (i: number) => 48 + (i * 242) / (dates.length - 1)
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
  <section class="series-card">
    <div class="card-title">
      <strong>{{ styles[data.variable].label }}</strong
      ><span>{{ data.depth_m.toFixed(3) }} m</span>
    </div>
    <div class="card-meta">{{ locationLabel(data.cell.center) }}</div>
    <template v-if="lines.length">
      <div class="reading">
        <time>{{ dates[index] }} UTC</time><span>{{ unit }}</span>
      </div>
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
      <button v-for="l in lines" :key="l.key" :aria-pressed="!hidden.has(l.key)" @click="toggle(l.key)">
        <i :style="{ background: l.color }" />{{ l.name }}<b>{{ fmt(l.values[index]) }}</b>
      </button>
      <details>
        <summary>逐日数值</summary>
        <div class="daily">
          <table>
            <thead>
              <tr>
                <th>UTC</th>
                <th v-for="l in shown" :key="l.key">{{ l.name }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(d, i) in dates" :key="d" :class="{ selected: i === index }" @click="index = i">
                <td>{{ d.slice(5) }}</td>
                <td v-for="l in shown" :key="l.key">{{ fmt(l.values[i]) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
    </template>
    <p v-else>所选时段缺测</p>
    <small>快照 · {{ card.saved_at.slice(0, 10) }} UTC</small>
  </section>
</template>
<style scoped>
.series-card {
  padding: 13px;
  border: var(--stroke);
  background: var(--bubble-fill);
  border-radius: var(--bubble);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  color: var(--text-1);
  min-width: 0;
}
.card-title,
.reading,
button {
  display: flex;
  align-items: center;
  gap: 7px;
  justify-content: space-between;
}
.card-title strong {
  font-size: 15px;
}
.card-meta,
small,
summary,
.card-title span {
  color: var(--text-2);
  font-size: 12px;
}
.reading {
  color: var(--accent);
  margin-top: 10px;
}
svg {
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
  border: none;
  width: 100%;
  color: inherit;
  min-height: 29px;
  padding: 2px 0;
  font: inherit;
}
button[aria-pressed='false'] {
  opacity: 0.48;
}
button:hover,
summary:hover,
.selected {
  color: var(--accent);
}
i {
  width: 13px;
  height: 3px;
  border-radius: 2px;
}
b {
  margin-left: auto;
}
details {
  border-top: var(--stroke);
  margin-top: 7px;
}
summary {
  cursor: pointer;
  padding-block: 8px;
}
.daily {
  overflow: auto;
}
table {
  width: 100%;
  white-space: nowrap;
  text-align: right;
  font-size: 12px;
}
td,
th {
  padding: 3px 5px;
}
td:first-child,
th:first-child {
  text-align: left;
}
</style>
