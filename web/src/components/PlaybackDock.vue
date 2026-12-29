<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import { ref } from 'vue'
import { toggleDock } from '../app'
import { useControls } from '../stores/controls'
import DepthSelector from './DepthSelector.vue'
import TransportControls from './playback/TransportControls.vue'
import TimelineSlider from './playback/TimelineSlider.vue'
import ProviderSelector from './playback/ProviderSelector.vue'

const ui = useControls()
const toggle = ref<HTMLElement>()
</script>
<template>
  <button
    id="dockToggle"
    ref="toggle"
    @click="toggleDock"
    class="glass"
    aria-controls="dock"
    :aria-expanded="!ui.dockClosed"
    :aria-label="ui.dockClosed ? '展开时间轴' : '收起时间轴'"
    :title="ui.dockClosed ? '展开时间轴' : '收起时间轴'"
    :disabled="ui.busy"
  >
    <AppIcon name="down" />
  </button>
  <footer
    id="dock"
    :aria-busy="ui.busy"
    :inert="ui.busy || ui.dockClosed"
    class="glass"
    aria-label="时间与预报"
  >
    <TransportControls /><TimelineSlider :toggle="toggle" />
    <ProviderSelector />
  </footer>
  <DepthSelector />
</template>
