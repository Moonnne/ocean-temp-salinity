<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import { useLayers } from '../../ui/layers'
const layers = useLayers()
</script>
<template>
  <div class="tools" role="group" aria-label="地图叠加层">
    <label
      ><input type="checkbox" id="contours" v-model="layers.contours" title="切换等值线" /><AppIcon
        name="waves"
      />等值线</label
    >
    <label
      ><input type="checkbox" id="names" v-model="layers.names" title="切换地名" /><AppIcon
        name="place"
      />地名</label
    >
    <label
      ><input type="checkbox" id="lines" v-model="layers.lines" title="切换经纬网" /><AppIcon
        name="grid"
      />经纬网</label
    >
  </div>
</template>
