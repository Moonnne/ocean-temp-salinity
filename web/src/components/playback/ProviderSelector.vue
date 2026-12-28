<script setup lang="ts">
import { useControls } from '../../stores/controls'
import { computed } from 'vue'
import { useCatalog } from '../../stores/catalog'
import { chooseProvider } from '../../app'
import { providerChoices } from '../../ui/dock'
import { providers } from '../../ui/format'

const ui = useControls()
const catalog = useCatalog()
const choices = computed(() => providerChoices(catalog.forecasts))
</script>
<template>
  <div id="sources" :hidden="ui.mode === 'source'">
    <span>预报来源</span>
    <div id="provider" class="segments" role="group" aria-label="预报来源">
      <button
        v-for="p in choices"
        :key="p"
        :style="{ '--provider': 'var(--' + p + ')' }"
        :class="{ ai: p === 'model' }"
        :title="p === 'copernicus' ? 'Copernicus 官方预报' : p === 'model' ? 'AI 模型预测' : '本地算法预测'"
        :aria-pressed="ui.forecast?.provider === p"
        @click="chooseProvider(p)"
      >
        <b v-if="p === 'model'">AI</b> {{ providers[p] }}
      </button>
    </div>
  </div>
</template>
