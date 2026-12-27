<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import DatasetSelector from './DatasetSelector.vue'
</script>
<template>
  <div id="layers">
    <button
      id="layerToggle"
      title="展开图层"
      class="glass"
      aria-controls="options"
      aria-expanded="true"
      hidden
    >
      <AppIcon name="layers" />图层<AppIcon name="right" />
    </button>
    <aside id="options" class="glass" aria-label="图层设置">
      <div class="panelTitle">
        <AppIcon name="layers" />图层工作台
        <button
          id="info"
          aria-label="图层详情"
          title="图层详情"
          aria-controls="layerInfo"
          aria-expanded="false"
        >
          <AppIcon name="info" />
        </button>
        <button id="close" title="收起图层" aria-label="收起图层设置"><AppIcon name="minus" /></button>
      </div>
      <DatasetSelector />
      <div id="layerInfo" hidden></div>
      <div class="tools" role="group" aria-label="地图叠加层">
        <label
          ><input type="checkbox" id="contours" title="切换等值线" checked /><AppIcon
            name="waves"
          />等值线</label
        >
        <label
          ><input type="checkbox" id="names" title="切换地名" checked /><AppIcon name="place" />地名</label
        >
        <label
          ><input type="checkbox" id="lines" title="切换经纬网" checked /><AppIcon name="grid" />经纬网</label
        >
      </div>
      <section id="legend" aria-label="色标">
        <div class="legendTitle"><span id="variable"></span><span id="unit"></span></div>
        <div id="ramp"></div>
        <div id="ticks"></div>
        <div class="pair">
          <label>下限<input id="low" title="色标最小值" type="number" step="any" /></label
          ><label>上限<input id="high" title="色标最大值" type="number" step="any" /></label>
        </div>
      </section>
      <div class="pair paletteRow">
        <div>
          科学色表<button
            id="paletteButton"
            title="选择色表"
            aria-expanded="false"
            aria-controls="palettes"
          ></button>
          <div id="palettes" hidden></div>
          <select id="palette" aria-label="科学色表" hidden></select>
        </div>
        <label
          >颜色分级<span class="select"
            ><select id="steps" title="色阶数量">
              <option title="连续" value="256">连续</option>
              <option title="6 级" value="6">6 级</option>
              <option title="12 级" value="12">12 级</option>
              <option title="24 级" value="24">24 级</option>
            </select></span
          ></label
        >
      </div>
      <label class="opacity"
        >不透明度<output id="percent" for="opacity">100%</output
        ><input id="opacity" title="调整不透明度" type="range" min="0" max="100" value="100"
      /></label>
      <div class="segments" id="smoothing">
        <button id="smooth" title="平滑网格" aria-pressed="true"><AppIcon name="waves" />平滑流场</button
        ><button id="raw" title="显示格点" aria-pressed="false"><AppIcon name="grid" />原生格点</button>
      </div>
    </aside>
  </div>
  <section id="rail" aria-label="深度" hidden>
    <div class="depthShell glass">
      <button
        id="depthToggle"
        aria-controls="depthPanel"
        aria-expanded="true"
        aria-label="收起深度条"
        title="收起深度条"
      >
        <AppIcon name="layers" /><AppIcon name="down" />
      </button>
      <div id="depthPanel">
        <label>深度 (m)<select id="depth" title="选择深度" aria-label="深度（米）"></select></label>
        <div
          id="depthTrack"
          title="拖动换层"
          role="slider"
          aria-orientation="vertical"
          aria-label="水深（米）"
          tabindex="0"
        ></div>
      </div>
    </div>
  </section>
</template>
