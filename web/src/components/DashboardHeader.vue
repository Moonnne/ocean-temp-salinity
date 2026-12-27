<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import ThemePicker from './ThemePicker.vue'
</script>
<template>
  <header class="glass">
    <div class="brand">
      <img src="../logo.svg" alt="" width="34" height="34" />
      <h1>海洋温盐场监测与预测</h1>
    </div>
    <div class="actions">
      <ThemePicker />
      <button
        id="manage"
        title="数据与设置"
        aria-label="管理"
        aria-expanded="false"
        aria-controls="management"
      >
        <AppIcon name="gear" /><span>管理</span>
      </button>
      <button id="present" title="全屏 (F)" aria-label="全屏" aria-pressed="false" disabled>
        <AppIcon name="screen" /><span id="presentLabel">全屏 (F)</span>
      </button>
    </div>
  </header>
</template>
