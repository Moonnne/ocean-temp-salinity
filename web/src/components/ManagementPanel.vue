<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import { useControls } from '../stores/controls'
import { toggleManage, reload } from '../app'
import { ref } from 'vue'
import UploadForm from './management/UploadForm.vue'
import GlobeSettings from './management/GlobeSettings.vue'
import ForecastSettings from './management/ForecastSettings.vue'

const ui = useControls(),
  busy = ref(false),
  published = ref(false)
function status(active: boolean, done: boolean) {
  busy.value = active
  published.value = done
}
</script>
<template>
  <aside id="management" class="glass" aria-label="管理" :hidden="!ui.management">
    <div class="panelTitle">
      <AppIcon name="gear" />管理<button
        id="closeManage"
        @click="toggleManage(false)"
        title="关闭管理"
        aria-label="关闭管理"
      >
        <AppIcon name="close" />
      </button>
    </div>
    <UploadForm @status="status" /><ForecastSettings /><GlobeSettings />
    <div class="secondary">
      <button
        id="refresh"
        :title="ui.hint || '刷新数据目录'"
        :class="{ update: !!ui.hint || published }"
        :disabled="busy"
        @click="reload(false)"
      >
        <AppIcon name="refresh" />刷新目录
      </button>
      <button id="reset" :disabled="busy" @click="reload(true)" title="恢复默认设置">
        <AppIcon name="reset" />重置视野与参数
      </button>
    </div>
  </aside>
</template>
