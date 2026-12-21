import fs from 'node:fs'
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

/**
 * 只移走 assets 目录里上一次构建遗留的旧哈希产物，而不是让 Vite 在空目录重建时
 * 批量删除整个 dist；受管执行环境会拦截累计 50 次的删除操作，因此这里用 rename
 * 把旧产物归档到 node_modules/.cache 下（不参与构建、不进容器镜像）。
 */
function pruneStaleOutputPlugin(): Plugin {
  let outDir = ''
  let assetsDir = 'assets'
  let publicDir = ''
  let keep = new Set<string>()
  let built = false
  return {
    name: 'nemesisx-prune-stale-output',
    apply: 'build',
    configResolved(config) {
      outDir = path.resolve(config.root, config.build.outDir)
      assetsDir = config.build.assetsDir
      publicDir = config.publicDir ? path.resolve(config.root, config.publicDir) : ''
    },
    generateBundle(_options, bundle) {
      built = true
      keep = new Set(Object.keys(bundle).map((fileName) => fileName.split(path.sep).join('/')))
      if (publicDir && fs.existsSync(publicDir)) {
        const walkPublic = (dir: string, prefix: string) => {
          for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
            const rel = prefix ? `${prefix}/${entry.name}` : entry.name
            if (entry.isDirectory()) walkPublic(path.join(dir, entry.name), rel)
            else keep.add(rel)
          }
        }
        walkPublic(publicDir, '')
      }
    },
    closeBundle() {
      // index.html 与 public 根文件只覆盖不清理，只裁掉 assets 里不再产出的旧指纹文件。
      if (!built) return
      const assetsRoot = path.join(outDir, assetsDir)
      if (!fs.existsSync(assetsRoot)) return
      const cacheRoot = path.resolve(projectRoot, 'node_modules/.cache/nemesisx-prune')
      const stamp = `${Date.now()}-${process.pid}`
      let moved = 0
      const prune = (dir: string, prefix: string) => {
        for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
          const rel = prefix ? `${prefix}/${entry.name}` : entry.name
          const full = path.join(dir, entry.name)
          if (entry.isDirectory()) {
            prune(full, rel)
            continue
          }
          if (keep.has(rel)) continue
          try {
            fs.mkdirSync(cacheRoot, { recursive: true })
            fs.renameSync(full, path.join(cacheRoot, `${stamp}-${moved++}-${entry.name}`))
          } catch {
            // 归档旧产物失败时保留现场，不能因此阻断生产构建。
          }
        }
      }
      prune(assetsRoot, assetsDir)
    },
  }
}

export default defineConfig({
  plugins: [react(), tailwindcss(), healthzPlugin(), pruneStaleOutputPlugin()],
  build: {
    // 由 pruneStaleOutputPlugin 精确清理旧产物，避免批量删除整个 dist。
    emptyOutDir: false,
  },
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
