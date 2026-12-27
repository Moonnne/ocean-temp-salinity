<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
</script>
<template>
  <aside id="point" class="glass" aria-label="格点分析" hidden>
    <div class="pointHeader">
      <i id="pointIcon"></i>
      <h2 id="pointTitle"></h2>
      <button id="csv" title="导出当前数据" disabled><AppIcon name="download" />导出 CSV</button>
      <button id="clear" title="清除选点 (Esc)" aria-label="清除选点"><AppIcon name="close" /></button>
    </div>
    <p id="pointInfo" role="status"></p>
    <div class="segments" id="tabs">
      <button id="timeTab" title="查看时间序列" aria-controls="pointBody" aria-pressed="true">
        时间序列与预测</button
      ><button id="profileTab" title="查看深度剖面" aria-controls="profile" aria-pressed="false">
        垂向深度剖面
      </button>
    </div>
    <div id="pointViews">
      <section id="profile" hidden>
        <div class="sectionTitle">
          <h3 id="profileTitle"></h3>
          <span id="profileDate"></span>
        </div>
        <p id="profileNote" role="status"></p>
        <svg id="profilePlot" role="img" aria-label="深度剖面"></svg>
      </section>
      <div id="pointBody" hidden>
        <div class="baseline">
          <div>
            <strong id="pointValue"></strong><span id="pointUnit"></span
            ><small id="pointEstimate" hidden>插值</small>
          </div>
          <div class="refDate"><span id="pointSource"></span> · UTC<b id="pointDate"></b></div>
        </div>
        <div class="sectionTitle">
          <h3>历史与预测</h3>
          <span id="chartUnits"></span>
        </div>
        <div id="series">
          <svg
            id="plot"
            role="img"
            aria-label="源场与预报对比，虚线为历史预报，实线为未来预报"
            tabindex="0"
          ></svg>
        </div>
        <div id="keys" aria-label="切换曲线"></div>
        <details id="daily">
          <summary title="查看每日数据">逐日数值<AppIcon name="down" /></summary>
          <div class="scrollTable"><table id="dayTable"></table></div>
        </details>
        <div id="comparison">
          <div class="sectionTitle">
            <h3>预报误差</h3>
            <span id="pairCount"></span>
          </div>
          <p id="run"></p>
          <div class="metrics">
            <div title="平均绝对误差">
              MAE
              <div><b id="mae"></b><span></span></div>
            </div>
            <div title="均方根误差">
              RMSE
              <div><b id="rmse"></b><span></span></div>
            </div>
          </div>
          <details id="errors">
            <summary title="查看逐日误差">误差明细<AppIcon name="down" /></summary>
            <div class="scrollTable">
              <table>
                <thead>
                  <tr>
                    <th>有效时间 UTC</th>
                    <th>预报</th>
                    <th>源场</th>
                    <th>误差</th>
                  </tr>
                </thead>
                <tbody id="rows"></tbody>
              </table>
            </div>
          </details>
        </div>
      </div>
    </div>
  </aside>
  <div id="tooltip" role="tooltip" hidden></div>
</template>
