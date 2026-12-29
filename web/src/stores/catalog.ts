import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import type { Directory } from '../data/catalog'

// Keep the last successful catalog and ETags together. Grid buffers stay in the renderer.
export const useCatalog = defineStore('catalog', () => {
  const directory = shallowRef<Directory>({
    sources: [],
    forecasts: [],
    tag: null,
    sourceTag: null,
    entries: [],
    warning: '',
  })
  const dataset = ref('')
  const ready = ref(false)
  const find = (id = dataset.value, dir = directory.value) => dir.entries.find((d) => d.dataset_id === id)
  const hasSource = (dir = directory.value) => dir.sources.some((d) => d.dataset_id === dataset.value)
  const forecasts = computed(() => directory.value.forecasts.filter((d) => d.dataset_id === dataset.value))
  return { directory, dataset, ready, find, hasSource, forecasts }
})
