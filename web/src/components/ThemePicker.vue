<script setup lang="ts">
import { useColorMode } from '@vueuse/core'
import AppIcon from './common/AppIcon.vue'
import ChoiceMenu from './common/ChoiceMenu.vue'
import { redrawTheme } from '../app'

const choices = { dark: '深色', light: '浅色', auto: '跟随系统' }
const mode = useColorMode({
  attribute: 'data-theme',
  storageKey: 'ots-theme',
  initialValue: 'dark',
  emitAuto: true,
  onChanged(theme, apply) {
    apply(theme)
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute('content', theme === 'light' ? '#edf3fa' : '#080c14')
    redrawTheme()
  },
})
</script>
<template>
  <ChoiceMenu class="theme-trigger" label="切换主题" v-model="mode" :choices="choices"
    ><AppIcon name="theme"
  /></ChoiceMenu>
</template>
