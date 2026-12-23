import { defineConfig, type Plugin } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { createReadStream, existsSync, readFileSync, statSync } from 'node:fs'
import { extname, resolve } from 'node:path'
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

/**
 * Shared public assets live in the single canonical `../static-shared` directory
 * (served by the backend under `/v2-assets/*` and `/shared-assets/*`, never copied
 * into `static-v3/` so releases and ADR-0018 UI hot-update bundles stay slim).
 */
function serveSharedPublicAssets(): Plugin {
  const publicRoot = resolve(__dirname, '../static-shared')
  const handler = (req: { url?: string }, res: { setHeader: (k: string, v: string) => void }, next: () => void) => {
    const cleanPath = (req.url || '/').split('?')[0].replace(/^\/+/, '')
    let fullPath = resolve(publicRoot, cleanPath)
    if (fullPath.startsWith(publicRoot) && !existsSync(fullPath) && cleanPath.toLowerCase().endsWith('.png')) {
      const webpCandidate = resolve(publicRoot, cleanPath.replace(/\.png$/i, '.webp'))
      if (webpCandidate.startsWith(publicRoot) && existsSync(webpCandidate)) {
        fullPath = webpCandidate
      }
    }
    if (!fullPath.startsWith(publicRoot) || !existsSync(fullPath) || !statSync(fullPath).isFile()) {
      next()
      return
    }
    const mime = MIME_TYPES[extname(fullPath).toLowerCase()] || 'application/octet-stream'
    res.setHeader('Content-Type', mime)
    res.setHeader('Cache-Control', 'public, max-age=3600')
    createReadStream(fullPath).pipe(res as unknown as NodeJS.WritableStream)
  }
  return {
    name: 'serve-shared-public-assets',
    configureServer(server) {
      server.middlewares.use('/v2-assets', handler)
      server.middlewares.use('/shared-assets', handler)
    },
  }
}

/**
 * Stamp the built-in UI bundle manifest so runtime compares the real
 * frontend-v3 version (and API contract) even for local `npm run build` output.
 */
function stampBuiltinUiManifest(): Plugin {
  return {
    name: 'stamp-builtin-ui-manifest',
    apply: 'build',
    generateBundle() {
      const pkg = JSON.parse(readFileSync(resolve(__dirname, 'package.json'), 'utf8'))
      const version = String(pkg.version || '').replace(/^v/i, '')
      this.emitFile({
        type: 'asset',
        fileName: 'ui-manifest.json',
        source: `${JSON.stringify({
          id: 'builtin',
          version,
          api_contract_version: Number(pkg.ui_api_contract_version || 0),
          source: 'builtin',
        }, null, 2)}
`,
      })
    },
  }
}

export default defineConfig({
  base: './',
  plugins: [serveSharedPublicAssets(), stampBuiltinUiManifest(), tailwindcss(), vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  publicDir: false,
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

