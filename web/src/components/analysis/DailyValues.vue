<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import type { Line } from '../../analysis/chart'
import { fmt } from '../../ui/format'
defineProps<{ lines: Line[]; dates: string[]; base: number }>()
</script>
<template>
  <details id="daily">
    <summary title="查看每日数据">逐日数值<AppIcon name="down" /></summary>
    <div class="scrollTable">
      <table id="dayTable">
        <thead>
          <tr>
            <th>日期 UTC</th>
            <th v-for="line in lines" :key="line.key">{{ line.name }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(date, i) in dates" :key="date" :class="{ baseDay: i === base }">
            <td>{{ date }}</td>
            <td v-for="line in lines" :key="line.key">{{ fmt(line.values[i]) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </details>
</template>
