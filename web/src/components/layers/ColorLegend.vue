<script setup lang="ts">
import { useLayers } from '../../ui/layers'
import { useControls } from '../../stores/controls'
const ui = useControls()
const layers = useLayers()
</script>
<template>
  <section id="legend" aria-label="色标">
    <div class="legendTitle">
      <span id="variable">{{ ui.variable }}</span
      ><span id="unit">{{ ui.unit }}</span>
    </div>
    <div id="ramp" :style="{ background: layers.scale?.gradient }"></div>
    <div id="ticks">
      <template v-if="layers.scale"
        ><span v-for="i in 5" :key="i">{{
          (layers.scale.minimum + ((layers.scale.maximum - layers.scale.minimum) * (i - 1)) / 4).toFixed(2)
        }}</span></template
      >
    </div>
    <div class="pair">
      <label>下限<input id="low" v-model="layers.low" title="色标最小值" type="number" step="any" /></label
      ><label
        >上限<input id="high" v-model="layers.high" title="色标最大值" type="number" step="any"
      /></label>
    </div>
    <small role="alert" v-if="layers.error">{{ layers.error }}</small>
  </section>
</template>
