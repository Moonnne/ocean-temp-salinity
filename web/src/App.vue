<script setup lang="ts">
import AppIcon from './components/common/AppIcon.vue'
import { onMounted } from 'vue'
import { init, bootError } from './app'
import OceanMap from './components/OceanMap.vue'
import DashboardHeader from './components/DashboardHeader.vue'
import LayerPanel from './components/LayerPanel.vue'
import ManagementPanel from './components/ManagementPanel.vue'
import PointPanel from './components/PointPanel.vue'
import PlaybackDock from './components/PlaybackDock.vue'
import AssistantLauncher from './components/assistant/AssistantLauncher.vue'

onMounted(() => {
  init().catch((error) => bootError(error.message))
})
</script>
<template>
  <OceanMap />
  <DashboardHeader />
  <div id="notice" role="status" class="glass" hidden></div>
  <button id="retryFrame" title="重新加载" class="glass" hidden><AppIcon name="refresh" />重试加载</button>
  <section id="empty" hidden>
    <div class="emptyContent">
      <div class="emptyMark" aria-hidden="true"><AppIcon name="layers" /></div>
      <h2>暂无已发布数据</h2>
      <p>上传温盐场文件后即可查看地图。</p>
      <div class="emptyActions"><button id="startUpload" title="上传文件">上传 NetCDF</button></div>
    </div>
  </section>
  <LayerPanel />
  <ManagementPanel />
  <PointPanel />
  <PlaybackDock />
  <AssistantLauncher />
</template>
