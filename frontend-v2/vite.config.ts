import { defineConfig, loadEnv, type Plugin } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { createReadStream, existsSync, statSync } from 'node:fs'
import { extname, resolve } from 'node:path'
import { fileURLToPath, URL } from 'node:url'

const SHARED_MIME: Record<string, string> = {
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
  '.tmj': 'application/json',
  '.json': 'application/json',
}

function serveSharedAssets(): Plugin {
  const sharedRoot = resolve(__dirname, '../static-shared')
  return {
    name: 'serve-shared-assets-v2',
    configureServer(server) {
      server.middlewares.use('/v2-assets', (req, res, next) => {
        const clean = (req.url || '/').split('?')[0].replace(/^\/+/, '')
        let full = resolve(sharedRoot, clean)
        if (full.startsWith(sharedRoot) && !existsSync(full) && clean.toLowerCase().endsWith('.png')) {
          const webp = resolve(sharedRoot, clean.replace(/\.png$/i, '.webp'))
          if (webp.startsWith(sharedRoot) && existsSync(webp)) full = webp
        }
        if (!full.startsWith(sharedRoot) || !existsSync(full) || !statSync(full).isFile()) {
          next()
          return
        }
        res.setHeader('Content-Type', SHARED_MIME[extname(full).toLowerCase()] || 'application/octet-stream')
        createReadStream(full).pipe(res)
      })
    },
  }
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const standalone = mode === 'standalone' || env.VITE_DICEFRAME_STANDALONE === 'true'
  return {
    plugins: [serveSharedAssets(), tailwindcss(), vue()],
    define: { __DF_STANDALONE__: JSON.stringify(standalone) },
    base: '/v2-assets/',
    publicDir: standalone ? resolve(__dirname, '../static-shared') : false,
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
    build: {
      outDir: resolve(__dirname, standalone ? 'dist' : '../static-v2'),
      emptyOutDir: true,
      // 部分手机自带/第三方浏览器内核较旧，不认识 Media Queries 4 的 range 语法
      // （如 @media (width<=800px)），会静默丢弃整个响应式块，导致手机渲染桌面布局。
      // 压低 CSS 目标，让压缩器保持传统 (max-width)/(min-width) 写法。
      cssTarget: 'chrome64',
    },
    server: {
      proxy: {
        '/api': 'http://127.0.0.1:18000',
        '/ws': { target: 'ws://127.0.0.1:18000', ws: true },
      },
    },
  }
})
