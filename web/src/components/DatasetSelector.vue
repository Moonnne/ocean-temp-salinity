<script setup lang="ts">
import { useCatalog } from '../stores/catalog'
import { selectDataset } from '../app'
import AppIcon from './common/AppIcon.vue'
import { styles } from '../ui/format'
const catalog = useCatalog()
</script>
<template>
  <div id="dataset" class="segments" role="group" aria-label="数据集">
    <button
      v-for="ds in catalog.directory.entries"
      :key="ds.dataset_id"
      :value="ds.dataset_id"
      :aria-pressed="catalog.dataset === ds.dataset_id"
      :title="'显示' + (styles[ds.variable]?.label ?? ds.variable)"
      @click="selectDataset(ds)"
    >
      <AppIcon :name="styles[ds.variable]?.icon ?? 'layers'" />{{ styles[ds.variable]?.label ?? ds.variable }}
    </button>
  </div>
</template>
