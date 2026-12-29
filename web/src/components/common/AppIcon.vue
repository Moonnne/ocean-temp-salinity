<script setup lang="ts">
import { icon } from '../../ui/icons'
defineProps<{ name: string }>()
</script>
<template>
  <i aria-hidden="true"><component :is="icon(name)" /></i>
</template>
