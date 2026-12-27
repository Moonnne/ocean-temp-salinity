<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
import DatasetSelector from './DatasetSelector.vue'
import { ref } from 'vue'
import { onClickOutside } from '@vueuse/core'
import DepthSelector from './DepthSelector.vue'
import { useControls } from '../stores/controls'
import { useLayers } from '../ui/layers'
import { panel } from '../app'
const ui = useControls(),
  layers = useLayers()
const info = ref(false),
  open = ref(false),
  picker = ref<HTMLElement>(),
  trigger = ref<HTMLButtonElement>()
onClickOutside(picker, () => (open.value = false))
function close() {
  open.value = false
  trigger.value?.focus()
}
function collapse() {
  open.value = false
  panel(false)
}
function setPalette(name: string) {
  layers.palette = name
  close()
}
</script>
<template>
  <div id="layers">
    <button
      id="layerToggle"
      title="展开图层"
      class="glass"
      aria-controls="options"
      :aria-expanded="ui.options"
      :hidden="ui.options"
      @click="panel(true)"
    >
      <AppIcon name="layers" />图层<AppIcon name="right" />
    </button>
    <aside id="options" :hidden="!ui.options" class="glass" aria-label="图层设置">
      <div class="panelTitle">
        <AppIcon name="layers" />图层工作台
        <button
          id="info"
          aria-label="图层详情"
          :title="info ? '收起详情' : '图层详情'"
          @click="info = !info"
          aria-controls="layerInfo"
          :aria-expanded="info"
        >
          <AppIcon name="info" />
        </button>
        <button id="close" @click="collapse" title="收起图层" aria-label="收起图层设置">
          <AppIcon name="minus" />
        </button>
      </div>
      <DatasetSelector />
      <div id="layerInfo" :hidden="!info"></div>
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
      <section id="legend" aria-label="色标">
        <div class="legendTitle"><span id="variable"></span><span id="unit"></span></div>
        <div id="ramp" :style="{ background: layers.scale?.gradient }"></div>
        <div id="ticks">
          <template v-if="layers.scale"
            ><span v-for="i in 5" :key="i">{{
              (layers.scale.minimum + ((layers.scale.maximum - layers.scale.minimum) * (i - 1)) / 4).toFixed(
                2,
              )
            }}</span></template
          >
        </div>
        <div class="pair">
          <label
            >下限<input id="low" v-model="layers.low" title="色标最小值" type="number" step="any" /></label
          ><label
            >上限<input id="high" v-model="layers.high" title="色标最大值" type="number" step="any"
          /></label>
        </div>
        <small role="alert" v-if="layers.error">{{ layers.error }}</small>
      </section>
      <div class="pair paletteRow">
        <div ref="picker" @keydown.esc.stop.prevent="close">
          科学色表<button
            ref="trigger"
            id="paletteButton"
            title="选择色表"
            :aria-expanded="open"
            aria-controls="palettes"
            @click="open = !open"
          >
            <span :style="{ background: layers.gradients[layers.palette] }"></span>{{ layers.palette
            }}<AppIcon name="down" />
          </button>
          <div id="palettes" :hidden="!open">
            <button
              v-for="(gradient, name) in layers.gradients"
              :key="name"
              :aria-pressed="layers.palette === name"
              :title="'使用 ' + name"
              @click="setPalette(String(name))"
            >
              <span :style="{ background: gradient }"></span>{{ name }}
            </button>
          </div>
        </div>
        <label
          >颜色分级<span class="select"
            ><select id="steps" v-model="layers.steps" title="色阶数量">
              <option title="连续" value="256">连续</option>
              <option title="6 级" value="6">6 级</option>
              <option title="12 级" value="12">12 级</option>
              <option title="24 级" value="24">24 级</option>
            </select></span
          ></label
        >
      </div>
      <label class="opacity"
        >不透明度<output id="percent" for="opacity">{{ layers.opacity }}%</output
        ><input id="opacity" v-model="layers.opacity" title="调整不透明度" type="range" min="0" max="100"
      /></label>
      <div class="segments" id="smoothing">
        <button id="smooth" title="平滑网格" :aria-pressed="layers.smooth" @click="layers.smooth = true">
          <AppIcon name="waves" />平滑流场</button
        ><button id="raw" title="显示格点" :aria-pressed="!layers.smooth" @click="layers.smooth = false">
          <AppIcon name="grid" />原生格点
        </button>
      </div>
    </aside>
  </div>
  <DepthSelector />
</template>
