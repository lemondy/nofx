import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const backendPort =
  process.env.QORA_BACKEND_PORT || process.env.NOFX_BACKEND_PORT || '8080'
const apiProxyTarget =
  process.env.VITE_API_PROXY_TARGET || `http://127.0.0.1:${backendPort}`
const frontendPort = Number(
  process.env.QORA_FRONTEND_PORT || process.env.NOFX_FRONTEND_PORT || '3000'
)

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('/node_modules/recharts/')) return 'charts'
          if (id.includes('/node_modules/d3-')) return 'chart-math'
          if (id.includes('/node_modules/katex/')) return 'math'
          if (id.includes('/node_modules/lightweight-charts/')) return 'candles'
          if (
            id.includes('/node_modules/framer-motion/') ||
            id.includes('/node_modules/motion-dom/') ||
            id.includes('/node_modules/motion-utils/')
          )
            return 'motion'
          if (
            id.includes('/node_modules/react/') ||
            id.includes('/node_modules/react-dom/') ||
            id.includes('/node_modules/scheduler/')
          )
            return 'react'
        },
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: frontendPort,
    proxy: {
      '/api': {
        target: apiProxyTarget,
        changeOrigin: true,
      },
    },
  },
})
