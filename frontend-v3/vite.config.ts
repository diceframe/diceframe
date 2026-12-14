import { defineConfig, type Plugin } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { createReadStream, existsSync, statSync } from 'node:fs'
import { extname, join, resolve } from 'node:path'
import { fileURLToPath, URL } from 'node:url'

const MIME_TYPES: Record<string, string> = {
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.avif': 'image/avif',
  '.svg': 'image/svg+xml',
  '.gif': 'image/gif',
  '.ico': 'image/x-icon',
}

function serveV2PublicAssets(): Plugin {
  const publicRoot = resolve(__dirname, '../frontend-v2/public')
  return {
    name: 'serve-v2-public-assets',
    configureServer(server) {
      server.middlewares.use('/v2-assets', (req, res, next) => {
        const cleanPath = (req.url || '/').split('?')[0].replace(/^\/+/, '')
        const fullPath = resolve(publicRoot, cleanPath)
        if (!fullPath.startsWith(publicRoot) || !existsSync(fullPath) || !statSync(fullPath).isFile()) {
          next()
          return
        }
        const mime = MIME_TYPES[extname(fullPath).toLowerCase()] || 'application/octet-stream'
        res.setHeader('Content-Type', mime)
        res.setHeader('Cache-Control', 'public, max-age=3600')
        createReadStream(fullPath).pipe(res)
      })
    },
  }
}

export default defineConfig({
  base: './',
  plugins: [serveV2PublicAssets(), tailwindcss(), vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      '@v2-i18n': fileURLToPath(new URL('../frontend-v2/src/i18n/messages', import.meta.url)),
    },
  },
  publicDir: join(__dirname, '../frontend-v2/public'),
  build: {
    outDir: resolve(__dirname, '../static-v3'),
    emptyOutDir: true,
    cssTarget: 'chrome64',
  },
  server: {
    port: 5179,
    host: '127.0.0.1',
    fs: {
      allow: [resolve(__dirname, '..')],
    },
    proxy: {
      '/api': 'http://127.0.0.1:18000',
      '/ws': { target: 'ws://127.0.0.1:18000', ws: true },
    },
  },
})

