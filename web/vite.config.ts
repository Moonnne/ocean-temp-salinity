import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode, command, isPreview }) => {
  const env = loadEnv(mode, '.', 'VITE_')
  const target = env.VITE_API_TARGET || 'http://127.0.0.1:7891'
  const proxy = { '/api/v1': target }
  return {
    base: command === 'build' || isPreview ? '/dashboard/' : '/',
    publicDir: 'maps',
    server: { proxy },
    preview: { proxy },
    build: { outDir: 'dist', emptyOutDir: false, assetsInlineLimit: 0 },
  }
})
