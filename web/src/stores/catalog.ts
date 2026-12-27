import { defineStore } from 'pinia'
import { ref, shallowRef } from 'vue'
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
  return { directory, dataset, ready }
})
