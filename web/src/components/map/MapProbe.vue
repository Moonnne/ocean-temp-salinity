<script setup lang="ts">
import { ref, computed, watchPostEffect } from 'vue'
import type { MapOverlay } from '../../ui/workbench'
import { locationLabel, unitLabel } from '../../ui/format'
const props = defineProps<{ overlay: MapOverlay }>()
const { hover } = props.overlay
const card = ref<HTMLElement>()
const valid = computed(() => {
  const p = hover.value
  return p && !p.land && !p.missingLayer && Number.isFinite(p.data?.value)
})
const reading = computed(() => {
  const p = hover.value
  if (!p) return ''
  if (p.land) return '陆地'
  if (p.missingLayer) return '缺层'
  if (!p.data) return p.outside ? '缺测' : '加载中'
  return valid.value ? p.data.value.toFixed(2) : '缺测'
})
const bounds = computed(() => {
  const p = hover.value
  if (!p?.data || p.land || p.missingLayer) return ''
  const [w, s, e, n] = p.data.box.map((v) => v.toFixed(2) + '°')
  return w + ' – ' + e + ' / ' + s + ' – ' + n
})
const pixel = computed(() => hover.value?.pixel)
watchPostEffect(() => {
  const pos = pixel.value,
    el = card.value
  if (!pos || !el) return
  const { right, bottom } = hover.value!
  const [x, y] = pos
  el.style.left =
    Math.max(
      6,
      Math.min(right - el.offsetWidth, x + el.offsetWidth + 30 > right ? x - el.offsetWidth - 18 : x + 18),
    ) + 'px'
  el.style.top = Math.max(54, y + el.offsetHeight + 24 > bottom ? y - el.offsetHeight - 16 : y + 16) + 'px'
})
</script>
<template>
  <div id="probe" ref="card" class="glass" :hidden="!hover">
    <div id="coords">{{ hover ? locationLabel(hover.coord) : '' }}</div>
    <div>
      <strong id="reading">{{ reading }}</strong>
      <span id="readingUnit">{{ valid && hover ? unitLabel(hover.units) : '' }}</span>
      <small id="readingEstimate" :hidden="!valid || !hover?.weight">插值</small>
    </div>
    <div id="bounds">{{ bounds }}</div>
  </div>
</template>
