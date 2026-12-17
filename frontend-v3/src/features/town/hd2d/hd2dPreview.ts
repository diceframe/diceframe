/**
 * Real-time HD-2D Diorama Preview Renderer for Theme Cards, Creation Wizard & World Forge.
 *
 * Uses the exact same `resolveThemeSkin` + `generateHd2dTownLayout` as the live Three.js engine
 * so every theme card (Qingyun, Mistbrook, Snow Village, Tropical Island) and every seeded
 * topology change displays a 100% authentic, crisp HD-2D miniature preview with zero legacy 2D art.
 */

import { generateHd2dTownLayout } from './layoutEngine'
import { resolveThemeSkin, type Hd2dTopology } from './registry'

const previewCache = new Map<string, string>()

function hash2(x: number, y: number): number {
  let n = Math.imul(x, 374761393) + Math.imul(y, 668265263)
  n = (n ^ (n >>> 13)) >>> 0
  n = Math.imul(n, 1274126177) >>> 0
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296
}

export function renderHd2dPreviewDataUrl(
  themeId: string,
  topology?: string,
  seedText = 'PREVIEW-1',
  width = 432,
  height = 240,
): string {
  const skin = resolveThemeSkin(themeId)
  const topo = (topology || skin.defaultTopology) as Hd2dTopology
  const cacheKey = `${skin.id}|${topo}|${seedText}|${width}x${height}`
  const hit = previewCache.get(cacheKey)
  if (hit) return hit

  const layout = generateHd2dTownLayout(skin, seedText, undefined, topo)
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) return ''

  const pal = skin.palette
  const sx = width / layout.width
  const sy = height / layout.height

  // 1. Base ground & water cells with shoreline / beach / snow dithering
  for (let z = 0; z < layout.height; z++) {
    for (let x = 0; x < layout.width; x++) {
      const c = layout.cells[z * layout.width + x]
      const h = hash2(x, z)
      let nearWater = false
      for (let dz = -1; dz <= 1 && !nearWater; dz++) {
        for (let dx = -1; dx <= 1; dx++) {
          const nx = x + dx
          const nz = z + dz
          if (nx >= 0 && nx < layout.width && nz >= 0 && nz < layout.height) {
            if (layout.cells[nz * layout.width + nx] === 'water') {
              nearWater = true
              break
            }
          }
        }
      }

      if (c === 'water') {
        ctx.fillStyle = nearWater ? pal.waterMid : h > 0.72 ? pal.waterMid : pal.waterDeep
      } else if (c === 'plaza') {
        ctx.fillStyle = h > 0.5 ? pal.roadStoneA : pal.roadStoneB
      } else if (c === 'road') {
        ctx.fillStyle =
          skin.mainRoadMaterial === 'road_stone'
            ? h > 0.45
              ? pal.roadStoneA
              : pal.roadStoneB
            : h > 0.45
              ? pal.roadDirtA
              : pal.roadDirtB
      } else if (c === 'courtyard') {
        ctx.fillStyle = pal.roadDirtA
      } else if (c === 'bridge') {
        ctx.fillStyle = pal.timberMid
      } else if (nearWater && skin.hasBeachSand) {
        ctx.fillStyle = h > 0.5 ? pal.bankEarth : pal.roadDirtA
      } else {
        ctx.fillStyle = h > 0.65 ? pal.grassLight : h < 0.25 ? pal.grassDark : pal.grassBase
      }
      ctx.fillRect(Math.floor(x * sx), Math.floor(z * sy), Math.ceil(sx) + 1, Math.ceil(sy) + 1)

      // Subtle water foam highlights
      if (c === 'water' && h > 0.9) {
        ctx.fillStyle = pal.waterFoam
        ctx.fillRect(Math.floor(x * sx), Math.floor(z * sy), Math.max(2, Math.ceil(sx * 0.7)), 1)
      }
    }
  }

  // 2. Central plaza fountain / hearth
  const px = layout.plazaCenter.x * sx
  const pz = layout.plazaCenter.z * sy
  ctx.fillStyle = pal.stoneWallB
  ctx.beginPath()
  ctx.arc(px, pz, Math.max(5, sx * 1.15), 0, Math.PI * 2)
  ctx.fill()
  ctx.fillStyle = pal.waterMid
  ctx.beginPath()
  ctx.arc(px, pz, Math.max(3, sx * 0.72), 0, Math.PI * 2)
  ctx.fill()

  // 3. Arched bridge
  if (layout.hasBridge) {
    const br = layout.bridge
    const bx = (br.cx - br.width / 2) * sx
    const bz = (br.cz - br.depth / 2) * sy
    const bw = br.width * sx
    const bh = br.depth * sy
    ctx.fillStyle = 'rgba(0,0,0,0.28)'
    ctx.fillRect(bx + 2, bz + 3, bw, bh)
    ctx.fillStyle = pal.timberMid
    ctx.fillRect(bx, bz, bw, bh)
    ctx.fillStyle = pal.timberDark
    ctx.fillRect(bx, bz, bw, 2)
    ctx.fillRect(bx, bz + bh - 2, bw, 2)
  }

  // 4. Depth-sorted 2.5D isometric-style buildings + foliage trees
  type DrawItem = { z: number; draw: () => void }
  const items: DrawItem[] = []

  for (const f of layout.foliage) {
    items.push({
      z: f.z,
      draw: () => {
        const fx = f.x * sx
        const fz = f.z * sy
        const r = Math.max(3.5, sx * 0.75 * f.scale)
        ctx.fillStyle = 'rgba(0,0,0,0.22)'
        ctx.beginPath()
        ctx.ellipse(fx + 1, fz + 1.5, r * 0.9, r * 0.55, 0, 0, Math.PI * 2)
        ctx.fill()
        ctx.fillStyle = pal.trunkColor
        ctx.fillRect(fx - 1, fz - r * 0.6, 2, r * 0.7)
        ctx.fillStyle = f.variant === 0 ? pal.foliageA : pal.foliageB
        ctx.beginPath()
        ctx.arc(fx, fz - r * 0.9, r, 0, Math.PI * 2)
        ctx.fill()
        ctx.fillStyle = pal.foliageHighlight
        ctx.beginPath()
        ctx.arc(fx - r * 0.25, fz - r * 1.15, r * 0.48, 0, Math.PI * 2)
        ctx.fill()
      },
    })
  }

  const roofColor = (slot: string) => {
    if (slot === 'roof_secondary') return [pal.roofSecondaryA, pal.roofSecondaryB]
    if (slot === 'roof_accent') return [pal.roofAccentA, pal.roofAccentB]
    if (slot === 'roof_thatch') return [pal.roofThatchA, pal.roofThatchB]
    return [pal.roofPrimaryA, pal.roofPrimaryB]
  }

  const isCozyDusk = skin.id === 'snow_village' || skin.id === 'qingyun'

  for (const b of layout.buildings) {
    items.push({
      z: b.cz + b.blueprint.depthTiles * 0.4,
      draw: () => {
        const bw = b.blueprint.widthTiles * sx
        const bd = b.blueprint.depthTiles * sy
        const wallH = Math.max(7, b.blueprint.wallHeight * sy * 0.85)
        const bx = b.cx * sx - bw / 2
        const bz = b.cz * sy - bd / 2
        const [rA, rB] = roofColor(b.blueprint.roofMaterial)

        // Drop shadow
        ctx.fillStyle = 'rgba(0,0,0,0.3)'
        ctx.fillRect(bx + 3, bz + 4, bw, bd)

        // Front wall elevation
        ctx.fillStyle = b.blueprint.wallMaterial === 'wall_stone' ? pal.stoneWallA : pal.wallPlasterA
        ctx.fillRect(bx, bz + bd - wallH, bw, wallH)
        ctx.strokeStyle = pal.timberDark
        ctx.lineWidth = 1
        ctx.strokeRect(bx, bz + bd - wallH, bw, wallH)

        // Glowing windows + door
        const winY = bz + bd - wallH * 0.62
        ctx.fillStyle = pal.timberDark
        ctx.fillRect(bx + bw * 0.44, bz + bd - wallH * 0.66, Math.max(3, bw * 0.12), wallH * 0.66)
        ctx.fillStyle = isCozyDusk ? pal.windowGlow : '#3b4a5e'
        ctx.fillRect(bx + bw * 0.16, winY, Math.max(3, bw * 0.14), Math.max(3, wallH * 0.34))
        ctx.fillRect(bx + bw * 0.7, winY, Math.max(3, bw * 0.14), Math.max(3, wallH * 0.34))

        // Sloped gable roof
        const roofY = bz - wallH * 0.55
        const roofH = bd * 0.88
        ctx.fillStyle = rA
        ctx.fillRect(bx - 2, roofY, bw + 4, roofH)
        ctx.fillStyle = rB
        ctx.fillRect(bx - 2, roofY + roofH * 0.52, bw + 4, roofH * 0.48)
        // Ridge highlight (snow-capped on snow_village)
        ctx.fillStyle = skin.hasSnow ? '#edf4fc' : 'rgba(255,255,255,0.22)'
        ctx.fillRect(bx - 1, roofY + 1, bw + 2, skin.hasSnow ? 3 : 2)
      },
    })
  }

  items.sort((a, b) => a.z - b.z)
  for (const it of items) it.draw()

  // 5. Atmosphere tint + warm lantern glows + snowfall flecks
  if (skin.id === 'snow_village') {
    ctx.fillStyle = 'rgba(18, 30, 58, 0.34)'
    ctx.fillRect(0, 0, width, height)
  } else if (skin.id === 'qingyun') {
    ctx.fillStyle = 'rgba(16, 26, 40, 0.16)'
    ctx.fillRect(0, 0, width, height)
  }

  if (isCozyDusk) {
    for (const lp of layout.lamps) {
      const lx = lp.x * sx
      const lz = lp.z * sy
      const grad = ctx.createRadialGradient(lx, lz, 1, lx, lz, 16)
      grad.addColorStop(0, 'rgba(255, 206, 112, 0.72)')
      grad.addColorStop(1, 'rgba(255, 176, 72, 0)')
      ctx.fillStyle = grad
      ctx.beginPath()
      ctx.arc(lx, lz, 16, 0, Math.PI * 2)
      ctx.fill()
    }
  }

  if (skin.hasSnow) {
    ctx.fillStyle = 'rgba(244, 250, 255, 0.85)'
    for (let i = 0; i < 42; i++) {
      const fx = Math.floor(hash2(i, 99) * width)
      const fy = Math.floor(hash2(99, i) * height)
      ctx.fillRect(fx, fy, 2, 2)
    }
  }

  const url = canvas.toDataURL('image/png')
  if (previewCache.size > 48) {
    const firstKey = previewCache.keys().next().value
    if (firstKey) previewCache.delete(firstKey)
  }
  previewCache.set(cacheKey, url)
  return url
}
