<script setup lang="ts" generic="T extends string">
import {
  DropdownMenuRoot,
  DropdownMenuTrigger,
  DropdownMenuPortal,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuItemIndicator,
} from 'reka-ui'
defineOptions({ inheritAttrs: false })
const props = defineProps<{
  label: string
  swatches?: Record<string, string>
  field?: boolean
  placeholder?: string
  choices: Partial<Record<T, string>>
  modelValue: T
  order?: T[]
  compact?: boolean
  side?: 'top' | 'bottom'
}>()
const emit = defineEmits<{ 'update:modelValue': [value: T] }>()
function change(value: unknown) {
  if (typeof value === 'string' && Object.hasOwn(props.choices, value)) emit('update:modelValue', value as T)
}
</script>
<template>
  <DropdownMenuRoot :modal="false">
    <DropdownMenuTrigger
      type="button"
      v-bind="$attrs"
      :class="{ 'choice-field': field }"
      :aria-label="label"
      :title="label + ' · ' + (choices[modelValue] ?? placeholder ?? '—')"
      ><slot
        ><span v-if="swatches" class="choice-swatch" :style="{ background: swatches[modelValue] }"></span
        ><span class="choice-label">{{ choices[modelValue] ?? placeholder ?? '—' }}</span></slot
      ></DropdownMenuTrigger
    >
    <DropdownMenuPortal>
      <DropdownMenuContent
        class="choice-menu"
        :class="{ compact }"
        align="end"
        :side="side ?? 'bottom'"
        :side-offset="8"
        :collision-padding="10"
        :aria-label="label"
        @escape-key-down="$event.stopPropagation()"
      >
        <DropdownMenuRadioGroup :model-value="modelValue" @update:model-value="change">
          <DropdownMenuRadioItem
            v-for="id in order ?? (Object.keys(choices) as T[])"
            :key="id"
            :value="String(id)"
            class="choice-option"
            ><span v-if="swatches" class="choice-swatch" :style="{ background: swatches[id] }"></span
            >{{ choices[id] }}<DropdownMenuItemIndicator>✓</DropdownMenuItemIndicator></DropdownMenuRadioItem
          >
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenuPortal>
  </DropdownMenuRoot>
</template>
