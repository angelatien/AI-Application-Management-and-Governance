import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 部署在根路徑,base 維持 '/';dev 時 /api 走 proxy 到本機後端 (:8002 FAKE_MODELS=1)。
export default defineConfig({
  base: '/',
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://localhost:8002',
        changeOrigin: true,
      },
    },
  },
})
