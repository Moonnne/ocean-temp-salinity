<script setup lang="ts">
import InfoTip from '../common/InfoTip.vue'
import AppIcon from '../common/AppIcon.vue'
import { computed } from 'vue'
import type { Series } from '../../data/types'
import { unitLabel, runLabel } from '../../ui/format'
const props = defineProps<{ series: Series; day: string }>()
const comparison = computed(() => props.series.comparison)
const scores = computed(() => comparison.value?.daily[props.day])
const rows = computed(() => {
  const score = scores.value
  if (!score) return []
  return (comparison.value?.rows ?? [])
    .filter((row) => {
      const date = row.time.slice(0, 10)
      return date >= score.start && date <= props.day
    })
    .map((row) => ({
      ...row,
      delta: row.available_at && row.on_time && row.units === score.units ? row.error : null,
    }))
})
const extent = computed(() => Math.max(0.001, ...rows.value.map((row) => Math.abs(row.delta ?? 0))))
const metrics = { mae: '平均绝对误差', rmse: '均方根误差' }
const format = (v: number | null) => (v === null ? '—' : v.toFixed(3).replace(/^-0\.000$/, '0.000'))
</script>
<template>
  <div id="comparison" v-if="comparison && scores">
    <div class="sectionTitle">
      <h3 class="info-heading">
        预报误差<InfoTip label="误差说明"
          >MAE 为平均绝对误差，RMSE 为均方根误差。仅统计同日有源场和有效预报的配对，不含插值。</InfoTip
        >
      </h3>
      <span id="pairCount">{{
        scores.count ? '有效配对 ' + scores.count + ' 组' : '暂无有效配对 · 0 组'
      }}</span>
    </div>
    <p id="run" title="当前日期及此前七天的预报与同日源场对比">
      {{ runLabel(comparison) }} · {{ scores.start.slice(5) }} 至 {{ day.slice(5) }}
    </p>
    <div class="metrics">
      <div v-for="(title, id) in metrics" :key="id" :title="title">
        {{ id.toUpperCase() }}
        <div>
          <b :id="id">{{ format(scores[id]) }}</b
          ><span>{{ unitLabel(scores.units ?? series.units ?? '') }}</span>
        </div>
      </div>
    </div>

    <details id="errors" class="series-details">
      <summary title="查看逐日误差">
        <AppIcon name="waves" />误差明细<small
          >UTC · {{ unitLabel(scores.units ?? series.units ?? '') }}</small
        ><AppIcon name="down" />
      </summary>
      <ol class="reading-list">
        <li v-for="row in rows" :key="row.time">
          <header>
            <time :datetime="row.time">{{ row.time.slice(0, 16).replace('T', ' ') }}</time>
            <small v-if="!row.available_at || !row.on_time" class="lag">{{
              row.available_at ? '迟发' : '缺层'
            }}</small>
            <strong
              v-else
              :class="{ negative: (row.delta ?? 0) < 0, unavailable: row.delta === null }"
              title="预报减源场"
              >{{ row.delta !== null && Number(format(row.delta)) > 0 ? '+' : ''
              }}{{ format(row.delta) }}</strong
            >
          </header>
          <div v-if="row.delta !== null" class="deviation" aria-hidden="true">
            <span
              :class="{ negative: row.delta < 0 }"
              :style="{ width: (50 * Math.abs(row.delta)) / extent + '%' }"
            ></span>
          </div>
          <dl>
            <div>
              <dt>源场</dt>
              <dd>{{ format(row.reference) }}</dd>
            </div>
            <div>
              <dt :title="unitLabel(row.units)">预报</dt>
              <dd>{{ format(row.prediction) }}</dd>
            </div>
          </dl>
        </li>
      </ol>
    </details>
  </div>
</template>
