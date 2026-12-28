<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import DatasetSelector from './DatasetSelector.vue'
import { ref } from 'vue'
import { useControls } from '../stores/controls'
import { panel } from '../app'
import OverlayControls from './layers/OverlayControls.vue'
import ColorLegend from './layers/ColorLegend.vue'
import ColorSettings from './layers/ColorSettings.vue'
import SamplingControls from './layers/SamplingControls.vue'

const ui = useControls(),
  info = ref(false)
</script>
<template>
  <div id="layers">
    <button
      id="layerToggle"
      title="展开图层"
      class="glass"
      aria-controls="options"
      :aria-expanded="ui.options"
      :hidden="ui.options"
      @click="panel(true)"
    >
      <AppIcon name="layers" />图层<AppIcon name="right" />
    </button>
    <aside id="options" :hidden="!ui.options" class="glass" aria-label="图层设置">
      <div class="panelTitle">
        <AppIcon name="layers" />图层工作台
        <button
          id="info"
          aria-label="图层详情"
          :title="info ? '收起详情' : '图层详情'"
          @click="info = !info"
          aria-controls="layerInfo"
          :aria-expanded="info"
        >
          <AppIcon name="info" />
        </button>
        <button id="close" @click="panel(false)" title="收起图层" aria-label="收起图层设置">
          <AppIcon name="minus" />
        </button>
      </div>
      <DatasetSelector />
      <div id="layerInfo" :hidden="!info">{{ ui.gridInfo }}</div>
      <OverlayControls /><ColorLegend /><ColorSettings /><SamplingControls />
    </aside>
  </div>
</template>
