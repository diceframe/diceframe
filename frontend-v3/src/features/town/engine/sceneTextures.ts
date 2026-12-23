import Phaser from 'phaser'
import { DEFAULT_FALLBACK_SHEET, sheetKeyForUrl } from './sceneAssets'
import { SPRITE_FRAME_HEIGHT, SPRITE_FRAME_WIDTH } from './CharacterSprite'

export interface SceneTextureHost {
  textures: Phaser.Scene['textures']
  load: Phaser.Scene['load']
  destroyed: boolean
  queuedSheetUrls: Set<string>
  pendingTokenUrls: Set<string>
}

export function ensureSheetLoaded(
  host: SceneTextureHost,
  url: string,
  onReady: (texKey: string) => void,
): void {
  const cleanUrl = url || DEFAULT_FALLBACK_SHEET
  const key = sheetKeyForUrl(cleanUrl)
  if (host.textures.exists(key)) {
    onReady(key)
    return
  }
  if (!host.queuedSheetUrls.has(key)) {
    host.queuedSheetUrls.add(key)
    host.load.spritesheet(key, cleanUrl, {
      frameWidth: SPRITE_FRAME_WIDTH,
      frameHeight: SPRITE_FRAME_HEIGHT,
    })
    host.load.once('complete', () => {
      if (!host.destroyed && host.textures.exists(key)) {
        onReady(key)
      }
    })
    host.load.start()
  } else {
    host.load.once('complete', () => {
      if (!host.destroyed && host.textures.exists(key)) {
        onReady(key)
      }
    })
  }
}

/** Render any single portrait image into a brass-framed RPG standee token texture in Phaser. */
export function ensurePortraitTokenLoaded(
  host: SceneTextureHost,
  portraitUrl: string,
  accentHex: string,
  onReady: (tokenKey: string) => void,
): void {
  const tokenKey = `tok_${sheetKeyForUrl(portraitUrl)}`
  if (host.textures.exists(tokenKey)) {
    onReady(tokenKey)
    return
  }
  if (host.pendingTokenUrls.has(tokenKey)) return
  host.pendingTokenUrls.add(tokenKey)
  const img = new Image()
  img.crossOrigin = 'anonymous'
  img.onload = () => {
    host.pendingTokenUrls.delete(tokenKey)
    if (host.destroyed || host.textures.exists(tokenKey)) {
      if (!host.destroyed && host.textures.exists(tokenKey)) onReady(tokenKey)
      return
    }
    const w = 140
    const h = 160
    const canvas = document.createElement('canvas')
    canvas.width = w
    canvas.height = h
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    // Brass standee pedestal at feet
    ctx.fillStyle = '#4a2e14'
    ctx.beginPath()
    ctx.ellipse(w / 2, h - 16, 42, 13, 0, 0, Math.PI * 2)
    ctx.fill()
    ctx.strokeStyle = '#e7c275'
    ctx.lineWidth = 3
    ctx.stroke()
    // Portrait circular medallion body
    const cx = w / 2
    const cy = 72
    const r = 54
    ctx.save()
    ctx.beginPath()
    ctx.arc(cx, cy, r, 0, Math.PI * 2)
    ctx.closePath()
    ctx.clip()
    const s = Math.min(img.width, img.height)
    const sx = (img.width - s) / 2
    const sy = (img.height - s) / 2
    ctx.drawImage(img, sx, sy, s, s, cx - r, cy - r, r * 2, r * 2)
    ctx.restore()
    // Outer warm brass double rim + accent ring
    ctx.strokeStyle = '#3b2410'
    ctx.lineWidth = 7
    ctx.beginPath()
    ctx.arc(cx, cy, r + 2, 0, Math.PI * 2)
    ctx.stroke()
    ctx.strokeStyle = accentHex || '#e7c275'
    ctx.lineWidth = 4
    ctx.beginPath()
    ctx.arc(cx, cy, r + 2, 0, Math.PI * 2)
    ctx.stroke()
    host.textures.addCanvas(tokenKey, canvas)
    onReady(tokenKey)
  }
  img.onerror = () => {
    host.pendingTokenUrls.delete(tokenKey)
  }
  img.src = portraitUrl
}
