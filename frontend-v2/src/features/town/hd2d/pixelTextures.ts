/**
 * Procedural Pixel-Art Texture Synthesizer + Optional PNG Drop-In Override Manager.
 *
 * Clean-room original generator locked to PPU = 16 pixels/tile with NearestFilter
 * so every surface in the 3D scene shares identical crisp pixel-art fidelity.
 *
 * Any artist or community pack can register a PNG override URL for any MaterialSlotId
 * via `materialPack.loadPngOverride(slot, url)` without touching a single line of 3D code.
 */

import * as THREE from 'three'
import type { MaterialSlotId, ThemeSkinDef } from './registry'

function mulberry32(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a |= 0
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function makeCanvas(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement('canvas')
  c.width = w
  c.height = h
  const ctx = c.getContext('2d')!
  ctx.imageSmoothingEnabled = false
  return [c, ctx]
}

function toPixelTexture(
  canvas: HTMLCanvasElement,
  repeatX = 1,
  repeatY = 1,
  srgb = true,
): THREE.CanvasTexture {
  const tex = new THREE.CanvasTexture(canvas)
  tex.magFilter = THREE.NearestFilter
  tex.minFilter = THREE.NearestFilter
  tex.generateMipmaps = false
  tex.wrapS = THREE.RepeatWrapping
  tex.wrapT = THREE.RepeatWrapping
  tex.repeat.set(repeatX, repeatY)
  if (srgb) {
    tex.colorSpace = THREE.SRGBColorSpace
  }
  tex.needsUpdate = true
  return tex
}

export interface ThemeTextureSet {
  textures: Record<MaterialSlotId, THREE.Texture>
  windowDayTex: THREE.Texture
  windowNightEmissiveTex: THREE.Texture
  doorTex: THREE.Texture
  dispose: () => void
  /** Hot-replace any material slot with a drop-in PNG asset */
  applyPngOverride: (slot: MaterialSlotId, url: string) => void
}

export function buildThemeTextureSet(skin: ThemeSkinDef): ThemeTextureSet {
  const pal = skin.palette
  const rand = mulberry32(skin.id === 'qingyun' ? 104729 : 224737)
  const owned: THREE.Texture[] = []

  const track = <T extends THREE.Texture>(t: T): T => {
    owned.push(t)
    return t
  }

  // 1. Grass meadow (64x64 seamless pixel blades + tiny scattered wildflowers)
  const [gC, gCtx] = makeCanvas(64, 64)
  gCtx.fillStyle = pal.grassBase
  gCtx.fillRect(0, 0, 64, 64)
  for (let i = 0; i < 160; i++) {
    const x = Math.floor(rand() * 64)
    const y = Math.floor(rand() * 64)
    gCtx.fillStyle = rand() < 0.55 ? pal.grassDark : pal.grassLight
    gCtx.fillRect(x, y, 2, 1)
    if (rand() < 0.35) gCtx.fillRect(x, (y + 1) % 64, 1, 2)
  }
  for (let i = 0; i < 10; i++) {
    const x = Math.floor(rand() * 62) + 1
    const y = Math.floor(rand() * 62) + 1
    gCtx.fillStyle = rand() < 0.6 ? pal.flowerA : pal.flowerB
    gCtx.fillRect(x, y, 2, 2)
  }
  const grass = track(toPixelTexture(gC))

  // 2. Cobblestone road (32x32 hand-dithered stone slabs with warm grout)
  const [rsC, rsCtx] = makeCanvas(32, 32)
  rsCtx.fillStyle = pal.roadGrout
  rsCtx.fillRect(0, 0, 32, 32)
  const rows = [
    { y: 1, h: 7, xs: [1, 12, 22] },
    { y: 9, h: 7, xs: [5, 16, 26] },
    { y: 17, h: 6, xs: [1, 10, 20] },
    { y: 24, h: 7, xs: [4, 15, 25] },
  ]
  for (const r of rows) {
    for (let i = 0; i < r.xs.length; i++) {
      const x0 = r.xs[i]
      const x1 = i + 1 < r.xs.length ? r.xs[i + 1] - 1 : 31
      const w = Math.max(4, x1 - x0)
      rsCtx.fillStyle = (i + r.y) % 2 === 0 ? pal.roadStoneA : pal.roadStoneB
      rsCtx.fillRect(x0, r.y, w, r.h)
      rsCtx.fillStyle = 'rgba(255,255,255,0.16)'
      rsCtx.fillRect(x0, r.y, w, 1)
    }
  }
  const road_stone = track(toPixelTexture(rsC))

  // 3. Dirt & gravel country path (32x32)
  const [rdC, rdCtx] = makeCanvas(32, 32)
  rdCtx.fillStyle = pal.roadDirtA
  rdCtx.fillRect(0, 0, 32, 32)
  for (let i = 0; i < 85; i++) {
    rdCtx.fillStyle = rand() < 0.65 ? pal.roadDirtB : pal.roadStoneA
    rdCtx.fillRect(Math.floor(rand() * 32), Math.floor(rand() * 32), rand() < 0.5 ? 2 : 1, 1)
  }
  const road_dirt = track(toPixelTexture(rdC))

  // 4. Courtyard flagstone paving (32x32)
  const [cyC, cyCtx] = makeCanvas(32, 32)
  cyCtx.fillStyle = pal.roadGrout
  cyCtx.fillRect(0, 0, 32, 32)
  for (let y = 0; y < 32; y += 8) {
    const off = (y / 8) % 2 === 0 ? 0 : 8
    for (let x = -8; x < 32; x += 16) {
      cyCtx.fillStyle = ((x + y) / 8) % 2 === 0 ? pal.roadStoneA : pal.roadStoneB
      cyCtx.fillRect(x + off + 1, y + 1, 14, 6)
    }
  }
  const courtyard = track(toPixelTexture(cyC))

  // 5. Shimmering river water (64x64 pixel waves)
  const [wC, wCtx] = makeCanvas(64, 64)
  wCtx.fillStyle = pal.waterDeep
  wCtx.fillRect(0, 0, 64, 64)
  for (let y = 0; y < 64; y += 4) {
    for (let x = 0; x < 64; x += 8) {
      const shift = (y / 4) % 2 === 0 ? 0 : 4
      wCtx.fillStyle = pal.waterMid
      wCtx.fillRect((x + shift) % 64, y, 5, 2)
      if (rand() < 0.25) {
        wCtx.fillStyle = pal.waterFoam
        wCtx.fillRect((x + shift + 1) % 64, y, 3, 1)
      }
    }
  }
  const water = track(toPixelTexture(wC))

  // 6. Whitewash plaster wall with timber frame & stone plinth (32x32)
  const [wpC, wpCtx] = makeCanvas(32, 32)
  wpCtx.fillStyle = pal.wallPlasterA
  wpCtx.fillRect(0, 0, 32, 32)
  for (let i = 0; i < 40; i++) {
    wpCtx.fillStyle = pal.wallPlasterB
    wpCtx.fillRect(Math.floor(rand() * 32), Math.floor(rand() * 24), 2, 1)
  }
  // Stone plinth at bottom
  wpCtx.fillStyle = pal.stoneWallA
  wpCtx.fillRect(0, 26, 32, 6)
  wpCtx.fillStyle = pal.stoneWallB
  for (let x = 0; x < 32; x += 8) wpCtx.fillRect(x, 26, 1, 6)
  wpCtx.fillRect(0, 26, 32, 1)
  // Dark timber beam & corner pillars
  wpCtx.fillStyle = pal.timberDark
  wpCtx.fillRect(0, 0, 32, 2)
  wpCtx.fillRect(0, 0, 2, 26)
  wpCtx.fillRect(30, 0, 2, 26)
  wpCtx.fillRect(15, 0, 2, 26)
  const wall_plaster = track(toPixelTexture(wpC))

  // 7. European half-timbered wall (32x32)
  const [wtC, wtCtx] = makeCanvas(32, 32)
  wtCtx.drawImage(wpC, 0, 0)
  wtCtx.fillStyle = pal.timberMid
  wtCtx.fillRect(0, 12, 32, 2)
  // Subtle diagonal timber struts
  for (let d = 0; d < 10; d++) {
    wtCtx.fillRect(2 + d, 2 + d, 2, 1)
    wtCtx.fillRect(28 - d, 2 + d, 2, 1)
  }
  const wall_timber = track(toPixelTexture(wtC))

  // 8. Dressed stone masonry wall (32x32)
  const [wsC, wsCtx] = makeCanvas(32, 32)
  wsCtx.fillStyle = pal.roadGrout
  wsCtx.fillRect(0, 0, 32, 32)
  for (let y = 0; y < 32; y += 6) {
    const off = (y / 6) % 2 === 0 ? 0 : 5
    for (let x = -6; x < 32; x += 10) {
      wsCtx.fillStyle = (x + y) % 4 === 0 ? pal.stoneWallA : pal.stoneWallB
      wsCtx.fillRect(x + off + 1, y + 1, 8, 4)
      wsCtx.fillStyle = 'rgba(255,255,255,0.12)'
      wsCtx.fillRect(x + off + 1, y + 1, 8, 1)
    }
  }
  const wall_stone = track(toPixelTexture(wsC))

  // Helper: Pixel roof tile / shingle sheet
  const buildRoofTex = (colA: string, colB: string, style: 'song' | 'shingle' | 'thatch') => {
    const [rC, rCtx] = makeCanvas(32, 32)
    rCtx.fillStyle = colB
    rCtx.fillRect(0, 0, 32, 32)
    if (style === 'song') {
      // Crisp cylindrical vertical ribs + horizontal tile overlap courses
      for (let x = 0; x < 32; x += 4) {
        rCtx.fillStyle = colA
        rCtx.fillRect(x, 0, 3, 32)
        rCtx.fillStyle = 'rgba(255,255,255,0.14)'
        rCtx.fillRect(x + 1, 0, 1, 32)
      }
      for (let y = 0; y < 32; y += 6) {
        rCtx.fillStyle = 'rgba(0,0,0,0.28)'
        rCtx.fillRect(0, y, 32, 1)
      }
    } else if (style === 'thatch') {
      rCtx.fillStyle = colA
      rCtx.fillRect(0, 0, 32, 32)
      for (let x = 0; x < 32; x += 2) {
        for (let y = 0; y < 32; y += 4) {
          rCtx.fillStyle = rand() < 0.5 ? colB : '#e8c77b'
          rCtx.fillRect(x, y + Math.floor(rand() * 2), 1, 3)
        }
      }
    } else {
      for (let y = 0; y < 32; y += 6) {
        const off = (y / 6) % 2 === 0 ? 0 : 4
        for (let x = -4; x < 32; x += 8) {
          rCtx.fillStyle = (x + y) % 16 === 0 ? colA : colB
          rCtx.fillRect(x + off + 1, y + 1, 6, 4)
          rCtx.fillStyle = 'rgba(255,255,255,0.12)'
          rCtx.fillRect(x + off + 1, y + 1, 6, 1)
        }
      }
    }
    return track(toPixelTexture(rC))
  }

  const roofStyleKind = skin.id === 'qingyun' ? 'song' : 'shingle'
  const roof_primary = buildRoofTex(pal.roofPrimaryA, pal.roofPrimaryB, roofStyleKind)
  const roof_secondary = buildRoofTex(pal.roofSecondaryA, pal.roofSecondaryB, roofStyleKind)
  const roof_accent = buildRoofTex(pal.roofAccentA, pal.roofAccentB, roofStyleKind)
  const roof_thatch = buildRoofTex(pal.roofThatchA, pal.roofThatchB, 'thatch')

  // Interior wood planks & stone floor
  const [fwC, fwCtx] = makeCanvas(32, 32)
  fwCtx.fillStyle = '#8b623f'
  fwCtx.fillRect(0, 0, 32, 32)
  for (let y = 0; y < 32; y += 6) {
    fwCtx.fillStyle = y % 12 === 0 ? '#9c714a' : '#7a5434'
    fwCtx.fillRect(0, y, 32, 5)
    fwCtx.fillStyle = '#4e331d'
    fwCtx.fillRect(0, y + 5, 32, 1)
  }
  const floor_wood = track(toPixelTexture(fwC))

  const floor_stone = courtyard

  // Bridge & dock timber planks
  const [plC, plCtx] = makeCanvas(32, 32)
  plCtx.fillStyle = '#996a41'
  plCtx.fillRect(0, 0, 32, 32)
  for (let x = 0; x < 32; x += 6) {
    plCtx.fillStyle = x % 12 === 0 ? '#ab7a4e' : '#855833'
    plCtx.fillRect(x, 0, 5, 32)
    plCtx.fillStyle = '#472c17'
    plCtx.fillRect(x + 5, 0, 1, 32)
  }
  const wood_plank = track(toPixelTexture(plC))
  const bridge_deck = wood_plank

  // Latticed window textures (day glass + warm night emissive glow)
  const [wdC, wdCtx] = makeCanvas(16, 16)
  wdCtx.fillStyle = pal.timberDark
  wdCtx.fillRect(0, 0, 16, 16)
  wdCtx.fillStyle = '#496173'
  wdCtx.fillRect(2, 2, 12, 12)
  wdCtx.fillStyle = '#6f8ea1'
  wdCtx.fillRect(3, 3, 4, 4)
  wdCtx.fillStyle = pal.timberMid
  wdCtx.fillRect(7, 2, 2, 12)
  wdCtx.fillRect(2, 7, 12, 2)
  const windowDayTex = track(toPixelTexture(wdC))

  const [wnC, wnCtx] = makeCanvas(16, 16)
  wnCtx.fillStyle = '#000000'
  wnCtx.fillRect(0, 0, 16, 16)
  wnCtx.fillStyle = pal.windowGlow
  wnCtx.fillRect(2, 2, 12, 12)
  wnCtx.fillStyle = '#fff4c2'
  wnCtx.fillRect(4, 4, 8, 8)
  wnCtx.fillStyle = '#18100a'
  wnCtx.fillRect(7, 2, 2, 12)
  wnCtx.fillRect(2, 7, 12, 2)
  const windowNightEmissiveTex = track(toPixelTexture(wnC))

  // Wooden door texture
  const [drC, drCtx] = makeCanvas(16, 24)
  drCtx.fillStyle = pal.timberDark
  drCtx.fillRect(0, 0, 16, 24)
  drCtx.fillStyle = pal.timberMid
  drCtx.fillRect(2, 2, 12, 22)
  drCtx.fillStyle = pal.timberDark
  drCtx.fillRect(7, 2, 2, 22)
  drCtx.fillStyle = '#e6c16b'
  drCtx.fillRect(5, 12, 2, 2)
  drCtx.fillRect(9, 12, 2, 2)
  const doorTex = track(toPixelTexture(drC))

  const textures: Record<MaterialSlotId, THREE.Texture> = {
    grass,
    road_stone,
    road_dirt,
    courtyard,
    water,
    wall_plaster,
    wall_timber,
    wall_stone,
    roof_primary,
    roof_secondary,
    roof_accent,
    roof_thatch,
    floor_wood,
    floor_stone,
    wood_plank,
    bridge_deck,
  }

  const loader = new THREE.TextureLoader()
  const applyPngOverride = (slot: MaterialSlotId, url: string) => {
    loader.load(url, (loaded) => {
      loaded.magFilter = THREE.NearestFilter
      loaded.minFilter = THREE.NearestFilter
      loaded.generateMipmaps = false
      loaded.wrapS = THREE.RepeatWrapping
      loaded.wrapT = THREE.RepeatWrapping
      loaded.colorSpace = THREE.SRGBColorSpace
      loaded.needsUpdate = true
      textures[slot] = track(loaded)
    })
  }

  return {
    textures,
    windowDayTex,
    windowNightEmissiveTex,
    doorTex,
    dispose: () => {
      for (const t of owned) t.dispose()
    },
    applyPngOverride,
  }
}
