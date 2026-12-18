import path from 'node:path'
import { fileURLToPath } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

const projectRoot = path.dirname(fileURLToPath(import.meta.url))

const HEALTHZ_BODY = JSON.stringify({ status: 'ok', service: 'nemesisx-web' })

/**
 * Milestone 0：dev / preview 服务器内置 /healthz，
 * 让前端骨架不依赖 Control Plane 启动也能通过健康检查验收。
 */
function healthzPlugin(): Plugin {
  const middleware = (
    req: { method?: string },
    res: {
      statusCode: number
      setHeader: (name: string, value: string) => void
      end: (body?: string) => void
    },
  ): void => {
    const method = req.method ?? 'GET'
    if (method !== 'GET' && method !== 'HEAD') {
      res.statusCode = 405
      res.setHeader('Content-Type', 'application/json; charset=utf-8')
      res.end(JSON.stringify({ detail: 'method not allowed' }))
      return
    }
    res.statusCode = 200
    res.setHeader('Content-Type', 'application/json; charset=utf-8')
    res.setHeader('Cache-Control', 'no-store')
    res.end(method === 'HEAD' ? undefined : HEALTHZ_BODY)
  }

  return {
    name: 'nemesisx-healthz',
    configureServer(server) {
      server.middlewares.use('/healthz', middleware)
    },
    configurePreviewServer(server) {
      server.middlewares.use('/healthz', middleware)
    },
  }
}

export default defineConfig({
  plugins: [react(), tailwindcss(), healthzPlugin()],
  resolve: {
    alias: {
      '@': path.resolve(projectRoot, 'src'),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
    strictPort: true,
  },
})
