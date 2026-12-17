/**
 * HD-2D Pixel-Art Terrain, Organic Roads, Animated Water, Bridges, Docks, Foliage & Lamps.
 *
 * Clean-room original Three.js builder:
 * - Synthesizes the entire ground plane onto a crisp NearestFilter pixel canvas (PPU=16)
 *   with hand-dithered transitions between grass, cobbled/dirt streets, stone courtyards,
 *   and riverbanks — zero 90-degree Lego cutouts and zero blurry bilinear haze.
 * - Adds 3D arched timber bridge, lakeside wooden dock + bobbing boat, central plaza fountain/well,
 *   shadow-casting layered pixel trees/bamboo clumps, and warm streetlamps that light up at dusk/night!
 */

import * as THREE from 'three'
import { HD2D_PPU, type ThemeSkinDef } from './registry'
import type { Hd2dTownLayout } from './layoutEngine'
import type { ThemeTextureSet } from './pixelTextures'

export interface TerrainBuildResult {
  group: THREE.Group
  waterMesh: THREE.Mesh
  boatGroup: THREE.Group
  lampLights: THREE.PointLight[]
  lampEmissiveMats: THREE.MeshStandardMaterial[]
  foliageGroups: THREE.Group[]
  minimapDataUrl: string
  setTideRing: (ring: number) => void
  dispose: () => void
}

/**
 * Single-source-of-truth walkable surface height sampler for HD-2D worlds.
 * Ensures characters, avatars, labels, and props smoothly climb arched bridges,
 * step onto raised building interior floors, and stand cleanly on docks with zero clipping.
 */
export function sampleHd2dGroundY(layout: Hd2dTownLayout, x: number, z: number): number {
  let y = 0

  // 1. Arched wooden bridge deck surface (box center 0.22 + sin*0.42 + half-thickness 0.09)
  if (layout.hasBridge) {
    const br = layout.bridge
    const halfW = br.width / 2
    const halfD = br.depth / 2
    if (Math.abs(z - br.cz) <= halfD + 0.2 && Math.abs(x - br.cx) <= halfW + 0.35) {
      const rawT = (x - (br.cx - halfW)) / Math.max(0.01, br.width)
      if (rawT >= 0 && rawT <= 1) {
        y = Math.max(y, 0.31 + Math.sin(rawT * Math.PI) * 0.42)
      } else {
        // Smooth ramp on the 0.35-tile approach apron at both bridge ends
        const edgeDist = rawT < 0 ? -rawT * br.width : (rawT - 1) * br.width
        const ramp = Math.max(0, 1 - edgeDist / 0.35)
        y = Math.max(y, 0.31 * ramp)
      }
    }
  }

  // 2. Raised building stone plinth & interior wooden floor (matches buildingBuilder floor.position.y = 0.24)
  for (const b of layout.buildings) {
    const hw = b.blueprint.widthTiles / 2 + 0.14
    const hd = b.blueprint.depthTiles / 2 + 0.14
    if (Math.abs(x - b.cx) <= hw && Math.abs(z - b.cz) <= hd) {
      y = Math.max(y, 0.24)
    }
  }

  // 3. Riverside wooden dock pier surface
  const dk = layout.dock
  if (Math.abs(x - (dk.x + 1.0)) <= 1.35 && Math.abs(z - dk.z) <= 0.85) {
    y = Math.max(y, 0.36)
  }

  return y
}

function hash2(x: number, y: number): number {
  let n = Math.imul(x, 374761393) + Math.imul(y, 668265263)
  n = (n ^ (n >>> 13)) >>> 0
  n = Math.imul(n, 1274126177) >>> 0
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296
}

/** Paint a single razor-sharp pixel-art world canvas (736x480 @ PPU=16) with organic dithered edges! */
function paintGroundCanvas(layout: Hd2dTownLayout, skin: ThemeSkinDef): HTMLCanvasElement {
  const pw = layout.width * HD2D_PPU
  const ph = layout.height * HD2D_PPU
  const canvas = document.createElement('canvas')
  canvas.width = pw
  canvas.height = ph
  const ctx = canvas.getContext('2d')!
  ctx.imageSmoothingEnabled = false
  const pal = skin.palette

  // 1. Lush organic dithered grass base
  ctx.fillStyle = pal.grassBase
  ctx.fillRect(0, 0, pw, ph)
  for (let py = 0; py < ph; py += 2) {
    for (let px = 0; px < pw; px += 2) {
      const n = hash2(px >> 1, py >> 1)
      const wave = Math.sin(px * 0.032 + py * 0.018) * 0.5 + 0.5
      if (n < 0.22 + wave * 0.14) {
        ctx.fillStyle = pal.grassLight
        ctx.fillRect(px, py, 2, 2)
      } else if (n > 0.78) {
        ctx.fillStyle = pal.grassDark
        ctx.fillRect(px, py, 2, 2)
      }
      if (n > 0.992) {
        ctx.fillStyle = n > 0.996 ? pal.flowerA : pal.flowerB
        ctx.fillRect(px, py, 2, 2)
      }
    }
  }

  // Helper to sample smoothly whether a pixel is inside road/plaza/courtyard/water
  const cellAt = (tx: number, tz: number) => {
    const cx = Math.max(0, Math.min(layout.width - 1, tx))
    const cz = Math.max(0, Math.min(layout.height - 1, tz))
    return layout.cells[cz * layout.width + cx]
  }

  // 2. Soft organic dithered roads, courtyards & central town square plaza
  const isStoneTheme = skin.mainRoadMaterial === 'road_stone'
  for (let py = 0; py < ph; py += 2) {
    const tzFloat = py / HD2D_PPU
    const tz = Math.floor(tzFloat)
    for (let px = 0; px < pw; px += 2) {
      const txFloat = px / HD2D_PPU
      const tx = Math.floor(txFloat)
      const c = cellAt(tx, tz)
      const n = hash2(px + 91, py + 37)

      // Check proximity to road/plaza/courtyard for organic dithered edge blending
      let roadWeight = 0
      let isPlaza = false
      let isCourtyard = false
      for (let dz = -1; dz <= 1; dz++) {
        for (let dx = -1; dx <= 1; dx++) {
          const nc = cellAt(tx + dx, tz + dz)
          if (nc === 'road' || nc === 'plaza' || nc === 'courtyard') {
            const dist = Math.hypot(tx + dx + 0.5 - txFloat, tz + dz + 0.5 - tzFloat)
            const w = Math.max(0, 1.05 - dist * 0.85)
            if (w > roadWeight) {
              roadWeight = w
              isPlaza = nc === 'plaza'
              isCourtyard = nc === 'courtyard'
            }
          }
        }
      }

      if (c === 'water') continue
      if (roadWeight > 0.34 + n * 0.24) {
        if (isPlaza || isCourtyard || isStoneTheme) {
          // Crisp hand-laid pixel flagstones & cobblestone pattern
          const brickRow = Math.floor(py / 6)
          const off = brickRow % 2 === 0 ? 0 : 4
          const localX = (px + off) % 10
          const localY = py % 6
          if (localX === 0 || localY === 0) {
            ctx.fillStyle = pal.roadGrout
          } else {
            const tileTone = hash2(Math.floor((px + off) / 10), brickRow)
            ctx.fillStyle = tileTone < 0.5 ? pal.roadStoneA : pal.roadStoneB
          }
          ctx.fillRect(px, py, 2, 2)
        } else {
          // Warm autumn gravel & dirt village road
          ctx.fillStyle = n < 0.65 ? pal.roadDirtA : n < 0.9 ? pal.roadDirtB : pal.roadStoneA
          ctx.fillRect(px, py, 2, 2)
        }
      }
    }
  }

  // 3. Organic recessed earthen/sandy/icy banks & deep water bed for ALL 6 topologies!
  const shoreWidth = skin.hasBeachSand ? 1.6 : 0.72
  for (let py = 0; py < ph; py += 2) {
    const tzFloat = py / HD2D_PPU
    const tz = Math.floor(tzFloat)
    for (let px = 0; px < pw; px += 2) {
      const txFloat = px / HD2D_PPU
      const tx = Math.floor(txFloat)
      const c = cellAt(tx, tz)
      const jitter = (hash2(px, py) - 0.5) * 0.34
      if (c === 'water') {
        ctx.fillStyle = pal.waterDeep
        ctx.fillRect(px, py, 2, 2)
        continue
      }
      // Check distance to nearest water cell for organic sandy beach / bank transition
      let nearWaterDist = 99
      const rad = skin.hasBeachSand ? 2 : 1
      for (let dz = -rad; dz <= rad; dz++) {
        for (let dx = -rad; dx <= rad; dx++) {
          if (cellAt(tx + dx, tz + dz) === 'water') {
            const d = Math.hypot(tx + dx + 0.5 - txFloat, tz + dz + 0.5 - tzFloat)
            if (d < nearWaterDist) nearWaterDist = d
          }
        }
      }
      if (nearWaterDist <= shoreWidth + jitter) {
        if (skin.hasBeachSand) {
          ctx.fillStyle = hash2(px + 13, py + 7) < 0.65 ? pal.bankEarth : pal.roadDirtB
        } else {
          ctx.fillStyle = hash2(px + 13, py + 7) < 0.5 ? pal.bankEarth : pal.roadGrout
        }
        ctx.fillRect(px, py, 2, 2)
      }
    }
  }

  // 4. Soft dark ambient occlusion shadow aprons under buildings so structures look grounded
  ctx.fillStyle = 'rgba(20, 16, 12, 0.24)'
  for (const b of layout.buildings) {
    const bx = Math.round((b.cx - b.blueprint.widthTiles / 2 - 0.35) * HD2D_PPU)
    const bz = Math.round((b.cz - b.blueprint.depthTiles / 2 - 0.25) * HD2D_PPU)
    const bw = Math.round((b.blueprint.widthTiles + 0.7) * HD2D_PPU)
    const bd = Math.round((b.blueprint.depthTiles + 0.65) * HD2D_PPU)
    ctx.fillRect(bx, bz, bw, bd)
  }

  return canvas
}

/** Synthesize a crisp 32x40 pixel-art tree or bamboo grove sprite texture (zero Minecraft cubes!) */
function buildFoliageSpriteTexture(skin: ThemeSkinDef, variant: number): THREE.CanvasTexture {
  const c = document.createElement('canvas')
  c.width = 32
  c.height = 40
  const ctx = c.getContext('2d')!
  ctx.imageSmoothingEnabled = false
  const pal = skin.palette
  const outline = '#1e1915'

  if (skin.foliageStyle === 'snow_spruce') {
    // Crisp winter snow-dusted alpine spruce pine tree
    ctx.fillStyle = outline
    ctx.fillRect(13, 30, 6, 9)
    ctx.fillStyle = pal.trunkColor
    ctx.fillRect(14, 31, 4, 7)
    const tiers: Array<[number, number, number]> = [
      [5, 22, 22],
      [7, 15, 18],
      [10, 9, 12],
      [13, 4, 6],
    ]
    for (const [x, y, w] of tiers) {
      ctx.fillStyle = outline
      ctx.fillRect(x - 1, y, w + 2, 8)
      ctx.fillStyle = pal.foliageB
      ctx.fillRect(x, y + 1, w, 6)
      ctx.fillStyle = pal.foliageA
      ctx.fillRect(x + 2, y + 1, Math.max(2, w - 4), 4)
      // Crisp snow cap resting on upper pine branches!
      ctx.fillStyle = pal.foliageHighlight
      ctx.fillRect(x + 1, y, Math.max(2, w - 2), 2)
    }
  } else if (skin.foliageStyle === 'tropical_palm') {
    // Swaying curved tropical palm trunk + radiating fronds + coconuts
    for (let i = 0; i < 20; i++) {
      const tx = 14 + Math.round(Math.sin(i * 0.14) * 2.5)
      const ty = 37 - i
      ctx.fillStyle = outline
      ctx.fillRect(tx - 1, ty, 5, 2)
      ctx.fillStyle = i % 3 === 0 ? pal.timberDark : pal.trunkColor
      ctx.fillRect(tx, ty, 3, 2)
    }
    const fronds: Array<[number, number, number, number, string]> = [
      [3, 13, 13, 4, pal.foliageB],
      [16, 13, 13, 4, pal.foliageB],
      [5, 8, 12, 4, pal.foliageA],
      [15, 8, 12, 4, pal.foliageA],
      [10, 5, 12, 4, pal.foliageHighlight],
      [2, 16, 8, 3, pal.foliageA],
      [22, 16, 8, 3, pal.foliageA],
    ]
    for (const [x, y, w, h, col] of fronds) {
      ctx.fillStyle = outline
      ctx.fillRect(x - 1, y, w + 2, h)
      ctx.fillStyle = col
      ctx.fillRect(x, y, w, h)
    }
    // Coconuts under crown
    ctx.fillStyle = '#5c381c'
    ctx.fillRect(14, 15, 2, 2)
    ctx.fillRect(17, 15, 2, 2)
  } else if (skin.foliageStyle === 'bamboo_willow' && variant !== 2) {
    // Graceful Song-dynasty bamboo stalks + fluttering layered jade leaf clusters
    const stalks = [
      { x: 9, top: 6 },
      { x: 15, top: 3 },
      { x: 21, top: 8 },
    ]
    for (const st of stalks) {
      ctx.fillStyle = outline
      ctx.fillRect(st.x - 1, st.top, 4, 39 - st.top)
      ctx.fillStyle = '#4e8044'
      ctx.fillRect(st.x, st.top + 1, 2, 37 - st.top)
      ctx.fillStyle = '#84ba6e'
      for (let ny = st.top + 5; ny < 36; ny += 6) {
        ctx.fillRect(st.x, ny, 2, 1)
      }
    }
    // Organic pixel bamboo leaf clusters
    const clusters: Array<[number, number, number, number, string]> = [
      [4, 8, 10, 5, pal.foliageB],
      [11, 3, 12, 6, pal.foliageA],
      [17, 7, 11, 5, pal.foliageB],
      [7, 13, 13, 5, pal.foliageA],
      [14, 11, 12, 5, pal.foliageHighlight],
      [10, 5, 8, 3, pal.foliageHighlight],
      [5, 19, 9, 4, pal.foliageB],
      [18, 17, 10, 4, pal.foliageA],
    ]
    for (const [x, y, w, h, col] of clusters) {
      ctx.fillStyle = outline
      ctx.fillRect(x - 1, y, w + 2, h)
      ctx.fillRect(x, y - 1, w, h + 2)
      ctx.fillStyle = col
      ctx.fillRect(x, y, w, h)
    }
    // Mossy stone base
    ctx.fillStyle = outline
    ctx.fillRect(7, 35, 18, 4)
    ctx.fillStyle = pal.stoneWallA
    ctx.fillRect(8, 36, 16, 2)
  } else {
    // Hand-dithered rounded HD-2D canopy tree (Weeping Willow or Golden Autumn Oak)
    // Trunk with root flare
    ctx.fillStyle = outline
    ctx.fillRect(12, 22, 8, 17)
    ctx.fillRect(10, 36, 12, 3)
    ctx.fillStyle = pal.trunkColor
    ctx.fillRect(13, 23, 6, 15)
    ctx.fillRect(11, 37, 10, 2)
    ctx.fillStyle = 'rgba(255,255,255,0.12)'
    ctx.fillRect(14, 24, 2, 13)

    // Layered organic rounded leaf canopy via pixel circles + dither highlights
    const mainCol = variant === 0 ? pal.foliageA : variant === 1 ? pal.foliageB : pal.foliageHighlight
    const shadeCol = pal.foliageB
    const hiCol = pal.foliageHighlight
    const puffs: Array<[number, number, number]> = [
      [16, 13, 10],
      [9, 17, 7],
      [23, 17, 7],
      [16, 20, 8],
      [13, 10, 6],
      [20, 11, 6],
    ]
    for (let y = 1; y < 30; y++) {
      for (let x = 1; x < 31; x++) {
        let inside = false
        let nearEdge = false
        for (const [cx, cy, r] of puffs) {
          const d = Math.hypot(x - cx, y - cy)
          if (d <= r) inside = true
          else if (d <= r + 1.25) nearEdge = true
        }
        if (inside) {
          const n = hash2(x * 7 + variant * 13, y * 11)
          if (y < 12 && n > 0.35) ctx.fillStyle = hiCol
          else if (y > 20 || n < 0.25) ctx.fillStyle = shadeCol
          else ctx.fillStyle = mainCol
          ctx.fillRect(x, y, 1, 1)
        } else if (nearEdge) {
          ctx.fillStyle = outline
          ctx.fillRect(x, y, 1, 1)
        }
      }
    }
  }

  const tex = new THREE.CanvasTexture(c)
  tex.magFilter = THREE.NearestFilter
  tex.minFilter = THREE.NearestFilter
  tex.generateMipmaps = false
  tex.colorSpace = THREE.SRGBColorSpace
  tex.needsUpdate = true
  return tex
}

/** Create a crisp HD-2D crossed pixel-art tree/bamboo cluster (organic silhouette, casts real shadows!) */
function createFoliageGroup(
  tex: THREE.CanvasTexture,
  scale: number,
  geometries: THREE.BufferGeometry[],
  materials: THREE.Material[],
): THREE.Group {
  const g = new THREE.Group()
  const mat = new THREE.MeshStandardMaterial({
    map: tex,
    emissive: new THREE.Color('#ffffff'),
    emissiveMap: tex,
    emissiveIntensity: 0.14,
    alphaTest: 0.5,
    side: THREE.DoubleSide,
    roughness: 0.9,
  })
  materials.push(mat)

  const planeGeo = new THREE.PlaneGeometry(2.4, 3.0)
  geometries.push(planeGeo)

  // Primary front-facing pixel canopy + angled cross card for lush 3D volume from any pitch/yaw!
  const cardA = new THREE.Mesh(planeGeo, mat)
  cardA.position.y = 1.48
  cardA.castShadow = true
  cardA.receiveShadow = true

  const cardB = new THREE.Mesh(planeGeo, mat)
  cardB.position.y = 1.48
  cardB.rotation.y = Math.PI * 0.38
  cardB.castShadow = true
  cardB.receiveShadow = true

  // Soft ground shadow disc beneath tree
  const shGeo = new THREE.CircleGeometry(0.92, 12)
  const shMat = new THREE.MeshBasicMaterial({
    color: 0x12100a,
    transparent: true,
    opacity: 0.28,
    depthWrite: false,
  })
  geometries.push(shGeo)
  materials.push(shMat)
  const sh = new THREE.Mesh(shGeo, shMat)
  sh.rotation.x = -Math.PI / 2
  sh.position.y = 0.025

  g.add(sh, cardA, cardB)
  g.scale.setScalar(scale)
  return g
}

export function buildHd2dTerrain(
  layout: Hd2dTownLayout,
  skin: ThemeSkinDef,
  texSet: ThemeTextureSet,
): TerrainBuildResult {
  const group = new THREE.Group()
  const geometries: THREE.BufferGeometry[] = []
  const materials: THREE.Material[] = []
  const textures: THREE.Texture[] = []
  const lampLights: THREE.PointLight[] = []
  const lampEmissiveMats: THREE.MeshStandardMaterial[] = []
  const foliageGroups: THREE.Group[] = []

  // 1. Crisp Pixel-Art Ground Plane
  const groundCanvas = paintGroundCanvas(layout, skin)
  const groundTex = new THREE.CanvasTexture(groundCanvas)
  groundTex.magFilter = THREE.NearestFilter
  groundTex.minFilter = THREE.NearestFilter
  groundTex.generateMipmaps = false
  groundTex.colorSpace = THREE.SRGBColorSpace
  textures.push(groundTex)

  const groundGeo = new THREE.PlaneGeometry(layout.width, layout.height)
  const groundMat = new THREE.MeshStandardMaterial({
    map: groundTex,
    roughness: 0.94,
    metalness: 0.0,
  })
  geometries.push(groundGeo)
  materials.push(groundMat)

  const groundMesh = new THREE.Mesh(groundGeo, groundMat)
  groundMesh.rotation.x = -Math.PI / 2
  groundMesh.position.set(layout.width / 2, 0, layout.height / 2)
  groundMesh.receiveShadow = true
  groundMesh.name = 'hd2d-ground'
  group.add(groundMesh)

  // 2. Translucent Animated Water Layer (full coastal ocean for island/peninsula, winding river ribbon otherwise!)
  const waterTex = texSet.textures.water.clone()
  waterTex.repeat.set(layout.hasOceanPerimeter ? 18 : 3, 14)
  waterTex.needsUpdate = true
  textures.push(waterTex)

  let waterGeo: THREE.BufferGeometry
  if (layout.hasOceanPerimeter || !layout.hasBridge) {
    // Build water mesh strictly covering water cells + outer ocean margin so tide & coasts shimmer!
    const verts: number[] = []
    const uvs: number[] = []
    const indices: number[] = []
    let vCount = 0
    const addQuad = (x0: number, z0: number, x1: number, z1: number, y = 0.04) => {
      verts.push(x0, y, z0, x1, y, z0, x0, y, z1, x1, y, z1)
      uvs.push(x0 / 4, z0 / 4, x1 / 4, z0 / 4, x0 / 4, z1 / 4, x1 / 4, z1 / 4)
      indices.push(vCount, vCount + 2, vCount + 1, vCount + 1, vCount + 2, vCount + 3)
      vCount += 4
    }
    for (let z = 0; z < layout.height; z++) {
      for (let x = 0; x < layout.width; x++) {
        if (layout.cells[z * layout.width + x] === 'water') {
          addQuad(x, z, x + 1, z + 1)
        }
      }
    }
    if (layout.hasOceanPerimeter) {
      // Wide surrounding open ocean skirt around the island/peninsula!
      addQuad(-24, -24, layout.width + 24, 0, 0.02)
      addQuad(-24, layout.height, layout.width + 24, layout.height + 24, 0.02)
      addQuad(-24, 0, 0, layout.height, 0.02)
      addQuad(layout.width, 0, layout.width + 24, layout.height, 0.02)
    }
    waterGeo = new THREE.BufferGeometry()
    waterGeo.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3))
    waterGeo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2))
    waterGeo.setIndex(indices)
    waterGeo.computeVertexNormals()
  } else {
    const segsZ = layout.height - 1
    const waterVerts: number[] = []
    const waterUvs: number[] = []
    const waterIndices: number[] = []
    for (let z = 0; z < layout.height; z++) {
      const cx = layout.riverCenterX[z]
      const hw = layout.riverHalfW[z] + 0.15
      waterVerts.push(cx - hw, 0.04, z)
      waterVerts.push(cx + hw, 0.04, z)
      waterUvs.push(0, z / 3)
      waterUvs.push(1, z / 3)
      if (z < segsZ) {
        const i0 = z * 2
        waterIndices.push(i0, i0 + 2, i0 + 1, i0 + 1, i0 + 2, i0 + 3)
      }
    }
    waterGeo = new THREE.BufferGeometry()
    waterGeo.setAttribute('position', new THREE.Float32BufferAttribute(waterVerts, 3))
    waterGeo.setAttribute('uv', new THREE.Float32BufferAttribute(waterUvs, 2))
    waterGeo.setIndex(waterIndices)
    waterGeo.computeVertexNormals()
  }

  const waterMat = new THREE.MeshStandardMaterial({
    map: waterTex,
    transparent: true,
    opacity: 0.88,
    roughness: 0.25,
    metalness: 0.12,
  })
  geometries.push(waterGeo)
  materials.push(waterMat)
  const waterMesh = new THREE.Mesh(waterGeo, waterMat)
  waterMesh.receiveShadow = true
  group.add(waterMesh)

  // Battle Royale Rising Tide Ring visual overlay (floods outer island inward as ring 1..5 shrinks!)
  const tideRingGeo = new THREE.RingGeometry(28, 64, 48)
  const tideRingMat = new THREE.MeshBasicMaterial({
    color: skin.palette.waterMid,
    transparent: true,
    opacity: 0.56,
    side: THREE.DoubleSide,
    depthWrite: false,
  })
  geometries.push(tideRingGeo)
  materials.push(tideRingMat)
  const tideRingMesh = new THREE.Mesh(tideRingGeo, tideRingMat)
  tideRingMesh.rotation.x = -Math.PI / 2
  tideRingMesh.position.set(layout.plazaCenter.x, 0.09, layout.plazaCenter.z)
  tideRingMesh.visible = false
  group.add(tideRingMesh)

  const setTideRing = (ring: number) => {
    const r = Math.max(0, Math.min(5, Math.floor(ring)))
    if (r <= 0) {
      tideRingMesh.visible = false
      return
    }
    tideRingMesh.visible = true
    const safeScale = Math.max(0.24, 1.0 - r * 0.145)
    tideRingMesh.scale.set(safeScale, safeScale, 1)
  }

  // 3. Arched Timber & Stone Bridge crossing the river (only on river topologies!)
  const bridgeGroup = new THREE.Group()
  const br = layout.bridge
  const plankMat = new THREE.MeshStandardMaterial({ map: texSet.textures.bridge_deck, roughness: 0.88 })
  const railMat = new THREE.MeshStandardMaterial({ color: skin.palette.timberDark, roughness: 0.85 })
  const stonePierMat = new THREE.MeshStandardMaterial({ color: skin.palette.stoneWallB, roughness: 0.92 })
  materials.push(plankMat, railMat, stonePierMat)

  if (layout.hasBridge) {
    const deckSegs = 7
    const segW = br.width / deckSegs
    for (let i = 0; i < deckSegs; i++) {
      const t = (i + 0.5) / deckSegs
      const archY = 0.22 + Math.sin(t * Math.PI) * 0.42
      const slope = Math.cos(t * Math.PI) * 0.14
      const segGeo = new THREE.BoxGeometry(segW + 0.08, 0.18, br.depth)
      geometries.push(segGeo)
      const seg = new THREE.Mesh(segGeo, plankMat)
      seg.position.set(br.cx - br.width / 2 + (i + 0.5) * segW, archY, br.cz)
      seg.rotation.z = slope
      seg.castShadow = true
      seg.receiveShadow = true
      bridgeGroup.add(seg)

      // Left & right bridge balustrade posts
      for (const side of [-1, 1]) {
        const postGeo = new THREE.BoxGeometry(0.14, 0.62, 0.14)
        geometries.push(postGeo)
        const post = new THREE.Mesh(postGeo, railMat)
        post.position.set(br.cx - br.width / 2 + (i + 0.5) * segW, archY + 0.34, br.cz + side * (br.depth / 2 - 0.1))
        post.castShadow = true
        bridgeGroup.add(post)
      }
    }
    // Bridge side handrails
    for (const side of [-1, 1]) {
      const railGeo = new THREE.BoxGeometry(br.width, 0.1, 0.12)
      geometries.push(railGeo)
      const rail = new THREE.Mesh(railGeo, railMat)
      rail.position.set(br.cx, 0.88, br.cz + side * (br.depth / 2 - 0.1))
      rail.castShadow = true
      bridgeGroup.add(rail)
    }
    group.add(bridgeGroup)
  }

  // 4. Scenic Wooden Dock Pier + Moored Rowboat
  const dockGroup = new THREE.Group()
  const dockDeckGeo = new THREE.BoxGeometry(2.6, 0.16, 1.55)
  geometries.push(dockDeckGeo)
  const dockDeck = new THREE.Mesh(dockDeckGeo, plankMat)
  dockDeck.position.set(layout.dock.x + 1.0, 0.28, layout.dock.z)
  dockDeck.castShadow = true
  dockDeck.receiveShadow = true
  dockGroup.add(dockDeck)
  for (const px of [layout.dock.x - 0.1, layout.dock.x + 1.0, layout.dock.x + 2.1]) {
    for (const pz of [layout.dock.z - 0.62, layout.dock.z + 0.62]) {
      const pileGeo = new THREE.BoxGeometry(0.16, 0.72, 0.16)
      geometries.push(pileGeo)
      const pile = new THREE.Mesh(pileGeo, railMat)
      pile.position.set(px, 0.32, pz)
      pile.castShadow = true
      dockGroup.add(pile)
    }
  }
  group.add(dockGroup)

  const boatGroup = new THREE.Group()
  const boatHullGeo = new THREE.BoxGeometry(1.55, 0.24, 0.72)
  const boatSeatGeo = new THREE.BoxGeometry(0.22, 0.08, 0.64)
  geometries.push(boatHullGeo, boatSeatGeo)
  const boatHull = new THREE.Mesh(boatHullGeo, railMat)
  boatHull.castShadow = true
  const boatSeat = new THREE.Mesh(boatSeatGeo, plankMat)
  boatSeat.position.y = 0.14
  boatGroup.add(boatHull, boatSeat)
  boatGroup.position.set(layout.dock.x + 2.6, 0.14, layout.dock.z + 0.9)
  boatGroup.rotation.y = 0.28
  group.add(boatGroup)

  // 5. Central Plaza Landmark (Stone Fountain for Mistbrook / Ornamental Lotus Lantern Well for Qingyun)
  const plazaLandmark = new THREE.Group()
  const basinGeo = new THREE.CylinderGeometry(1.05, 1.18, 0.42, 8)
  const basinWaterGeo = new THREE.CylinderGeometry(0.86, 0.86, 0.36, 8)
  const spireGeo = new THREE.BoxGeometry(0.42, 1.15, 0.42)
  const basinWaterMat = new THREE.MeshStandardMaterial({
    color: skin.palette.waterMid,
    roughness: 0.2,
    metalness: 0.1,
  })
  geometries.push(basinGeo, basinWaterGeo, spireGeo)
  materials.push(basinWaterMat)

  const basin = new THREE.Mesh(basinGeo, stonePierMat)
  basin.position.y = 0.21
  basin.castShadow = true
  basin.receiveShadow = true
  const basinWater = new THREE.Mesh(basinWaterGeo, basinWaterMat)
  basinWater.position.y = 0.26
  const spire = new THREE.Mesh(spireGeo, stonePierMat)
  spire.position.y = 0.75
  spire.castShadow = true
  plazaLandmark.add(basin, basinWater, spire)
  plazaLandmark.position.set(layout.plazaCenter.x, 0, layout.plazaCenter.z)
  group.add(plazaLandmark)

  // 6. Warm Streetlamps (real PointLights that glow softly at dusk/night!)
  const postGeo = new THREE.BoxGeometry(0.14, 1.85, 0.14)
  const capGeo = new THREE.BoxGeometry(0.42, 0.12, 0.42)
  const bulbGeo = new THREE.BoxGeometry(0.28, 0.32, 0.28)
  const ironMat = new THREE.MeshStandardMaterial({ color: '#2f323b', roughness: 0.7, metalness: 0.4 })
  geometries.push(postGeo, capGeo, bulbGeo)
  materials.push(ironMat)

  for (let i = 0; i < layout.lamps.length; i++) {
    const l = layout.lamps[i]
    const lampG = new THREE.Group()
    const post = new THREE.Mesh(postGeo, ironMat)
    post.position.y = 0.92
    post.castShadow = true
    const bulbMat = new THREE.MeshStandardMaterial({
      color: '#ffe29c',
      emissive: new THREE.Color(skin.palette.lanternGlow),
      emissiveIntensity: 0.15,
      roughness: 0.4,
    })
    materials.push(bulbMat)
    lampEmissiveMats.push(bulbMat)
    const bulb = new THREE.Mesh(bulbGeo, bulbMat)
    bulb.position.y = 1.96
    const cap = new THREE.Mesh(capGeo, ironMat)
    cap.position.y = 2.16
    lampG.add(post, bulb, cap)
    lampG.position.set(l.x, 0, l.z)
    group.add(lampG)

    // Keep point light count lean (first 6 primary square/bridge lamps cast real warm pools!)
    if (i < 6) {
      const pt = new THREE.PointLight(new THREE.Color(skin.palette.lanternGlow), 0, 8.8, 1.65)
      pt.position.set(l.x, 2.05, l.z)
      group.add(pt)
      lampLights.push(pt)
    }
  }

  // 7. Framing Trees & Bamboo Groves (3 shared crisp pixel-art sprite variants!)
  const foliageTextures = [0, 1, 2].map((v) => {
    const t = buildFoliageSpriteTexture(skin, v)
    textures.push(t)
    return t
  })
  for (const f of layout.foliage) {
    const fg = createFoliageGroup(foliageTextures[f.variant % 3], f.scale, geometries, materials)
    fg.position.set(f.x, 0, f.z)
    group.add(fg)
    foliageGroups.push(fg)
  }

  // 8. Synthesize crisp 1:1 synchronized HD-2D minimap data URL (ground + roofs + bridge + fountain!)
  const miniCanvas = document.createElement('canvas')
  miniCanvas.width = 276
  miniCanvas.height = 180
  const mctx = miniCanvas.getContext('2d')!
  mctx.imageSmoothingEnabled = false
  mctx.drawImage(groundCanvas, 0, 0, miniCanvas.width, miniCanvas.height)
  const sx = miniCanvas.width / layout.width
  const sz = miniCanvas.height / layout.height
  if (layout.hasBridge) {
    mctx.fillStyle = '#996a41'
    mctx.fillRect(
      (layout.bridge.cx - layout.bridge.width / 2) * sx,
      (layout.bridge.cz - layout.bridge.depth / 2) * sz,
      layout.bridge.width * sx,
      layout.bridge.depth * sz,
    )
  }
  // Draw plaza fountain
  mctx.fillStyle = skin.palette.waterMid
  mctx.beginPath()
  mctx.arc(layout.plazaCenter.x * sx, layout.plazaCenter.z * sz, 5, 0, Math.PI * 2)
  mctx.fill()
  // Draw each 3D building roof footprint in matching theme roof color
  for (const b of layout.buildings) {
    const rw = b.blueprint.widthTiles * sx
    const rd = b.blueprint.depthTiles * sz
    const rx = (b.cx - b.blueprint.widthTiles / 2) * sx
    const rz = (b.cz - b.blueprint.depthTiles / 2) * sz
    mctx.fillStyle =
      b.blueprint.roofMaterial === 'roof_secondary'
        ? skin.palette.roofSecondaryA
        : b.blueprint.roofMaterial === 'roof_accent'
          ? skin.palette.roofAccentA
          : b.blueprint.roofMaterial === 'roof_thatch'
            ? skin.palette.roofThatchA
            : skin.palette.roofPrimaryA
    mctx.fillRect(rx, rz, rw, rd)
    mctx.strokeStyle = 'rgba(20, 16, 12, 0.72)'
    mctx.lineWidth = 1.5
    mctx.strokeRect(rx, rz, rw, rd)
  }
  const minimapDataUrl = miniCanvas.toDataURL('image/png')

  return {
    group,
    waterMesh,
    boatGroup,
    lampLights,
    lampEmissiveMats,
    foliageGroups,
    minimapDataUrl,
    setTideRing,
    dispose: () => {
      for (const g of geometries) g.dispose()
      for (const m of materials) m.dispose()
      for (const t of textures) t.dispose()
    },
  }
}
