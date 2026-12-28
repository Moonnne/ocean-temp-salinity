import { checkAtlas } from './tools/check-atlas.mjs'
import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode, command, isPreview }) => {
  checkAtlas()
  const env = loadEnv(mode, '.', 'VITE_')
  const target = env.VITE_API_TARGET || 'http://127.0.0.1:8000'
  const proxy = { '/api/v1': target }
  return {
    plugins: [vue()],
    base: command === 'build' || isPreview ? '/dashboard/' : '/',
    publicDir: 'maps',
    server: { proxy },
    preview: { proxy },
    build: {
      outDir: 'dist',
      emptyOutDir: false,
      assetsInlineLimit: 0,
      // Keep the map engine cacheable across UI-only releases.
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (id.includes('/node_modules/ol/')) return 'openlayers'
          },
        },
      },
    },
  }
})
