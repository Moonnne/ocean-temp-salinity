<script setup lang="ts">
import { useColorMode } from '@vueuse/core'
import {
  DropdownMenuRoot,
  DropdownMenuTrigger,
  DropdownMenuPortal,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuItemIndicator,
} from 'reka-ui'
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
  <DropdownMenuRoot :modal="false">
    <DropdownMenuTrigger class="theme-trigger" aria-label="切换主题" :title="'主题 · ' + choices[mode]">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="9" />
        <path d="M12 3a9 9 0 0 0 0 18Z" fill="currentColor" />
      </svg>
    </DropdownMenuTrigger>
    <DropdownMenuPortal>
      <DropdownMenuContent
        align="end"
        :side-offset="9"
        class="theme-menu"
        aria-label="界面主题"
        @escape-key-down="$event.stopPropagation()"
      >
        <DropdownMenuRadioGroup v-model="mode">
          <DropdownMenuRadioItem v-for="(label, id) in choices" :key="id" :value="id" class="theme-option"
            >{{ label }}<DropdownMenuItemIndicator>✓</DropdownMenuItemIndicator></DropdownMenuRadioItem
          >
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenuPortal>
  </DropdownMenuRoot>
</template>
