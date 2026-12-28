<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import type { Line } from '../../analysis/chart'
import { fmt } from '../../ui/format'
defineProps<{ lines: Line[]; dates: string[]; base: number; unit: string }>()
</script>

<template>
  <details id="daily" class="series-details">
    <summary title="查看每日数据">
      <AppIcon name="calendar" />逐日数值<small>UTC · {{ unit }}</small
      ><AppIcon name="down" />
    </summary>
    <ol class="reading-list">
      <li v-for="(date, i) in dates" :key="date" :class="{ 'base-reading': i === base }">
        <header>
          <time :datetime="date">{{ date }}</time
          ><small v-if="i === base">基准日</small>
        </header>
        <dl>
          <div v-for="line in lines" :key="line.key" :style="{ '--curve': line.color }">
            <dt :title="line.title">{{ line.name }}</dt>
            <dd :class="{ unavailable: line.values[i] == null }">{{ fmt(line.values[i]) }}</dd>
          </div>
        </dl>
      </li>
    </ol>
  </details>
</template>
