<script setup lang="ts">
import { usePoint } from '../../analysis/points'
import { unitLabel, fmt } from '../../ui/format'
const point = usePoint()
</script>
<template>
  <div v-if="point.sample" class="baseline">
    <div>
      <strong id="pointValue">{{ fmt(point.sample.value) }}</strong
      ><span id="pointUnit">{{ unitLabel(point.series?.units ?? '') }}</span
      ><small id="pointEstimate" :hidden="!point.sample.estimated">插值</small>
    </div>
    <div class="refDate">
      <span id="pointSource">{{ point.sample.source }}</span> · UTC<b id="pointDate">{{
        point.sample.time.slice(0, 16).replace('T', ' ')
      }}</b>
    </div>
  </div>
</template>
