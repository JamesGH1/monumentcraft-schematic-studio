import { defineConfig } from 'vite'

export default defineConfig({
  publicDir: '../../assets',
  build: { target: 'es2024', modulePreload: { polyfill: false }, chunkSizeWarningLimit: 700 },
  worker: { format: 'es' },
})
