<script setup lang="ts">
import InfoTip from '../common/InfoTip.vue'
import ChoiceMenu from '../common/ChoiceMenu.vue'
import { computed } from 'vue'
import { chooseProvider, chooseMode } from '../../app'
import type { Mode } from '../../data/types'
import { useControls } from '../../stores/controls'
const ui = useControls()

const modes = computed(() => Object.fromEntries(ui.modes))
const methods = computed(() => Object.fromEntries(ui.methods.map((m) => [m.id, m.label])))
function changeMode(id: string) {
  chooseMode(id as Mode)
}
function changeMethod(id: string) {
  if (ui.forecast) chooseProvider(ui.forecast.provider, id)
}
</script>
<template>
  <section id="settings">
    <h3 class="info-heading">
      时间与预报<InfoTip label="数据覆盖">{{ ui.coverage }}</InfoTip>
    </h3>
    <div class="row">
      时间轴内容<ChoiceMenu
        field
        id="mode"
        label="选择时间轴内容"
        :disabled="ui.busy"
        :choices="modes"
        :model-value="ui.mode"
        @update:model-value="changeMode"
      />
    </div>
    <div id="forecast" :hidden="ui.mode === 'source'">
      <div class="row">
        预报方法<ChoiceMenu
          field
          id="method"
          label="选择预报方法"
          :disabled="ui.busy"
          :choices="methods"
          :model-value="ui.forecast?.method ?? ''"
          @update:model-value="changeMethod"
        />
      </div>
    </div>
  </section>
</template>
