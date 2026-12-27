<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import { useControls } from '../stores/controls'
import { chooseProvider, chooseMode, toggleManage, reload } from '../app'
import { useUpload } from '../ui/management'
import type { Mode } from '../data/types'
const ui = useControls()
const {
  choices,
  category,
  message,
  busy,
  dragging,
  selected,
  disabled,
  size,
  stage,
  step,
  canSubmit,
  submit,
  choose,
  caption,
} = useUpload()
function pick(e: Event) {
  const el = e.target as HTMLInputElement
  choose(el.files)
  el.value = ''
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
    <form id="upload" @submit.prevent="submit" :data-state="stage">
      <h3>上传 NetCDF</h3>
      <fieldset id="fileControls" :disabled="disabled">
        <label class="row"
          >文件分类<span class="select"
            ><select id="uploadDataset" title="选择文件分类" v-model="category" required>
              <option v-for="item in choices" :value="item.id" :key="item.id">{{ item.label }}</option>
            </select></span
          ></label
        >
        <label
          id="drop"
          :class="{ dragging }"
          @dragover.prevent="dragging = !disabled"
          @dragleave="dragging = false"
          @drop.prevent="choose($event.dataTransfer?.files)"
          title="拖入或选择文件"
        >
          <input
            id="uploadFile"
            @change="pick"
            title="选择 NetCDF 文件"
            type="file"
            aria-label="选择 NetCDF 文件"
          />
          <AppIcon name="upload" />
          <span id="fileName" :title="selected?.name"
            ><template v-if="selected">{{ selected.name }}</template
            ><template v-else>拖拽文件到此处，或<b>点击选择</b></template></span
          >
          <small id="fileSize">{{ size }}</small>
        </label>
        <button type="submit" id="submitUpload" title="开始上传" :disabled="!canSubmit">{{ caption }}</button>
      </fieldset>
      <ol id="stepsUpload" aria-label="上传进度" :hidden="stage === 'ready'">
        <li
          v-for="(label, i) in ['上传', '排队', '预处理', '发布']"
          :key="label"
          :aria-current="i === step ? 'step' : undefined"
          :class="{
            failed: i === step && stage === 'failed',
            done: i < step || stage === 'published',
            active: i === step && stage !== 'failed' && stage !== 'published',
          }"
        >
          {{ i === step && stage === 'failed' ? '失败' : label }}
        </li>
      </ol>
      <output id="uploadStatus" role="status">{{ message }}</output>
    </form>
    <section id="settings">
      <h3>时间与预报</h3>
      <label class="row"
        >时间轴内容<span class="select"
          ><select
            id="mode"
            title="选择时间轴内容"
            :disabled="ui.busy"
            :value="ui.mode"
            @change="chooseMode(($event.target as HTMLSelectElement).value as Mode)"
          >
            <option v-for="[id, name] in ui.modes" :key="id" :value="id">{{ name }}</option>
          </select></span
        ></label
      >
      <div id="forecast" :hidden="ui.mode === 'source'">
        <label class="row"
          >预报方法<span class="select"
            ><select
              id="method"
              title="选择预报方法"
              :disabled="ui.busy"
              :value="ui.forecast?.method"
              @change="
                ui.forecast &&
                chooseProvider(ui.forecast.provider, ($event.target as HTMLSelectElement).value)
              "
            >
              <option v-for="m in ui.methods" :key="m.id" :value="m.id">{{ m.label }}</option>
            </select></span
          ></label
        >
      </div>
      <p id="coverage">{{ ui.coverage }}</p>
    </section>
    <div class="secondary">
      <button
        id="refresh"
        :title="ui.hint || '刷新数据目录'"
        :class="{ update: !!ui.hint || stage === 'published' }"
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
