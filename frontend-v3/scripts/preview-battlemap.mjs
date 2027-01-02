// From frontend-v3: node scripts/preview-battlemap.mjs <output-directory>
import process from 'node:process'
import { Buffer } from 'node:buffer'
import { execFileSync } from 'node:child_process'
import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { chromium } from '@playwright/test'
import { createServer } from 'vite'

const directory = process.argv[2]
if (!directory) throw new Error('Expected output directory')
mkdirSync(directory, { recursive: true })
const scenes = JSON.parse(execFileSync('python', ['-c', `
import json
from src.tactical_scene.procedural_battlemap import generate_procedural_battlemap
print(json.dumps([
    generate_procedural_battlemap(game_key="demo", scene_id="demo", width=16, height=11,
        theme=theme, seed=seed, night=theme=="forest")
    for theme, seed in [("cave",37), ("interior",67), ("forest",12), ("swamp",45), ("riverside",86), ("field",26)]
]))
`], { cwd: '..', encoding: 'utf8' }))
const rules = {
  fantasy: 'freeform_fantasy', noir: 'freeform_coc', wuxia: 'freeform_wuxia', cyberpunk: 'freeform_cyberpunk',
}
function save(name, url) {
  writeFileSync(join(directory, name), Buffer.from(url.split(',')[1], 'base64'))
}

const server = await createServer({ server: { port: 0, host: '127.0.0.1' }, logLevel: 'error' })
let browser
try {
  await server.listen()
  browser = await chromium.launch()
  const page = await browser.newPage()
  await page.route('**/sample.html', route => route.fulfill({ contentType: 'text/html', body: '<body></body>' }))
  await page.goto(server.resolvedUrls.local[0] + 'sample.html')
  const audit = await page.evaluate(async () => {
    const { default: manifest } = await import('/public/assets/battlemap/manifest.json')
    const { registerBattlemapManifest, loadedSkin } = await import('/src/features/tactical-scene/splatAssets.ts')
    const skin = Object.values(manifest.skins)[0]
    const dispose = await registerBattlemapManifest('preview-extension', {
      tiles: {}, props: {}, decals: {}, skins: { sample: skin },
    }, async () => { throw new Error('Expected inherited artwork') })
    const custom = loadedSkin(skin.theme, 'preview-extension')
    dispose()
    if (!custom || custom === loadedSkin(skin.theme, 'preview-extension')) throw new Error('Plugin lifecycle')

    const results = []
    for (const [group, files] of Object.entries(manifest)) {
      if (group === 'skins') continue
      for (const [name, path] of Object.entries(files)) {
        const img = new globalThis.Image()
        img.src = '/public/assets/battlemap/' + path
        await img.decode()
        const n = img.width
        if (n !== img.height || (n !== 256 && (group === 'tiles' || n !== 512))) throw new Error(name)
        const canvas = globalThis.document.createElement('canvas')
        canvas.width = canvas.height = n
        const ctx = canvas.getContext('2d')
        ctx.drawImage(img, 0, 0)
        const data = ctx.getImageData(0, 0, n, n).data
        if (group === 'tiles') {
          const ratios = [1, n].map(step => {
            let edge = 0
            let interior = 0
            for (let i = 0; i < n * n; i++) {
              const end = Math.floor(i / step) % n === n - 1
              for (let c = 0; c < 3; c++) {
                const j = i + step * (end ? 1 - n : 1)
                const delta = Math.abs(data[4 * i + c] - data[4 * j + c])
                if (end) edge += delta
                else interior += delta
              }
            }
            return edge * (n - 1) / interior
          })
          if (ratios.some(r => !(r > 0.85 && r < 1.15))) throw new Error('Seam ' + name + ratios)
          results.push({ name, ratios })
        } else {
          let visible = false
          for (let i = 0; i < n * n; i++) {
            const alpha = data[4 * i + 3]
            if (alpha > 150) visible = true
            if (alpha && (i < n || i >= n * (n - 1) || i % n === 0 || i % n === n - 1)) throw new Error(name)
          }
          if (!visible) throw new Error(name)
          results.push({ name, transparentBorder: true })
        }
      }
    }
    return results
  })
  writeFileSync(join(directory, 'audit.json'), JSON.stringify(audit, null, 2))
  for (const [row, [genre, rule]] of Object.entries(rules).entries()) {
    for (const [col, scene] of scenes.entries()) {
      const theme = scene.flags.diceframe.procedural_battlemap.theme
      const url = await page.evaluate(async ({ scene, rule, col, row }) => {
        const renderer = await import('/src/features/tactical-scene/proceduralMapRenderer.ts')
        if (!await renderer.prepareSkin(scene, rule)) throw new Error('Missing sample skin')
        const url = renderer.renderProceduralBattlemapUrl(scene, rule)
        renderer.clearProceduralMapCache()
        if (!url || url !== renderer.renderProceduralBattlemapUrl(scene, rule)) throw new Error('Render mismatch')
        const img = new globalThis.Image()
        img.src = url
        await img.decode()
        if (img.width !== 1536 || img.height !== 1056) throw new Error('Unexpected fallback dimensions')
        function board(id, width, height) {
          const doc = globalThis.document
          let canvas = doc.getElementById(id)
          if (!canvas) {
            canvas = doc.createElement('canvas')
            canvas.id = id
            canvas.width = width
            canvas.height = height
            doc.body.append(canvas)
          }
          const ctx = canvas.getContext('2d')
          ctx.imageSmoothingQuality = 'high'
          ctx.fillStyle = '#161616'
          return ctx
        }
        const overview = board('overview', 6 * 648 - 8, 4 * 448 - 8)
        const detail = board('detail', 3 * 1032 - 8, 2 * 712 - 8)
        if (!col && !row) overview.fillRect(0, 0, 3880, 1784)
        if (!col) detail.fillRect(0, 0, 3088, 1416)
        overview.drawImage(img, col * 648, row * 448, 640, 440)
        detail.drawImage(img, col % 3 * 1032, Math.floor(col / 3) * 712, 1024, 704)
        return url
      }, { scene, rule, col, row })
      save(genre + '-' + theme + '.webp', url)
    }
    save(genre + '.webp', await page.evaluate(() =>
      globalThis.document.getElementById('detail').toDataURL('image/webp', 0.95)))
  }
  save('overview.webp', await page.evaluate(() =>
    globalThis.document.getElementById('overview').toDataURL('image/webp', 0.95)))
} finally {
  await browser?.close()
  await server.close()
}

