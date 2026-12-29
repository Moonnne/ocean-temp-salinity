<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import ThemePicker from './ThemePicker.vue'
import { toggleManage } from '../app'
import { useControls } from '../stores/controls'
import { useSidebar } from '../ui/assistant'
import { ref } from 'vue'
const collapsed = ref(false)
const sidebar = useSidebar()
const ui = useControls()
</script>
<template>
  <header class="glass" id="toolbar">
    <div class="brand">
      <img src="../logo.svg" alt="" width="34" height="34" />
      <h1>海洋温盐场监测与预测</h1>
    </div>
    <div class="actions">
      <div id="tools" :inert="collapsed">
        <ThemePicker />
        <button
          id="assistantToggle"
          title="智能助手"
          aria-controls="assistant"
          :aria-expanded="sidebar.open"
          @click="sidebar.open = !sidebar.open"
        >
          <AppIcon name="spark" />
        </button>
        <button
          id="manage"
          :title="ui.hint || '数据与设置'"
          :class="{ update: !!ui.hint }"
          @click="toggleManage(!ui.management)"
          aria-label="管理"
          :aria-expanded="ui.management"
          aria-controls="management"
        >
          <AppIcon name="gear" /><span>管理</span>
        </button>
        <button id="present" title="全屏 (F)" aria-label="全屏" aria-pressed="false" :disabled="ui.busy">
          <AppIcon name="screen" /><span id="presentLabel">全屏 (F)</span>
        </button>
      </div>
      <button
        id="toolsToggle"
        :title="collapsed ? '展开工具' : '收起工具'"
        aria-controls="tools"
        :aria-expanded="!collapsed"
        @click="collapsed = !collapsed"
      >
        <AppIcon :name="collapsed ? 'more' : 'right'" />
      </button>
    </div>
  </header>
</template>
