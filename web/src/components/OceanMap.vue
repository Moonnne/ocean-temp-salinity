<script setup lang="ts">
import MapNavigation from './map/MapNavigation.vue'
import MapProbe from './map/MapProbe.vue'
import type { MapOverlay } from '../ui/workbench'
defineProps<{ overlay: MapOverlay }>()
</script>
<template>
  <main id="stage" aria-label="海洋温盐地图">
    <div id="map" tabindex="0" aria-label="拖动平移，滚轮缩放，点击固定格点"></div>
    <div id="mapLayers">
      <canvas id="gpu" hidden></canvas><canvas id="raster"></canvas><canvas id="curves"></canvas
      ><canvas id="overlay"></canvas>
    </div>
    <div id="pin" hidden></div>
  </main>
  <MapNavigation :overlay="overlay" />
  <MapProbe :overlay="overlay" />
</template>
