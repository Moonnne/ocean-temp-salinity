<script setup lang="ts">
import DashboardStatus from './components/DashboardStatus.vue'
import { onMounted, onBeforeUnmount, watch } from 'vue'
import { init, bootError, redrawOverlays } from './app'
import OceanMap from './components/OceanMap.vue'
import MapNavigation from './components/map/MapNavigation.vue'
import MapProbe from './components/map/MapProbe.vue'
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
watch(() => sidebar.side, redrawOverlays, { flush: 'post' })
const lifetime = new AbortController()
onBeforeUnmount(() => lifetime.abort())
onMounted(() => {
  init(lifetime.signal, overlay).catch((error) => {
    if (!lifetime.signal.aborted) bootError(error.message)
  })
})
</script>
<template>
  <OceanMap :inert="sidebar.drawer && sidebar.open" />
  <div
    id="workspace"
    class="map-space"
    :inert="sidebar.drawer && sidebar.open"
    :data-side="sidebar.open && !sidebar.drawer ? sidebar.side : undefined"
    :style="{ '--sidebar-size': sidebar.size + 'px' }"
  >
    <div class="workbench">
      <MapNavigation :overlay="overlay" /><MapProbe :overlay="overlay" />
      <DashboardHeader />
      <DashboardStatus />
      <LayerPanel />
      <ManagementPanel />
      <PointPanel />
      <PlaybackDock />
    </div>
  </div>
  <AssistantSidebar />
</template>
