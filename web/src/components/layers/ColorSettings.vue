<script setup lang="ts">
import { useLayers } from '../../ui/layers'
import ChoiceMenu from '../common/ChoiceMenu.vue'
import { computed } from 'vue'

const layers = useLayers()
const palettes = computed(() => Object.fromEntries(Object.keys(layers.gradients).map((k) => [k, k])))
const steps = { '256': '连续', '6': '6 级', '12': '12 级', '24': '24 级' }
</script>
<template>
  <div class="pair paletteRow">
    <div>
      科学色表<ChoiceMenu
        field
        id="paletteButton"
        label="选择色表"
        v-model="layers.palette"
        :choices="palettes"
        :swatches="layers.gradients"
      />
    </div>
    <div>
      颜色分级<ChoiceMenu
        field
        id="steps"
        label="色阶数量"
        v-model="layers.steps"
        :choices="steps"
        :order="['256', '6', '12', '24']"
      />
    </div>
  </div>
  <label class="opacity"
    >不透明度<output id="percent" for="opacity">{{ layers.opacity }}%</output
    ><input
      id="opacity"
      :style="{ '--fill': layers.opacity + '%' }"
      v-model="layers.opacity"
      title="调整不透明度"
      type="range"
      min="0"
      max="100"
  /></label>
</template>
