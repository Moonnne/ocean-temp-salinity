<script setup lang="ts">
import { computed, ref } from 'vue'
import { skins, defaults, validHex, type Mode, type Appearance } from '../ui/appearance'
import { importImage } from '../data/wallpaper'
import AppIcon from './common/AppIcon.vue'
import InfoTip from './common/InfoTip.vue'
const props = defineProps<{ light: boolean; adjusted: boolean; busy: boolean; error: string }>()
const draft = defineModel<Appearance>({ required: true })
const mode = defineModel<Mode>('mode', { required: true })
const emit = defineEmits<{ image: [file: Blob | null]; apply: []; cancel: [] }>()
const modes = { dark: ['moon', '深色'], light: ['sun', '浅色'], auto: ['monitor', '系统'] }
const fields = computed(() =>
  props.light ? (['light', 'panelLight'] as const) : (['dark', 'panelDark'] as const),
)
const invalid = computed(
  () =>
    draft.value.skin === 'custom' &&
    (['dark', 'light', 'panelDark', 'panelLight'] as const).some((k) => !validHex(draft.value[k])),
)
const ranges = [
  ['radius', '圆角', 8, 30],
  ['spacing', '间距', -2, 6],
  ['border', '边框', 0, 45],
  ['shadow', '阴影', 0, 48],
] as const
const working = ref(false),
  problem = ref('')
async function select(e: Event) {
  const field = e.target as HTMLInputElement
  const file = field.files?.[0]
  field.value = ''
  if (!file) return
  working.value = true
  problem.value = ''
  try {
    emit('image', await importImage(file))
  } catch (e) {
    problem.value = e instanceof Error ? e.message : '图片加载失败'
  } finally {
    working.value = false
  }
}
function reset() {
  if (draft.value.image) emit('image', null)
  draft.value = { ...defaults }
  mode.value = 'dark'
  problem.value = ''
}
</script>
<template>
  <div class="appearance-toolbar">
    <strong>外观</strong>
    <button title="恢复默认" :disabled="working || busy" @click="reset"><AppIcon name="reset" /></button>
    <button title="取消" @click="emit('cancel')"><AppIcon name="close" /></button>
  </div>
  <div class="appearance-body" :inert="busy">
    <div class="segments" role="group" aria-label="明暗模式">
      <button v-for="([icon, name], id) in modes" :key="id" :aria-pressed="mode === id" @click="mode = id">
        <AppIcon :name="icon" />{{ name }}
      </button>
    </div>
    <div class="skins">
      <button
        v-for="([name, dark, day], id) in skins"
        :key="id"
        :aria-pressed="draft.skin === id"
        @click="draft.skin = id"
      >
        <span :style="{ '--swatch': light ? day : dark }"
          ><AppIcon v-if="id === 'custom'" name="palette" /><AppIcon
            v-else-if="draft.skin === id"
            name="check" /></span
        >{{ name }}
      </button>
    </div>
    <template v-if="draft.skin === 'custom'">
      <div class="color-pair">
        <label v-for="(field, i) in fields" :key="field"
          >{{ i ? '面板' : '强调色' }}
          <input
            type="text"
            spellcheck="false"
            maxlength="7"
            v-model.trim="draft[field]"
            :aria-invalid="!validHex(draft[field])"
            placeholder="#38bdf8"
        /></label>
      </div>
      <small v-if="invalid || adjusted" role="status">{{
        invalid ? '请输入六位十六进制颜色' : '对比度不足，已使用安全配色'
      }}</small>
    </template>
    <div class="setting-row">
      <span class="info-heading"
        >流体玻璃<InfoTip label="玻璃效果说明">启用局部背景模糊，可能增加 GPU 负载。</InfoTip></span
      >
      <button
        role="switch"
        class="glass-switch"
        aria-label="流体玻璃"
        :aria-checked="draft.glass"
        @click="draft.glass = !draft.glass"
      ></button>
    </div>
    <div class="setting-row">
      <span class="info-heading"
        >面板背景<InfoTip label="背景要求">仅保存在此浏览器，支持 8 MiB 内的 PNG、JPEG、WebP。</InfoTip></span
      >
      <button v-if="draft.image" title="移除背景" @click="emit('image', null)">
        <AppIcon name="trash" />
      </button>
      <label class="pick-image" title="选择背景"
        ><AppIcon name="image" /><input
          type="file"
          aria-label="选择背景"
          :disabled="working"
          accept="image/png,image/jpeg,image/webp"
          @change="select"
      /></label>
    </div>
    <label v-if="draft.image" class="setting-row"
      >浓度<input
        class="control-slider"
        type="range"
        min="0"
        max="20"
        v-model.number="draft.intensity"
        :style="{ '--fill': draft.intensity * 5 + '%' }"
    /></label>
    <details>
      <summary>更多样式<AppIcon name="down" /></summary>
      <label v-for="[key, label, min, max] in ranges" :key="key" class="setting-row"
        >{{ label }}
        <input
          type="range"
          class="control-slider"
          :min="min"
          :max="max"
          v-model.number="draft[key]"
          :style="{ '--fill': ((draft[key] - min) / (max - min)) * 100 + '%' }"
      /></label>
    </details>
    <small role="alert" v-if="error || problem">{{ error || problem }}</small>
  </div>
  <button class="apply-look" :disabled="invalid || busy || working" @click="emit('apply')">应用</button>
</template>
<style scoped>
.appearance-toolbar,
.setting-row,
summary,
.color-pair {
  display: flex;
  align-items: center;
  gap: 8px;
}
.appearance-toolbar strong,
.setting-row .info-heading {
  margin-right: auto;
}
.appearance-toolbar button,
.setting-row button:not(.glass-switch),
.pick-image {
  width: 36px;
  height: 36px;
  border-radius: 50%;
}
.appearance-body {
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  padding: 4px;
}
.segments button {
  height: 36px;
}
.skins {
  display: flex;
  justify-content: space-between;
  gap: 4px;
  margin: 14px 0;
}
.skins button {
  flex: 1;
  flex-direction: column;
  font-size: 12px;
  min-height: 64px;
}
.skins span {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  color: var(--bg-void);
  background: var(--swatch);
  border-radius: 50%;
}
.skins button:last-child span {
  color: white;
  background: conic-gradient(#387bee, #b735c2, #cd7731, #078986, #387bee);
}
.skins button[aria-pressed='true'] span {
  outline: 2px solid var(--swatch);
  outline-offset: 2px;
}
.setting-row,
summary {
  justify-content: space-between;
  min-height: 42px;
}
.glass-switch {
  background: var(--muted-surface);
  width: 44px;
  height: 26px;
  border-radius: 24px;
  justify-content: flex-start;
  padding: 3px;
}
.glass-switch:before {
  content: '';
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--text-1);
  transition: transform var(--motion);
}
.glass-switch[aria-checked='true'] {
  background: var(--accent);
}
.glass-switch[aria-checked='true']:before {
  transform: translateX(18px);
  background: var(--bg-void);
}
.pick-image {
  position: relative;
  display: grid;
  place-items: center;
  background: var(--accent-soft);
  color: var(--accent);
}
.pick-image input {
  position: absolute;
  inset: 0;
  width: 100%;
  opacity: 0;
}
.pick-image:focus-within {
  outline: 2px solid var(--accent);
}
.setting-row input.control-slider {
  width: 70%;
}
.color-pair {
  font-size: 12px;
  margin: 10px 0;
  color: var(--text-2);
}
.color-pair input {
  background: var(--input-bg);
  border: var(--stroke);
  border-radius: var(--control);
  padding: 7px;
  width: 100%;
  font-size: 16px;
  color: var(--text-1);
  cursor: text;
}
small {
  color: var(--warn);
}
summary {
  cursor: pointer;
  border-top: var(--stroke);
}
summary::-webkit-details-marker {
  display: none;
}
details[open] summary i {
  transform: rotate(180deg);
}
.apply-look {
  width: 100%;
  height: 40px;
  flex: none;
  background: var(--accent);
  color: var(--bg-void);
  border-radius: var(--pill);
}
</style>
