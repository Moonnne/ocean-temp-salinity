<script setup lang="ts">
import AppIcon from './common/AppIcon.vue'
</script>
<template>
  <aside id="management" class="glass" aria-label="管理" hidden>
    <div class="panelTitle">
      <AppIcon name="gear" />管理<button id="closeManage" title="关闭管理" aria-label="关闭管理">
        <AppIcon name="close" />
      </button>
    </div>
    <form id="upload">
      <h3>上传 NetCDF</h3>
      <fieldset id="fileControls" disabled>
        <label class="row"
          >文件分类<span class="select"
            ><select id="uploadDataset" title="选择文件分类" required></select></span
        ></label>
        <label id="drop" title="拖入或选择文件">
          <input id="uploadFile" title="选择 NetCDF 文件" type="file" aria-label="选择 NetCDF 文件" />
          <AppIcon name="upload" />
          <span id="fileName">拖拽文件到此处，或<b>点击选择</b></span>
          <small id="fileSize">单个 NetCDF 文件</small>
        </label>
        <button type="submit" id="submitUpload" title="开始上传" disabled>上传文件</button>
      </fieldset>
      <ol id="stepsUpload" aria-label="上传进度" hidden>
        <li>上传</li>
        <li>排队</li>
        <li>预处理</li>
        <li>发布</li>
      </ol>
      <output id="uploadStatus" role="status"></output>
    </form>
    <section id="settings">
      <h3>时间与预报</h3>
      <label class="row"
        >时间轴内容<span class="select"><select id="mode" title="选择时间轴内容"></select></span
      ></label>
      <div id="forecast">
        <label class="row"
          >预报方法<span class="select"><select id="method"></select></span
        ></label>
      </div>
      <p id="coverage"></p>
    </section>
    <div class="secondary">
      <button id="refresh" title="刷新数据目录"><AppIcon name="refresh" />刷新目录</button>
      <button id="reset" title="恢复默认设置"><AppIcon name="reset" />重置视野与参数</button>
    </div>
  </aside>
</template>
