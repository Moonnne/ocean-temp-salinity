<script setup lang="ts">
import { ref, computed, watch, watchEffect, defineAsyncComponent, shallowRef, onScopeDispose } from 'vue'
import { useLocalStorage, usePreferredDark } from '@vueuse/core'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent } from 'reka-ui'
import AppIcon from './common/AppIcon.vue'
import { defaults, normalize, colors, type Mode } from '../ui/appearance'
import { redrawOverlays } from '../app'
const ThemeEditor = defineAsyncComponent(() => import('./ThemeEditor.vue'))
const open = ref(false),
  error = ref(''),
  busy = ref(false)
const saved = useLocalStorage('ots-appearance-v1', { ...defaults })
const mode = useLocalStorage<Mode>('ots-theme', 'dark')
const draft = ref(normalize(saved.value))
watch(
  draft,
  (value) => {
    saved.value = normalize(value, normalize(saved.value))
  },
  { deep: true },
)
const active = computed(() => normalize(saved.value))
const dark = usePreferredDark()
const light = computed(() => mode.value === 'light' || (mode.value === 'auto' && !dark.value))
const palette = computed(() => colors(active.value, light.value))
const original = shallowRef<Blob>()
let generation = 0
watch(
  () => saved.value.image,
  async (enabled) => {
    const id = ++generation
    if (!enabled) {
      original.value = undefined
      return
    }
    if (original.value) return
    try {
      const blob = await (await import('../data/wallpaper')).readImage()
      if (id === generation) original.value = blob
    } catch {
      error.value = '背景图片读取失败'
    }
  },
  { immediate: true },
)
const root = document.documentElement
watch(
  original,
  (blob, _, cleanup) => {
    const url = blob ? URL.createObjectURL(blob) : ''
    root.style.setProperty('--panel-image', url ? 'url("' + url + '")' : 'none')
    cleanup(() => {
      if (url) URL.revokeObjectURL(url)
    })
  },
  { immediate: true },
)
watch(
  light,
  (isLight) => {
    root.dataset.theme = isLight ? 'light' : 'dark'
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute('content', isLight ? '#edf3fa' : '#080c14')
    redrawOverlays()
  },
  { immediate: true },
)
watchEffect(() => {
  const style = root.style,
    p = active.value
  root.dataset.glass = String(p.glass)
  style.setProperty('--surface', palette.value.panel)
  style.setProperty('--accent', palette.value.accent)
  style.setProperty('--panel', p.radius + 'px')
  style.setProperty('--control', Math.round(p.radius * 0.55) + 'px')
  style.setProperty('--border-amount', p.border + '%')
  style.setProperty('--elevation', p.shadow + '%')
  style.setProperty('--spacing', p.spacing + 'px')
  style.setProperty('--picture-opacity', String(p.intensity / 100))
  style.setProperty('--wall-cover', 100 - p.intensity + '%')
})
onScopeDispose(() => {
  generation++
})
function change(show: boolean) {
  if (busy.value) return
  draft.value = normalize(saved.value)
  open.value = show
}
function reset() {
  error.value = ''
  if (draft.value.image) void replace(null)
  draft.value = { ...defaults, image: draft.value.image }
  mode.value = 'dark'
}
async function replace(file: File | null) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { importImage, saveImage } = await import('../data/wallpaper')
    let blob: Blob | null = null
    if (file) {
      try {
        blob = await importImage(file)
      } catch (e) {
        error.value = e instanceof Error && !(e instanceof DOMException) ? e.message : '图片加载失败'
        return
      }
    }
    await saveImage(blob)
    generation++
    original.value = blob ?? undefined
    draft.value.image = !!blob
  } catch {
    error.value = '无法保存背景，请检查浏览器可用空间'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <PopoverRoot :open="open" @update:open="change">
    <PopoverTrigger class="theme-trigger" title="外观" aria-label="外观"
      ><AppIcon name="palette"
    /></PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        class="appearance-menu"
        aria-label="外观"
        align="end"
        :collision-padding="10"
        :side-offset="10"
        @escape-key-down="$event.stopPropagation()"
      >
        <ThemeEditor
          v-model="draft"
          v-model:mode="mode"
          :light="light"
          :adjusted="palette.adjusted"
          :busy="busy"
          :error="error"
          @image="replace"
          @reset="reset"
          @close="change(false)"
        />
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
