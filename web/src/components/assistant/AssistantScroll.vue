<script setup lang="ts">
import { ScrollAreaRoot, ScrollAreaViewport, ScrollAreaScrollbar, ScrollAreaThumb } from 'reka-ui'
</script>
<template>
  <ScrollAreaRoot type="auto" class="chat-scroll">
    <ScrollAreaViewport class="chat-scroll-view"><slot /></ScrollAreaViewport>
    <ScrollAreaScrollbar orientation="vertical" class="chat-track">
      <ScrollAreaThumb class="chat-thumb" />
    </ScrollAreaScrollbar>
  </ScrollAreaRoot>
</template>
<style>
.chat-scroll {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.chat-scroll-view {
  width: 100%;
  height: 100%;
  overscroll-behavior: contain;
}
.chat-scroll-view > div {
  min-height: 100%;
  display: flex;
  flex-direction: column;
}
.chat-track {
  display: flex;
  width: 12px;
  touch-action: none;
  user-select: none;
  padding: 6px 4px;
}
.chat-thumb {
  flex: 1;
  position: relative;
  background: color-mix(in srgb, var(--text-2) 46%, transparent);
  border-radius: 12px;
  transition: background 0.16s;
}
.chat-track:hover .chat-thumb,
.chat-track:active .chat-thumb {
  background: var(--accent);
}
</style>
