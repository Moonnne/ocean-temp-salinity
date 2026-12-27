<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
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
  <div id="scaleBar"></div>
  <div id="attribution">
    <a href="https://www.naturalearthdata.com/" target="_blank" rel="noopener">Natural Earth</a> ·
    <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener"
      >© OpenStreetMap contributors</a
    >
  </div>
  <div class="zoom glass">
    <button id="plus" aria-label="放大" title="放大"><AppIcon name="plus" /></button>
    <button id="minus" aria-label="缩小" title="缩小"><AppIcon name="minus" /></button>
    <button id="home" aria-label="全球视野" title="全球视野"><AppIcon name="world" /></button>
  </div>
  <div id="probe" class="glass" hidden>
    <div id="coords"></div>
    <div>
      <strong id="reading"></strong> <span id="readingUnit"></span
      ><small id="readingEstimate" hidden>插值</small>
    </div>
    <div id="bounds"></div>
  </div>
</template>
