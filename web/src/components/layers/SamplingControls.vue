<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import { useLayers } from '../../ui/layers'
import { useControls } from '../../stores/controls'
const ui = useControls()
const layers = useLayers()
</script>
<template>
  <div class="segments" id="smoothing">
    <button id="smooth" title="平滑网格" :aria-pressed="layers.smooth" @click="layers.smooth = true">
      <AppIcon name="waves" />平滑流场</button
    ><button id="raw" :title="ui.rawTitle" :aria-pressed="!layers.smooth" @click="layers.smooth = false">
      <AppIcon name="grid" />原生格点
    </button>
  </div>
</template>
