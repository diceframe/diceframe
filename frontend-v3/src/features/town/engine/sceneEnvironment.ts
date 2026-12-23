import { useTownStore } from '../store'
import { BUILTIN_PROP_URLS, propTargetHeight, sheetKeyForUrl } from './sceneAssets'
import type { TownSceneHost } from './sceneHost'

export function updateWeather(host: TownSceneHost, dt: number): void {
  const store = useTownStore()
  const town = store.activeTown
  const mins = ((town?.minutesOfDay ?? 480) % 1440 + 1440) % 1440
  const isRainy = town?.weather === 'rainy'
  const isNight = mins >= 1170 || mins < 345
  const isDusk = mins >= 1020 && mins < 1170
  const isDawn = mins >= 345 && mins < 480

  // 0. World Props placed via World Forge (Built-in Transparent PNG Sprite First + Vector Fallback + Night Glow)
  host.propGfx.clear()
  const activeZone = town?.activeZoneId || 'main'
  const pulse = 0.88 + 0.12 * Math.sin(host.time.now * 0.008)
  const activePropIds = new Set<string>()
  for (const prop of town?.decorProps ?? []) {
    if ((prop.zoneId || 'main') !== activeZone) continue
    activePropIds.add(prop.id)
    const px = prop.x
    const py = prop.y
    const kind = prop.kind || 'bench'

    // Night light halo works for both PNG props and vector fallback props!
    if ((kind === 'campfire' || kind === 'lantern_post' || prop.isNightLight) && (isNight || isDusk)) {
      host.propGfx.fillStyle(kind === 'campfire' ? 0xff9d3b : 0xffcf6b, (isNight ? 0.24 : 0.14) * pulse)
      host.propGfx.fillCircle(px, py - 18, (kind === 'campfire' ? 80 : 68) * pulse)
    }

    const resolvedImgUrl = prop.imageUrl || BUILTIN_PROP_URLS[kind] || ''
    if (resolvedImgUrl) {
      // Subtle grounded contact shadow beneath every hand-painted transparent prop PNG
      host.propGfx.fillStyle(0x16100a, 0.24)
      host.propGfx.fillEllipse(px, py + 3, kind === 'stall' ? 76 : kind === 'bench' ? 54 : 44, 15)

      const imgKey = `prop_${sheetKeyForUrl(resolvedImgUrl)}`
      const prevUrl = host.propSpriteUrlMap.get(prop.id)
      const existingSprite = host.propSpriteMap.get(prop.id)
      if (!existingSprite || prevUrl !== resolvedImgUrl) {
        existingSprite?.destroy()
        host.propSpriteUrlMap.set(prop.id, resolvedImgUrl)
        const mountProp = () => {
          if (host.destroyed || !host.textures.exists(imgKey)) return
          const spr = host.add.image(px, py, imgKey).setOrigin(0.5, 0.86).setDepth(py)
          const targetH = propTargetHeight(kind)
          const scale = (targetH / Math.max(1, spr.height)) * (prop.scale || 1)
          spr.setScale(scale)
          host.propSpriteMap.set(prop.id, spr)
        }
        if (host.textures.exists(imgKey)) {
          mountProp()
        } else if (!host.queuedSheetUrls.has(imgKey)) {
          host.queuedSheetUrls.add(imgKey)
          host.load.image(imgKey, resolvedImgUrl)
          host.load.once('complete', mountProp)
          host.load.start()
        }
      } else {
        existingSprite.setPosition(px, py).setDepth(py)
      }
      continue
    }

    if (kind === 'campfire') {
      host.propGfx.fillStyle(0x4a3222, 0.92)
      host.propGfx.fillEllipse(px, py + 4, 34, 14)
      host.propGfx.fillStyle(0x6e4427, 0.98)
      host.propGfx.fillRect(px - 14, py, 28, 5)
      host.propGfx.fillRect(px - 4, py - 6, 8, 16)
      host.propGfx.fillStyle(0xf97316, 0.95)
      host.propGfx.fillCircle(px, py - 6, 11 * pulse)
      host.propGfx.fillStyle(0xfef08a, 0.96)
      host.propGfx.fillCircle(px, py - 8, 5.5 * pulse)
    } else if (kind === 'lantern_post') {
      host.propGfx.fillStyle(0x2d323e, 0.95)
      host.propGfx.fillRect(px - 2.5, py - 40, 5, 42)
      host.propGfx.fillRect(px - 2, py - 40, 12, 3.5)
      host.propGfx.fillStyle(isNight || isDusk ? 0xffd166 : 0xe2c785, 0.96)
      host.propGfx.fillRoundedRect(px + 3, py - 36, 10, 13, 3)
    } else if (kind === 'stall') {
      host.propGfx.fillStyle(0x6b4423, 0.95)
      host.propGfx.fillRoundedRect(px - 28, py - 12, 56, 20, 4)
      host.propGfx.fillStyle(0xc84b31, 0.95)
      host.propGfx.fillRoundedRect(px - 32, py - 34, 64, 18, 5)
      host.propGfx.fillStyle(0xf8edd5, 0.92)
      for (let sx = -24; sx <= 16; sx += 16) {
        host.propGfx.fillRect(px + sx, py - 34, 8, 18)
      }
    } else if (kind === 'noticeboard') {
      host.propGfx.fillStyle(0x5c3a1e, 0.96)
      host.propGfx.fillRect(px - 16, py - 24, 4, 28)
      host.propGfx.fillRect(px + 12, py - 24, 4, 28)
      host.propGfx.fillStyle(0x8c5c30, 0.98)
      host.propGfx.fillRoundedRect(px - 20, py - 32, 40, 22, 3)
      host.propGfx.fillStyle(0xfaf0d7, 0.95)
      host.propGfx.fillRect(px - 15, py - 28, 12, 13)
      host.propGfx.fillRect(px + 2, py - 27, 13, 11)
    } else {
      // Cozy wooden bench
      host.propGfx.fillStyle(0x3f2612, 0.85)
      host.propGfx.fillRect(px - 20, py + 2, 5, 10)
      host.propGfx.fillRect(px + 15, py + 2, 5, 10)
      host.propGfx.fillStyle(0x9a6534, 0.98)
      host.propGfx.fillRoundedRect(px - 24, py - 6, 48, 10, 3)
      host.propGfx.fillStyle(0x7c4e24, 0.95)
      host.propGfx.fillRoundedRect(px - 23, py - 15, 46, 7, 2)
    }
  }
  for (const [pid, spr] of Array.from(host.propSpriteMap.entries())) {
    if (!activePropIds.has(pid)) {
      spr.destroy()
      host.propSpriteMap.delete(pid)
      host.propSpriteUrlMap.delete(pid)
    }
  }

  // 1. Day/Night atmospheric sky-light tint (my_ai_town daylight curve, oversized for any zoom)
  host.atmosphereGfx.clear()
  if (isNight) {
    host.atmosphereGfx.fillStyle(0x101c3a, 0.26)
    host.atmosphereGfx.fillRect(-2000, -2000, 6000, 6000)
  } else if (isDusk) {
    host.atmosphereGfx.fillStyle(0xc25d27, 0.14)
    host.atmosphereGfx.fillRect(-2000, -2000, 6000, 6000)
  } else if (isDawn) {
    host.atmosphereGfx.fillStyle(0xf5b963, 0.08)
    host.atmosphereGfx.fillRect(-2000, -2000, 6000, 6000)
  }

  // 2. Character environmental acting: keep clean (never draw procedural vector umbrellas/lanterns on sprites)
  host.charFxGfx.clear()

  // 3. Rain streak particles (oversized screen range so edges stay full when zoomed out)
  host.weatherGfx.clear()
  if (!isRainy) return
  host.weatherGfx.lineStyle(1.5, 0xcbe8ff, 0.4)
  for (const d of host.rainDrops) {
    d.x -= d.speed * 0.22 * dt
    d.y += d.speed * dt
    if (d.y > host.scale.height + 420) {
      d.y = -420
      d.x = -500 + Math.random() * (host.scale.width + 1200)
    }
    host.weatherGfx.lineBetween(d.x, d.y, d.x - 4, d.y + d.len)
  }
}
