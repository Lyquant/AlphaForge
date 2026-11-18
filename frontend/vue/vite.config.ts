import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

// The dev proxy target can be pointed at another backend (API_TARGET) without
// editing this file — useful when a second instance runs on a spare port.
const apiTarget = process.env.API_TARGET || 'http://localhost:8200'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  server: {
    port: 3001,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
        cookieDomainRewrite: {
          '*': 'localhost',
        },
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
})
