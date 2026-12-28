<script setup lang="ts">
import { computed, ref, watchPostEffect } from 'vue'
import { useElementSize } from '@vueuse/core'
import { unitLabel, fmt } from '../../ui/format'
import { matchDepth } from '../../map/grid'
import { plotProfile } from '../../analysis/profile'
import type { Profile } from '../../analysis/profileData'
const props = defineProps<{ profile: Profile; depth: number }>()
const plot = ref<SVGSVGElement>()
const { width, height } = useElementSize(plot, { width: 0, height: 0 }, { box: 'border-box' })
const meta = computed(() => props.profile.meta)
const unit = computed(() => unitLabel(meta.value.units))
const single = computed(() => props.profile.values.length < 2)
const empty = computed(() => !props.profile.values.some((v) => v !== null))
const value = computed(() => props.profile.values[matchDepth(meta.value.depths_m, props.depth)])
watchPostEffect(() => {
  if (plot.value && width.value && height.value) plotProfile(plot.value, props.profile, props.depth)
})
</script>
<template>
  <section id="profile">
    <div class="sectionTitle">
      <h3 id="profileTitle">{{ meta.variable === 'so' ? '盐度' : '位温' }} · {{ unit }}</h3>
      <span id="profileDate">{{ meta.selected_time.slice(0, 16).replace('T', ' ') }} UTC</span>
    </div>
    <p id="profileNote" role="status">
      {{ single ? '当前数据集仅含单层深度' : empty ? '该格点各层均缺测' : '当前层' }} ·
      {{ depth.toFixed(2) }} m / {{ fmt(value) }} {{ unit }}
    </p>
    <svg v-show="!single && !empty" ref="plot" id="profilePlot" role="img" aria-label="深度剖面"></svg>
  </section>
</template>
