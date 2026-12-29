<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import PointReading from './analysis/PointReading.vue'
import ForecastErrors from './analysis/ForecastErrors.vue'
import { ref, watch, defineAsyncComponent } from 'vue'
import { usePoint } from '../analysis/points'
import { unpin } from '../app'
const DepthProfile = defineAsyncComponent(() => import('./analysis/DepthProfile.vue'))
const SeriesChart = defineAsyncComponent(() => import('./analysis/SeriesChart.vue'))
const point = usePoint()
const panel = ref<HTMLElement>(),
  chart = ref<InstanceType<typeof SeriesChart>>()
watch(
  () => [point.tab, !!point.label],
  () => {
    if (panel.value) panel.value.scrollTop = 0
  },
)
</script>
<template>
  <aside
    id="point"
    ref="panel"
    class="glass"
    aria-label="格点分析"
    tabindex="0"
    :hidden="!point.label"
    @scroll="chart?.dismiss()"
  >
    <div class="pointHeader">
      <AppIcon id="pointIcon" :name="point.icon" />
      <h2 id="pointTitle">{{ point.label }}</h2>
      <button
        id="csv"
        title="导出 CSV"
        aria-label="导出 CSV"
        :disabled="!point.series && !point.profile"
        @click="point.download"
      >
        <AppIcon name="download" />
      </button>
      <button id="clear" title="清除选点 (Esc)" aria-label="清除选点" @click="unpin">
        <AppIcon name="close" />
      </button>
    </div>
    <p id="pointInfo" role="status">{{ point.info }}</p>
    <div class="segments" id="tabs">
      <button
        id="timeTab"
        title="查看时间序列"
        aria-controls="pointBody"
        :aria-pressed="point.tab === 'time'"
        @click="point.switchTab('time')"
      >
        时间序列与预测
      </button>
      <button
        id="profileTab"
        title="查看深度剖面"
        aria-controls="profile"
        :aria-pressed="point.tab === 'profile'"
        @click="point.switchTab('profile')"
      >
        垂向深度剖面
      </button>
    </div>
    <div id="pointViews">
      <DepthProfile v-if="point.profile" :profile="point.profile" :depth="point.depthM" />
      <div id="pointBody" v-if="point.series && point.aligned">
        <PointReading />
        <SeriesChart ref="chart" :aligned="point.aligned" :base="point.series.history.dates.length" />
        <ForecastErrors :series="point.series" :day="point.day" />
      </div>
    </div>
  </aside>
</template>
