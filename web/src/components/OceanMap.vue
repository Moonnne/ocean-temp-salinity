<template>
  <main id="stage" aria-label="海洋温盐地图">
    <div id="map" tabindex="0" aria-label="拖动平移，滚轮缩放，点击固定格点"></div>
    <div id="mapLayers">
      <canvas id="gpu" hidden></canvas><canvas id="raster"></canvas><canvas id="curves"></canvas
      ><canvas id="overlay"></canvas>
    </div>
    <div
      id="globe"
      hidden
      tabindex="0"
      role="region"
      aria-label="三维地球，拖动旋转，滚轮放大或按回车展开地图"
    >
      <canvas id="stars"></canvas><canvas id="planet"></canvas><canvas id="planetLabels"></canvas>
    </div>
    <div id="pin" hidden></div>
  </main>
</template>
