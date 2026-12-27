<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
</script>
<template>
  <button
    id="dockToggle"
    class="glass"
    aria-controls="dock"
    aria-expanded="true"
    aria-label="收起时间轴"
    title="收起时间轴"
  >
    <AppIcon name="down" />
  </button>
  <footer id="dock" class="glass" aria-label="时间与预报">
    <div id="transport">
      <button id="prev" title="上一帧" aria-label="上一帧" disabled><AppIcon name="prev" /></button>
      <button id="play" title="播放" disabled aria-label="播放"><AppIcon name="play" /></button>
      <button id="next" title="下一帧" aria-label="下一帧" disabled><AppIcon name="next" /></button>
      <button id="loop" aria-label="循环播放" title="开启循环" aria-pressed="false">
        <AppIcon name="repeat" />
      </button>
      <select id="speed" aria-label="播放倍速" title="播放倍速">
        <option title="0.25×" value="0.25">0.25×</option>
        <option title="0.5×" value="0.5">0.5×</option>
        <option title="1×" value="1" selected>1×</option>
        <option title="2×" value="2">2×</option>
        <option title="5×" value="5">5×</option>
      </select>
      <div id="timeInfo">
        <label class="current" title="选择基准日（UTC）"
          ><span id="dateText">—</span><AppIcon name="calendar" /><input
            type="date"
            required
            id="date"
            title="选择基准日"
            aria-label="选择基准日 UTC"
        /></label>
        <div class="timeCaption" title="当前地图时间（UTC）">
          <span id="clock">UTC</span><span id="kind">源场</span>
        </div>
      </div>
    </div>
    <section class="timeline" aria-label="时间轴">
      <div id="track">
        <div id="past"></div>
        <div id="future"></div>
        <div id="ruler"></div>
        <div id="marks"></div>
        <span id="baseMark" hidden>基准日</span><span id="thumb"></span>
      </div>
      <input
        id="timeline"
        title="拖动切换日期"
        type="range"
        min="0"
        max="0"
        step="1"
        value="0"
        disabled
        aria-label="时间轴 UTC"
      />
    </section>
    <div id="sources">
      <span>预报来源</span>
      <div id="provider" class="segments" role="group" aria-label="预报来源"></div>
    </div>
  </footer>
  <span id="timeTip" role="tooltip" hidden></span>
</template>
