<script setup lang="ts">
import DashboardStatus from './components/DashboardStatus.vue'
import DepthSelector from './components/DepthSelector.vue'
import { onMounted, onBeforeUnmount } from 'vue'
import { init, bootError } from './app'
import OceanMap from './components/OceanMap.vue'
import DashboardHeader from './components/DashboardHeader.vue'
import LayerPanel from './components/LayerPanel.vue'
import ManagementPanel from './components/ManagementPanel.vue'
import PointPanel from './components/PointPanel.vue'
import PlaybackDock from './components/PlaybackDock.vue'
import AssistantSidebar from './components/assistant/AssistantSidebar.vue'
import { useSidebar } from './ui/assistant'

import { useMapOverlay } from './ui/workbench'
const sidebar = useSidebar()
const overlay = useMapOverlay()
const lifetime = new AbortController()
onBeforeUnmount(() => lifetime.abort())
onMounted(() => {
  init(lifetime.signal, overlay).catch((error) => {
    if (!lifetime.signal.aborted) bootError(error.message)
  })
})
</script>
<template>
  <div class="map-space" :inert="sidebar.drawer && sidebar.open">
    <div class="workbench">
      <OceanMap :overlay="overlay" />
      <DashboardHeader />
      <DashboardStatus />
      <DepthSelector />
      <LayerPanel />
      <ManagementPanel />
      <PointPanel />
      <PlaybackDock />
    </div>
  </div>
  <AssistantSidebar />
</template>
