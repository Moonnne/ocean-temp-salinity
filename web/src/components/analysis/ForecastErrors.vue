<script setup lang="ts">
import InfoTip from '../common/InfoTip.vue'
import AppIcon from '../common/AppIcon.vue'
import { computed } from 'vue'
import type { Series } from '../../data/types'
import { unitLabel, runLabel } from '../../ui/format'
const props = defineProps<{ series: Series; day: string }>()
const comparison = computed(() => props.series.comparison)
const scores = computed(() => comparison.value?.daily[props.day])
const rows = computed(() =>
  comparison.value?.rows.filter(
    (row) =>
      scores.value && row.time.slice(0, 10) >= scores.value.start && row.time.slice(0, 10) <= props.day,
  ),
)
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
    <details id="errors">
      <summary title="查看逐日误差">误差明细<AppIcon name="down" /></summary>
      <div class="scrollTable">
        <table>
          <thead>
            <tr>
              <th>有效时间 UTC</th>
              <th>预报</th>
              <th>源场</th>
              <th>误差</th>
            </tr>
          </thead>
          <tbody id="rows">
            <tr v-for="row in rows" :key="row.time">
              <td :title="row.time + ' · ' + unitLabel(row.units)">
                {{ row.time.slice(5, 16).replace('T', ' ') }}
              </td>
              <td>{{ format(row.prediction) }}</td>
              <td>{{ format(row.reference) }}</td>
              <td>
                <span v-if="!row.available_at || !row.on_time">{{ row.available_at ? '迟发' : '缺层' }}</span
                ><template v-else>{{ row.units === scores.units ? format(row.error) : '—' }}</template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </details>
  </div>
</template>
