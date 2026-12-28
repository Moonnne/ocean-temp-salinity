<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import { useControls } from '../../stores/controls'
import { computed } from 'vue'
import { chooseDate } from '../../app'
import { runLabel } from '../../ui/format'

const ui = useControls()
const forecast = computed(() => ui.index >= ui.seq.split)
function dateChange(event: Event) {
  const el = event.target as HTMLInputElement
  if (event.type === 'change' && el.value && el.validity.valid) chooseDate(el.value)
  el.value = ui.base
}
</script>
<template>
  <div id="timeInfo">
    <label class="current" title="选择基准日（UTC）"
      ><span id="dateText">{{ ui.base }}</span
      ><AppIcon name="calendar" /><input
        type="date"
        required
        id="date"
        :min="ui.min"
        :max="ui.max"
        :value="ui.base"
        @change="dateChange"
        @blur="dateChange"
        title="选择基准日"
        aria-label="选择基准日 UTC"
    /></label>
    <div class="timeCaption" title="当前地图时间（UTC）">
      <span id="clock">{{ ui.clock }}</span
      ><span id="kind" :class="{ forecast }" :title="forecast && ui.forecast ? runLabel(ui.forecast) : ''">{{
        ui.kind
      }}</span>
    </div>
  </div>
</template>
