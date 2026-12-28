<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import { retryFrame, startUpload } from '../app'
import { useControls } from '../stores/controls'
const ui = useControls()
function recover() {
  if (ui.bootMessage) location.reload()
  else startUpload()
}
</script>
<template>
  <div id="notice" role="status" class="glass" hidden></div>
  <button id="retryFrame" title="重新加载" class="glass" :hidden="!ui.retry" @click="retryFrame">
    <AppIcon name="refresh" />重试加载
  </button>
  <section id="empty" :hidden="!ui.empty">
    <div class="emptyContent">
      <div class="emptyMark" aria-hidden="true"><AppIcon name="layers" /></div>
      <h2>{{ ui.bootMessage ? '地图加载失败' : '暂无已发布数据' }}</h2>
      <p>
        {{ ui.bootMessage ? ui.bootMessage + '，请检查数据服务连接。' : '上传温盐场文件后即可查看地图。' }}
      </p>
      <div class="emptyActions">
        <button id="startUpload" @click="recover">{{ ui.bootMessage ? '重新加载' : '上传 NetCDF' }}</button>
      </div>
    </div>
  </section>
</template>
