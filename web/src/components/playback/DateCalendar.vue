<script setup lang="ts">
import {
  CalendarRoot,
  CalendarHeader,
  CalendarHeading,
  CalendarPrev,
  CalendarNext,
  CalendarGrid,
  CalendarCell,
  CalendarCellTrigger,
} from 'reka-ui'
import { parseDate } from '@internationalized/date'
import AppIcon from '../common/AppIcon.vue'
defineProps<{ day: string; min: string; max: string }>()
const emit = defineEmits<{ select: [day: string] }>()
</script>
<template>
  <CalendarRoot
    v-slot="{ grid }"
    locale="zh-CN"
    :week-starts-on="1"
    :model-value="parseDate(day)"
    :min-value="parseDate(min)"
    :max-value="parseDate(max)"
    prevent-deselect
    initial-focus
    @update:model-value="(value) => value && emit('select', value.toString())"
  >
    <CalendarHeader class="calendar-heading">
      <CalendarPrev title="上个月"><AppIcon name="back" /></CalendarPrev>
      <CalendarHeading />
      <CalendarNext title="下个月"><AppIcon name="right" /></CalendarNext>
    </CalendarHeader>
    <CalendarGrid v-for="month in grid" :key="month.value.toString()">
      <thead>
        <tr>
          <th v-for="weekday in '一二三四五六日'" :key="weekday" scope="col">{{ weekday }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="week in month.rows" :key="week[0].toString()">
          <CalendarCell v-for="cell in week" :key="cell.toString()" :date="cell">
            <CalendarCellTrigger :day="cell" :month="month.value" :data-date="cell.toString()">{{
              cell.day
            }}</CalendarCellTrigger>
          </CalendarCell>
        </tr>
      </tbody>
    </CalendarGrid>
  </CalendarRoot>
</template>
<style scoped>
.calendar-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-weight: 600;
}
.calendar-heading button,
[data-date] {
  width: 100%;
  height: 36px;
  display: grid;
  place-items: center;
  border-radius: var(--pill);
  cursor: pointer;
}
.calendar-heading button {
  width: 36px;
}
[data-disabled],
button:disabled,
[data-outside-view] {
  opacity: 0.36;
  cursor: default;
}
table {
  width: 100%;
  table-layout: fixed;
  border-spacing: 1px;
}
th,
td {
  padding: 0;
  text-align: center;
  border: 0;
}
th {
  color: var(--text-2);
  font-size: 12px;
  height: 26px;
}
[data-date]:hover:not([data-disabled]) {
  background: var(--accent-soft);
}
[data-date][data-selected] {
  background: var(--accent);
  color: var(--bg-void);
}
</style>
