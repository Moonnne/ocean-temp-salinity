<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import { useControls } from '../../stores/controls'
import ChoiceMenu from '../common/ChoiceMenu.vue'
import PlaybackDate from './PlaybackDate.vue'
import { playbackRates } from '../../data/types'
import { player } from '../../app'
import { computed } from 'vue'

const ui = useControls()
const count = computed(() => ui.seq.times.length)
const rateOrder = playbackRates.map(String)
const rates = Object.fromEntries(rateOrder.map((rate) => [rate, rate + '×']))
</script>
<template>
  <div id="transport">
    <button
      id="prev"
      title="上一帧"
      aria-label="上一帧"
      :disabled="ui.index <= 0"
      @click="player.seek(ui.index - 1)"
    >
      <AppIcon name="prev" />
    </button>
    <button
      id="play"
      :title="ui.playing ? '暂停' : '播放'"
      :aria-label="ui.playing ? '暂停' : '播放'"
      :disabled="count < 2"
      @click="player.toggle"
    >
      <AppIcon :name="ui.playing ? 'pause' : 'play'" />
    </button>
    <button
      id="next"
      title="下一帧"
      aria-label="下一帧"
      :disabled="ui.index >= count - 1"
      @click="player.seek(ui.index + 1)"
    >
      <AppIcon name="next" />
    </button>
    <button
      id="loop"
      aria-label="循环播放"
      :title="ui.loop ? '关闭循环' : '开启循环'"
      :aria-pressed="ui.loop"
      @click="player.loop"
    >
      <AppIcon name="repeat" />
    </button>
    <ChoiceMenu
      id="speed"
      label="播放倍速"
      compact
      side="top"
      :choices="rates"
      :order="rateOrder"
      :model-value="ui.speed"
      @update:model-value="player.speed"
    />
    <PlaybackDate />
  </div>
</template>
