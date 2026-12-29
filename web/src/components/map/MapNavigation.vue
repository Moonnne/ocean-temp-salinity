<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import type { MapOverlay } from '../../ui/workbench'
import { navigate } from '../../app'
const props = defineProps<{ overlay: MapOverlay }>()
const { atLimit, atWorld, width, text } = props.overlay
</script>
<template>
  <div id="scaleBar" :style="{ width }">{{ text }}</div>
  <div id="attribution">
    <a href="https://www.naturalearthdata.com/" target="_blank" rel="noopener">Natural Earth</a> ·
    <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener"
      >© OpenStreetMap contributors</a
    >
  </div>
  <div class="zoom glass">
    <button id="plus" :disabled="atLimit" @click="navigate(1)" aria-label="放大" title="放大">
      <AppIcon name="plus" />
    </button>
    <button id="minus" :disabled="atWorld" @click="navigate(-1)" aria-label="缩小" title="缩小">
      <AppIcon name="minus" />
    </button>
    <button id="home" @click="navigate(0)" aria-label="全球视野" title="全球视野">
      <AppIcon name="world" />
    </button>
  </div>
</template>
