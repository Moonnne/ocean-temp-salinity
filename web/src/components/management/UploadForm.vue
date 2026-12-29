<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import InfoTip from '../common/InfoTip.vue'
import ChoiceMenu from '../common/ChoiceMenu.vue'
import { computed, watch } from 'vue'
import { useUpload } from '../../ui/management'
const emit = defineEmits<{ status: [busy: boolean, published: boolean] }>()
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

const categories = computed(() => Object.fromEntries(choices.value.map((v) => [v.id, v.label])))
watch([busy, stage], () => emit('status', busy.value, stage.value === 'published'))
</script>
<template>
  <form id="upload" @submit.prevent="submit" :data-state="stage">
    <h3 class="info-heading">
      上传 NetCDF<InfoTip label="上传要求">一次上传一个全球温度或盐度 .nc 文件，网格需与源场一致。</InfoTip>
    </h3>
    <fieldset id="fileControls" :disabled="disabled">
      <div class="row">
        文件分类<ChoiceMenu
          id="uploadDataset"
          label="选择文件分类"
          field
          v-model="category"
          :disabled="disabled"
          :choices="categories"
        />
      </div>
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
          accept=".nc"
          @change="pick"
          title="选择 NetCDF 文件"
          type="file"
          aria-label="选择 NetCDF 文件"
        />
        <AppIcon name="upload" />
        <span id="fileName" :title="selected?.name"
          ><template v-if="selected">{{ selected.name }}</template
          ><template v-else>选择文件</template></span
        >
        <small v-if="selected" id="fileSize">{{ size }}</small>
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
</template>
