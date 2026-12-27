<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import { useControls } from '../stores/controls'
import { useCatalog } from '../stores/catalog'
import { computed, ref, watch, nextTick } from 'vue'
import { useElementSize, useEventListener } from '@vueuse/core'
import { chooseDate, chooseProvider, player, toggleDock } from '../app'
import { marks, pos, providerChoices } from '../ui/dock'
import { runLabel, providers } from '../ui/format'
import ChoiceMenu from './common/ChoiceMenu.vue'
const ui = useControls(),
  catalog = useCatalog()
const rates: Record<string, string> = { '0.25': '0.25×', '0.5': '0.5×', '1': '1×', '2': '2×', '5': '5×' }
const track = ref<HTMLElement>(),
  tip = ref<HTMLElement>(),
  toggle = ref<HTMLElement>()
const count = computed(() => ui.seq.times.length)
const { width } = useElementSize(track)
const stride = computed(() =>
  Math.max(
    1,
    Math.ceil(
      ((count.value - 1) * (track.value ? parseFloat(getComputedStyle(track.value).fontSize) : 14) * 3.8) /
        Math.max(width.value, 1),
    ),
  ),
)
const ticks = computed(() => marks(count.value, stride.value))
const marker = computed(() => ui.seq.times.findIndex((t) => t.slice(0, 10) === ui.base))
const choices = computed(() => providerChoices(catalog.forecasts))
const forecast = computed(() => ui.index >= ui.seq.split)
const stamp = (i: number) => ui.seq.times[i]?.slice(0, 16).replace('T', ' ') + ' UTC'
function dateChange(event: Event) {
  const el = event.target as HTMLInputElement
  if (event.type === 'change' && el.value && el.validity.valid) chooseDate(el.value)
  el.value = ui.base
}
const hover = ref(-1)
function fold() {
  dismiss()
  toggleDock()
}
function dismiss() {
  hover.value = -1
}
watch(() => ui.seq, dismiss)
useEventListener(window, 'resize', dismiss)
async function preview(e: PointerEvent) {
  const n = count.value - 1
  if (n < 1 || !track.value) return
  const rect = track.value.getBoundingClientRect()
  hover.value = Math.max(0, Math.min(n, Math.round(((e.clientX - rect.left) * n) / rect.width)))
  await nextTick()
  if (!tip.value || !toggle.value || hover.value < 0) return
  const inset = tip.value.offsetWidth / 2 + 6
  tip.value.style.left =
    Math.max(inset, Math.min(innerWidth - inset, rect.left + (hover.value / n) * rect.width)) + 'px'
  tip.value.style.top =
    Math.min(rect.top - 46, toggle.value.getBoundingClientRect().top - 6) - tip.value.offsetHeight + 'px'
}
</script>
<template>
  <button
    id="dockToggle"
    ref="toggle"
    @click="fold"
    class="glass"
    aria-controls="dock"
    :aria-expanded="!ui.dockClosed"
    :aria-label="ui.dockClosed ? '展开时间轴' : '收起时间轴'"
    :title="ui.dockClosed ? '展开时间轴' : '收起时间轴'"
    :disabled="ui.busy"
  >
    <AppIcon name="down" />
  </button>
  <footer
    id="dock"
    :aria-busy="ui.busy"
    :inert="ui.busy || ui.dockClosed"
    class="glass"
    aria-label="时间与预报"
  >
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
        :order="['0.25', '0.5', '1', '2', '5']"
        :model-value="ui.speed"
        @update:model-value="player.speed"
      />
      <div id="timeInfo">
        <label class="current" title="选择基准日（UTC）"
          ><span id="dateText">{{ ui.base }}</span
          ><AppIcon name="calendar" /><input
            type="date"
            required
            id="date"
            :min="ui.min"
            :max="ui.max"
            :value="ui.base"
            @change="dateChange"
            @blur="dateChange"
            title="选择基准日"
            aria-label="选择基准日 UTC"
        /></label>
        <div class="timeCaption" title="当前地图时间（UTC）">
          <span id="clock">{{ ui.clock }}</span
          ><span
            id="kind"
            :class="{ forecast }"
            :title="forecast && ui.forecast ? runLabel(ui.forecast) : ''"
            >{{ ui.kind }}</span
          >
        </div>
      </div>
    </div>
    <section class="timeline" aria-label="时间轴">
      <div
        id="track"
        ref="track"
        :style="{ '--split': ui.seq.split === count ? '100%' : pos(Math.max(0, ui.seq.split - 1), count) }"
      >
        <div id="past"></div>
        <div id="future"></div>
        <div id="ruler" :style="{ backgroundSize: (25 * stride) / Math.max(1, count - 1) + '% 100%' }"></div>
        <div id="marks">
          <span
            v-for="i in ticks"
            :data-index="i"
            :key="i"
            :class="{ selected: i === ui.index }"
            :style="{ left: pos(i, count) }"
            >{{ ui.seq.times[i].slice(5, 10).replace('-', '/') }}</span
          >
        </div>
        <span id="baseMark" :hidden="marker < 0" :style="{ left: pos(marker, count) }">基准日</span
        ><span id="thumb"></span>
      </div>
      <input
        id="timeline"
        title="拖动切换日期"
        type="range"
        min="0"
        :max="Math.max(0, count - 1)"
        step="1"
        :value="Math.max(0, ui.index)"
        :disabled="count < 2"
        aria-label="时间轴 UTC"
        :aria-valuetext="ui.index < 0 ? '缺测' : stamp(ui.index) + ' · ' + (forecast ? '预报' : '源场')"
        @input="player.scrub(($event.target as HTMLInputElement).valueAsNumber)"
        @change="player.commit(($event.target as HTMLInputElement).valueAsNumber)"
        @pointermove="preview"
        @blur="dismiss"
        @pointerleave="dismiss"
        @pointercancel="dismiss"
        @pointerup="$event.pointerType !== 'mouse' && dismiss()"
      />
    </section>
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
  </footer>
  <span id="timeTip" ref="tip" role="tooltip" :hidden="hover < 0">{{ hover < 0 ? '' : stamp(hover) }}</span>
</template>
