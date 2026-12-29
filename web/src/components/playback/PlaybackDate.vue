<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import { useControls } from '../../stores/controls'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent } from 'reka-ui'
import { ref, defineAsyncComponent, computed } from 'vue'
import { chooseDate } from '../../app'
import { runLabel } from '../../ui/format'

const ui = useControls()
const forecast = computed(() => ui.index >= ui.seq.split)
const DateCalendar = defineAsyncComponent(() => import('./DateCalendar.vue'))
const open = ref(false)
function select(day: string) {
  open.value = false
  if (day !== ui.base) chooseDate(day)
}
</script>
<template>
  <div id="timeInfo">
    <PopoverRoot v-model:open="open">
      <PopoverTrigger id="date" class="current" title="选择基准日（UTC）" aria-label="选择基准日 UTC"
        ><span id="dateText">{{ ui.base }}</span
        ><AppIcon name="calendar"
      /></PopoverTrigger>
      <PopoverPortal>
        <PopoverContent
          class="date-popover"
          aria-label="基准日 UTC"
          side="top"
          :side-offset="14"
          :collision-padding="10"
          @escape-key-down="$event.stopPropagation()"
        >
          <DateCalendar v-if="ui.min && ui.max" :day="ui.base" :min="ui.min" :max="ui.max" @select="select" />
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>
    <div class="timeCaption" title="当前地图时间（UTC）">
      <span id="clock">{{ ui.clock }}</span
      ><span id="kind" :class="{ forecast }" :title="forecast && ui.forecast ? runLabel(ui.forecast) : ''">{{
        ui.kind
      }}</span>
    </div>
  </div>
</template>
