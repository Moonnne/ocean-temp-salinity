<script setup lang="ts">
import { useControls } from '../../stores/controls'
import ChoiceMenu from '../common/ChoiceMenu.vue'
const ui = useControls()
function reset() {
  ui.spin = !matchMedia('(prefers-reduced-motion: reduce)').matches
  ui.velocity = 1
  ui.westward = false
}
</script>
<template>
  <section>
    <details class="spin-settings">
      <summary>三维地球</summary>
      <div class="row">
        自动旋转<button
          type="button"
          role="switch"
          aria-label="自动旋转"
          :aria-checked="ui.spin"
          @click="ui.spin = !ui.spin"
        >
          <span />
        </button>
      </div>
      <div class="row">
        旋转方向<ChoiceMenu
          field
          label="旋转方向"
          :model-value="ui.westward ? 'west' : 'east'"
          :choices="{ east: '向东', west: '向西' }"
          @update:model-value="ui.westward = $event === 'west'"
        />
      </div>
      <label class="row"
        >转速<input type="range" v-model.number="ui.velocity" min=".25" max="6" step=".25" /><output
          >{{ ui.velocity }}°/s</output
        ></label
      >
      <button type="button" @click="reset">恢复默认</button>
    </details>
  </section>
</template>
