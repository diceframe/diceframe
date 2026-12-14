/**
 * HD-2D Parametric 3D Pixel-Textured Buildings + Rich Interiors + Hover/Enter Roof Peel-Away.
 *
 * Clean-room original Three.js generator driven purely by `BuildingBlueprintDef`:
 * - Supports Song-dynasty curved-eave slate roofs (`song_gable`), European timber-framed
 *   gables (`timber_gable`), and hipped roofs (`hipped`).
 * - Renders true interior floors & 3D pixel furniture (tables, counters, bookshelves,
 *   glowing blacksmith forge, anvil, beds, rugs, crates) that become visible when hovering
 *   over the roof or stepping inside!
 * - Latticed windows dynamically illuminate at dusk & night via `emissiveIntensity`.
 */

import * as THREE from 'three'
import type { FurnitureKind, ThemeSkinDef } from './registry'
import type { Hd2dTownLayout, PlacedBuilding } from './layoutEngine'
import type { ThemeTextureSet } from './pixelTextures'

export interface BuiltHd2dBuilding {
  id: string
  locationId: string
  name: string
  placed: PlacedBuilding
  group: THREE.Group
  roofGroup: THREE.Group
  frontCutawayGroup: THREE.Group
  interiorLight: THREE.PointLight
  roofMaterials: THREE.MeshStandardMaterial[]
  windowMaterials: THREE.MeshStandardMaterial[]
  porchLanternMats: THREE.MeshStandardMaterial[]
  /** 0 = roof closed, 1 = roof fully peeled open */
  peelTarget: number
  peelCurrent: number
  baseRoofY: number
}

export interface BuildingsBuildResult {
  group: THREE.Group
  buildings: BuiltHd2dBuilding[]
  dispose: () => void
}

function cloneRepeatTex(
  src: THREE.Texture,
  repX: number,
  repY: number,
  tracked: THREE.Texture[],
): THREE.Texture {
  const t = src.clone()
  t.repeat.set(Math.max(0.5, repX), Math.max(0.5, repY))
  t.needsUpdate = true
  tracked.push(t)
  return t
}

function buildInteriorFurniture(
  kind: FurnitureKind,
  geometries: THREE.BufferGeometry[],
  materials: THREE.Material[],
): THREE.Group {
  const g = new THREE.Group()
  const woodMat = new THREE.MeshStandardMaterial({ color: '#7a4e2c', roughness: 0.85 })
  const darkWoodMat = new THREE.MeshStandardMaterial({ color: '#4d301a', roughness: 0.88 })
  const stoneMat = new THREE.MeshStandardMaterial({ color: '#6b7075', roughness: 0.9 })
  materials.push(woodMat, darkWoodMat, stoneMat)

  const addBox = (
    w: number,
    h: number,
    d: number,
    x: number,
    y: number,
    z: number,
    mat: THREE.Material,
  ) => {
    const geo = new THREE.BoxGeometry(w, h, d)
    geometries.push(geo)
    const m = new THREE.Mesh(geo, mat)
    m.position.set(x, y, z)
    m.castShadow = true
    m.receiveShadow = true
    g.add(m)
  }

  if (kind === 'table') {
    addBox(1.05, 0.12, 0.72, 0, 0.56, 0, woodMat)
    for (const sx of [-0.42, 0.42]) {
      for (const sz of [-0.26, 0.26]) {
        addBox(0.1, 0.52, 0.1, sx, 0.26, sz, darkWoodMat)
      }
    }
    // Two cozy side stools
    addBox(0.32, 0.34, 0.32, -0.78, 0.17, 0, darkWoodMat)
    addBox(0.32, 0.34, 0.32, 0.78, 0.17, 0, darkWoodMat)
    // Ceramic teapot on table
    const potMat = new THREE.MeshStandardMaterial({ color: '#d9d3c3', roughness: 0.5 })
    materials.push(potMat)
    addBox(0.18, 0.16, 0.18, 0.08, 0.7, 0, potMat)
  } else if (kind === 'counter') {
    addBox(2.2, 0.72, 0.56, 0, 0.36, 0, woodMat)
    addBox(2.3, 0.1, 0.64, 0, 0.76, 0, darkWoodMat)
  } else if (kind === 'bookshelf') {
    addBox(1.35, 1.45, 0.42, 0, 0.725, 0, darkWoodMat)
    const bookColors = ['#a63c32', '#385c78', '#b88e3e', '#4b7347']
    for (let row = 0; row < 3; row++) {
      const bm = new THREE.MeshStandardMaterial({ color: bookColors[row % bookColors.length], roughness: 0.8 })
      materials.push(bm)
      addBox(1.12, 0.24, 0.26, 0, 0.35 + row * 0.4, 0.12, bm)
    }
  } else if (kind === 'forge') {
    addBox(1.25, 0.85, 0.95, 0, 0.425, 0, stoneMat)
    const emberMat = new THREE.MeshStandardMaterial({
      color: '#ff6c1f',
      emissive: new THREE.Color('#ff7c24'),
      emissiveIntensity: 1.4,
      roughness: 0.4,
    })
    materials.push(emberMat)
    addBox(0.68, 0.26, 0.56, 0, 0.88, 0.08, emberMat)
  } else if (kind === 'anvil') {
    const ironMat = new THREE.MeshStandardMaterial({ color: '#393e46', roughness: 0.5, metalness: 0.6 })
    materials.push(ironMat)
    addBox(0.45, 0.36, 0.45, 0, 0.18, 0, darkWoodMat)
    addBox(0.68, 0.24, 0.34, 0, 0.48, 0, ironMat)
  } else if (kind === 'bed') {
    const quiltMat = new THREE.MeshStandardMaterial({ color: '#9c4338', roughness: 0.92 })
    const pillowMat = new THREE.MeshStandardMaterial({ color: '#f2e8d5', roughness: 0.9 })
    materials.push(quiltMat, pillowMat)
    addBox(1.15, 0.34, 1.55, 0, 0.17, 0, darkWoodMat)
    addBox(1.04, 0.18, 1.15, 0, 0.42, 0.16, quiltMat)
    addBox(0.84, 0.16, 0.34, 0, 0.44, -0.52, pillowMat)
  } else if (kind === 'rug') {
    const rugMat = new THREE.MeshStandardMaterial({ color: '#8f3a32', roughness: 0.95 })
    materials.push(rugMat)
    addBox(1.9, 0.03, 1.35, 0, 0.02, 0, rugMat)
  } else if (kind === 'crate') {
    addBox(0.62, 0.58, 0.62, 0, 0.29, 0, woodMat)
    addBox(0.46, 0.44, 0.46, 0.42, 0.22, 0.22, darkWoodMat)
  } else if (kind === 'lantern_stand') {
    addBox(0.16, 1.05, 0.16, 0, 0.52, 0, darkWoodMat)
    const glowMat = new THREE.MeshStandardMaterial({
      color: '#ffe8a8',
      emissive: new THREE.Color('#ffaa42'),
      emissiveIntensity: 1.1,
    })
    materials.push(glowMat)
    addBox(0.3, 0.34, 0.3, 0, 1.12, 0, glowMat)
  } else if (kind === 'altar') {
    const clothMat = new THREE.MeshStandardMaterial({ color: '#9c2f2f', roughness: 0.9 })
    const goldMat = new THREE.MeshStandardMaterial({
      color: '#f2ca6b',
      emissive: new THREE.Color('#e8a838'),
      emissiveIntensity: 0.6,
      roughness: 0.4,
    })
    materials.push(clothMat, goldMat)
    addBox(1.5, 0.78, 0.72, 0, 0.39, 0, stoneMat)
    addBox(1.1, 0.12, 0.76, 0, 0.74, 0.04, clothMat)
    addBox(0.16, 0.34, 0.16, -0.44, 0.95, 0, goldMat)
    addBox(0.16, 0.34, 0.16, 0.44, 0.95, 0, goldMat)
    addBox(0.34, 0.22, 0.24, 0, 0.9, 0, goldMat)
  } else if (kind === 'cauldron') {
    const ironMat = new THREE.MeshStandardMaterial({ color: '#2b2f38', roughness: 0.6, metalness: 0.5 })
    const brewMat = new THREE.MeshStandardMaterial({
      color: '#5de09a',
      emissive: new THREE.Color('#2fb872'),
      emissiveIntensity: 1.4,
      roughness: 0.3,
    })
    materials.push(ironMat, brewMat)
    addBox(0.86, 0.62, 0.86, 0, 0.36, 0, ironMat)
    addBox(0.66, 0.12, 0.66, 0, 0.68, 0, brewMat)
  } else if (kind === 'desk') {
    const paperMat = new THREE.MeshStandardMaterial({ color: '#f4e9d2', roughness: 0.9 })
    const candleMat = new THREE.MeshStandardMaterial({
      color: '#ffeaad',
      emissive: new THREE.Color('#ffaa38'),
      emissiveIntensity: 1.1,
    })
    materials.push(paperMat, candleMat)
    addBox(1.38, 0.12, 0.78, 0, 0.68, 0, darkWoodMat)
    addBox(0.36, 0.64, 0.7, -0.48, 0.32, 0, woodMat)
    addBox(0.36, 0.64, 0.7, 0.48, 0.32, 0, woodMat)
    addBox(0.46, 0.04, 0.34, -0.1, 0.76, 0.06, paperMat)
    addBox(0.1, 0.22, 0.1, 0.42, 0.84, -0.18, candleMat)
  } else if (kind === 'weapon_rack') {
    const steelMat = new THREE.MeshStandardMaterial({ color: '#b4bec9', roughness: 0.35, metalness: 0.75 })
    materials.push(steelMat)
    addBox(1.18, 0.12, 0.34, 0, 0.06, 0, darkWoodMat)
    addBox(0.12, 1.24, 0.18, -0.52, 0.62, 0, darkWoodMat)
    addBox(0.12, 1.24, 0.18, 0.52, 0.62, 0, darkWoodMat)
    addBox(1.14, 0.1, 0.12, 0, 0.92, 0, woodMat)
    for (const sx of [-0.28, 0, 0.28]) {
      addBox(0.08, 1.06, 0.06, sx, 0.62, 0.06, steelMat)
    }
  } else if (kind === 'barrel_stack') {
    const hoopMat = new THREE.MeshStandardMaterial({ color: '#3b3f47', roughness: 0.6, metalness: 0.4 })
    materials.push(hoopMat)
    addBox(0.52, 0.64, 0.52, -0.26, 0.32, 0, woodMat)
    addBox(0.54, 0.08, 0.54, -0.26, 0.46, 0, hoopMat)
    addBox(0.52, 0.64, 0.52, 0.3, 0.32, 0.08, darkWoodMat)
    addBox(0.54, 0.08, 0.54, 0.3, 0.46, 0.08, hoopMat)
  }

  return g
}

export function buildHd2dBuildings(
  layout: Hd2dTownLayout,
  skin: ThemeSkinDef,
  texSet: ThemeTextureSet,
): BuildingsBuildResult {
  const root = new THREE.Group()
  const buildings: BuiltHd2dBuilding[] = []
  const geometries: THREE.BufferGeometry[] = []
  const materials: THREE.Material[] = []
  const textures: THREE.Texture[] = []

  const timberMat = new THREE.MeshStandardMaterial({ color: skin.palette.timberDark, roughness: 0.86 })
  const plinthMat = new THREE.MeshStandardMaterial({ color: skin.palette.stoneWallB, roughness: 0.92 })
  const doorMat = new THREE.MeshStandardMaterial({ map: texSet.doorTex, roughness: 0.85 })
  materials.push(timberMat, plinthMat, doorMat)

  for (const placed of layout.buildings) {
    const bp = placed.blueprint
    const w = bp.widthTiles
    const d = bp.depthTiles
    const h = bp.wallHeight

    const bGroup = new THREE.Group()
    bGroup.position.set(placed.cx, 0, placed.cz)
    if (placed.rotY) {
      bGroup.rotation.y = (placed.rotY * Math.PI) / 180
    }
    bGroup.userData.buildingId = placed.id

    // 1. Stone foundation plinth + Interior floor
    const plinthGeo = new THREE.BoxGeometry(w + 0.34, 0.22, d + 0.34)
    geometries.push(plinthGeo)
    const plinth = new THREE.Mesh(plinthGeo, plinthMat)
    plinth.position.y = 0.11
    plinth.receiveShadow = true
    plinth.castShadow = true
    bGroup.add(plinth)

    const floorTex = cloneRepeatTex(texSet.textures[bp.floorMaterial], w / 2, d / 2, textures)
    const floorMat = new THREE.MeshStandardMaterial({ map: floorTex, roughness: 0.9 })
    const floorGeo = new THREE.PlaneGeometry(w - 0.18, d - 0.18)
    geometries.push(floorGeo)
    materials.push(floorMat)
    const floor = new THREE.Mesh(floorGeo, floorMat)
    floor.rotation.x = -Math.PI / 2
    floor.position.y = 0.24
    floor.receiveShadow = true
    bGroup.add(floor)

    // 2. Interior 3D Pixel Furniture (revealed smoothly when roof peels!)
    for (const f of bp.furniture) {
      const fGroup = buildInteriorFurniture(f.kind, geometries, materials)
      fGroup.position.set(f.nx * (w - 0.6), 0.24, f.nz * (d - 0.6))
      if (f.rotY) fGroup.rotation.y = f.rotY
      bGroup.add(fGroup)
    }

    // 3. Four crisp exterior walls (leaving interior hollow so roof peel reveals the room!)
    const wallT = 0.22
    const wallFrontBackTex = cloneRepeatTex(texSet.textures[bp.wallMaterial], Math.max(1, Math.round(w / 2)), 1, textures)
    const wallSideTex = cloneRepeatTex(texSet.textures[bp.wallMaterial], Math.max(1, Math.round(d / 2)), 1, textures)
    const wallFrontMat = new THREE.MeshStandardMaterial({ map: wallFrontBackTex, roughness: 0.88 })
    const wallSideMat = new THREE.MeshStandardMaterial({ map: wallSideTex, roughness: 0.88 })
    materials.push(wallFrontMat, wallSideMat)

    // Back wall (North, -Z)
    const backGeo = new THREE.BoxGeometry(w, h, wallT)
    geometries.push(backGeo)
    const backWall = new THREE.Mesh(backGeo, wallFrontMat)
    backWall.position.set(0, 0.22 + h / 2, -d / 2 + wallT / 2)
    backWall.castShadow = true
    backWall.receiveShadow = true
    bGroup.add(backWall)

    // Front wall (South, +Z) — placed inside frontCutawayGroup so roof-peek cleanly lowers it!
    const frontCutawayGroup = new THREE.Group()
    const doorW = 1.05
    const sideFrontW = Math.max(0.5, (w - doorW) / 2)
    const frontSideGeo = new THREE.BoxGeometry(sideFrontW, h, wallT)
    const frontLintelGeo = new THREE.BoxGeometry(doorW, Math.max(0.35, h - 1.32), wallT)
    geometries.push(frontSideGeo, frontLintelGeo)

    const frontLeft = new THREE.Mesh(frontSideGeo, wallFrontMat)
    frontLeft.position.set(-(doorW / 2 + sideFrontW / 2), 0.22 + h / 2, d / 2 - wallT / 2)
    frontLeft.castShadow = true
    frontLeft.receiveShadow = true
    const frontRight = new THREE.Mesh(frontSideGeo, wallFrontMat)
    frontRight.position.set(doorW / 2 + sideFrontW / 2, 0.22 + h / 2, d / 2 - wallT / 2)
    frontRight.castShadow = true
    frontRight.receiveShadow = true
    const frontLintel = new THREE.Mesh(frontLintelGeo, wallFrontMat)
    frontLintel.position.set(0, 0.22 + 1.32 + Math.max(0.35, h - 1.32) / 2, d / 2 - wallT / 2)
    frontLintel.castShadow = true
    frontCutawayGroup.add(frontLeft, frontRight, frontLintel)
    bGroup.add(frontCutawayGroup)

    // Warm interior ceiling light (activates smoothly when roof peeks open so interior furniture shines!)
    const interiorLight = new THREE.PointLight(0xffd28a, 0, Math.max(w, d) * 1.45, 1.5)
    interiorLight.position.set(0, 0.22 + h * 0.85, 0)
    bGroup.add(interiorLight)

    // Left & Right side walls
    const sideGeo = new THREE.BoxGeometry(wallT, h, d - wallT * 2)
    geometries.push(sideGeo)
    const leftWall = new THREE.Mesh(sideGeo, wallSideMat)
    leftWall.position.set(-w / 2 + wallT / 2, 0.22 + h / 2, 0)
    leftWall.castShadow = true
    leftWall.receiveShadow = true
    const rightWall = new THREE.Mesh(sideGeo, wallSideMat)
    rightWall.position.set(w / 2 - wallT / 2, 0.22 + h / 2, 0)
    rightWall.castShadow = true
    rightWall.receiveShadow = true
    bGroup.add(leftWall, rightWall)

    // Front wooden door panel & timber frame + entrance step
    const doorGeo = new THREE.BoxGeometry(doorW - 0.1, 1.3, 0.1)
    const stepGeo = new THREE.BoxGeometry(doorW + 0.55, 0.16, 0.52)
    geometries.push(doorGeo, stepGeo)
    const doorMesh = new THREE.Mesh(doorGeo, doorMat)
    doorMesh.position.set(0, 0.22 + 0.65, d / 2 - 0.12)
    const stepMesh = new THREE.Mesh(stepGeo, plinthMat)
    stepMesh.position.set(0, 0.08, d / 2 + 0.28)
    stepMesh.receiveShadow = true
    frontCutawayGroup.add(doorMesh)
    bGroup.add(stepMesh)

    // Corner vertical timber posts for strong architectural silhouette
    const postGeo = new THREE.BoxGeometry(0.18, h + 0.06, 0.18)
    geometries.push(postGeo)
    for (const sx of [-1, 1]) {
      for (const sz of [-1, 1]) {
        const p = new THREE.Mesh(postGeo, timberMat)
        p.position.set(sx * (w / 2 - 0.04), 0.22 + h / 2, sz * (d / 2 - 0.04))
        p.castShadow = true
        bGroup.add(p)
      }
    }

    // 4. Glowing Latticed Windows (front & sides)
    const windowMaterials: THREE.MeshStandardMaterial[] = []
    const winMat = new THREE.MeshStandardMaterial({
      map: texSet.windowDayTex,
      emissive: new THREE.Color(skin.palette.windowGlow),
      emissiveMap: texSet.windowNightEmissiveTex,
      emissiveIntensity: 0.08,
      roughness: 0.35,
    })
    materials.push(winMat)
    windowMaterials.push(winMat)

    const winGeo = new THREE.BoxGeometry(0.76, 0.78, 0.08)
    geometries.push(winGeo)
    const frontWinXs =
      bp.windowCols >= 3
        ? [-w * 0.33, w * 0.33]
        : [-w * 0.3, w * 0.3]
    for (const wx of frontWinXs) {
      const wm = new THREE.Mesh(winGeo, winMat)
      wm.position.set(wx, 0.22 + h * 0.52, d / 2 + 0.02)
      frontCutawayGroup.add(wm)
    }
    // Side windows
    const sideWinGeo = new THREE.BoxGeometry(0.08, 0.74, 0.76)
    geometries.push(sideWinGeo)
    for (const sx of [-1, 1]) {
      const sw = new THREE.Mesh(sideWinGeo, winMat)
      sw.position.set(sx * (w / 2 + 0.02), 0.22 + h * 0.54, 0)
      bGroup.add(sw)
    }

    // Optional porch warm hanging lanterns
    const porchLanternMats: THREE.MeshStandardMaterial[] = []
    if (bp.hasPorchLanterns) {
      const lGeo = new THREE.BoxGeometry(0.24, 0.34, 0.24)
      geometries.push(lGeo)
      const lMat = new THREE.MeshStandardMaterial({
        color: '#ffdf94',
        emissive: new THREE.Color(skin.palette.lanternGlow),
        emissiveIntensity: 0.25,
        roughness: 0.4,
      })
      materials.push(lMat)
      porchLanternMats.push(lMat)
      for (const lx of [-doorW / 2 - 0.32, doorW / 2 + 0.32]) {
        const lm = new THREE.Mesh(lGeo, lMat)
        lm.position.set(lx, 0.22 + 1.48, d / 2 + 0.24)
        bGroup.add(lm)
      }
    }

    // Optional striped shop awning
    if (bp.hasAwning) {
      const awnGeo = new THREE.BoxGeometry(w * 0.76, 0.1, 0.95)
      geometries.push(awnGeo)
      const awnMat = new THREE.MeshStandardMaterial({
        color: bp.awningColors?.[0] || '#b94a3b',
        roughness: 0.9,
      })
      materials.push(awnMat)
      const awn = new THREE.Mesh(awnGeo, awnMat)
      awn.position.set(0, 0.22 + 1.56, d / 2 + 0.45)
      awn.rotation.x = 0.28
      awn.castShadow = true
      bGroup.add(awn)
    }

    // 5. Peelable 3D Roof Group (Song Curved Eaves / Timber Gable / Hipped)
    const roofGroup = new THREE.Group()
    const baseRoofY = 0.22 + h
    roofGroup.position.y = baseRoofY
    roofGroup.userData.buildingId = placed.id
    const roofMaterials: THREE.MeshStandardMaterial[] = []

    const roofTex = cloneRepeatTex(
      texSet.textures[bp.roofMaterial],
      Math.max(1.5, w / 2.2),
      Math.max(1, d / 2.4),
      textures,
    )
    const roofMat = new THREE.MeshStandardMaterial({
      map: roofTex,
      roughness: 0.84,
      transparent: true,
      opacity: 1,
    })
    const ridgeMat = new THREE.MeshStandardMaterial({
      color: skin.id === 'qingyun' ? '#25303d' : skin.palette.timberDark,
      roughness: 0.85,
      transparent: true,
      opacity: 1,
    })
    const gableMat = new THREE.MeshStandardMaterial({
      color: skin.palette.wallPlasterB,
      roughness: 0.9,
      transparent: true,
      opacity: 1,
    })
    materials.push(roofMat, ridgeMat, gableMat)
    roofMaterials.push(roofMat, ridgeMat, gableMat)

    const overhangX =
      bp.roofStyle === 'song_gable'
        ? 0.82
        : bp.roofStyle === 'flat_terrace'
          ? 0.24
          : bp.roofStyle === 'spire'
            ? 0.42
            : 0.58
    const overhangZ =
      bp.roofStyle === 'song_gable'
        ? 0.78
        : bp.roofStyle === 'flat_terrace'
          ? 0.24
          : bp.roofStyle === 'spire'
            ? 0.42
            : 0.56
    const roofW = w + overhangX * 2
    const roofD = d + overhangZ * 2
    const roofRise =
      bp.roofStyle === 'spire'
        ? 2.85
        : bp.roofStyle === 'song_gable'
          ? 1.55
          : bp.roofStyle === 'hipped'
            ? 1.45
            : bp.roofStyle === 'thatch_gable'
              ? 1.82
              : 1.72

    if (bp.roofStyle === 'spire') {
      // Dramatic tall watchtower / belltower pyramid spire with iron finial
      const spireGeo = new THREE.ConeGeometry(Math.max(roofW, roofD) * 0.72, roofRise, 4)
      geometries.push(spireGeo)
      const spire = new THREE.Mesh(spireGeo, roofMat)
      spire.rotation.y = Math.PI / 4
      spire.scale.set(roofW / Math.max(roofW, roofD), 1, roofD / Math.max(roofW, roofD))
      spire.position.y = roofRise / 2
      spire.castShadow = true
      spire.receiveShadow = true
      spire.userData.buildingId = placed.id
      roofGroup.add(spire)

      const collarGeo = new THREE.BoxGeometry(roofW + 0.14, 0.22, roofD + 0.14)
      const finialGeo = new THREE.BoxGeometry(0.14, 0.86, 0.14)
      geometries.push(collarGeo, finialGeo)
      const collar = new THREE.Mesh(collarGeo, ridgeMat)
      collar.position.y = 0.08
      const finial = new THREE.Mesh(finialGeo, ridgeMat)
      finial.position.y = roofRise + 0.36
      roofGroup.add(collar, finial)
    } else if (bp.roofStyle === 'flat_terrace') {
      // Fortified stone gatehouse terrace with crenellated battlements & corner torches
      const deckGeo = new THREE.BoxGeometry(roofW, 0.28, roofD)
      geometries.push(deckGeo)
      const deck = new THREE.Mesh(deckGeo, roofMat)
      deck.position.y = 0.14
      deck.castShadow = true
      deck.receiveShadow = true
      deck.userData.buildingId = placed.id
      roofGroup.add(deck)

      const merlonGeo = new THREE.BoxGeometry(0.56, 0.56, 0.28)
      geometries.push(merlonGeo)
      const colsX = Math.max(3, Math.round(roofW / 1.15))
      for (let i = 0; i < colsX; i++) {
        const mx = -roofW / 2 + 0.38 + (i / Math.max(1, colsX - 1)) * (roofW - 0.76)
        for (const mz of [-roofD / 2 + 0.14, roofD / 2 - 0.14]) {
          const merlon = new THREE.Mesh(merlonGeo, plinthMat)
          merlon.position.set(mx, 0.5, mz)
          merlon.castShadow = true
          roofGroup.add(merlon)
        }
      }
    } else if (bp.roofStyle === 'hipped') {
      // Classic 4-sided pyramid/hipped roof
      const hipGeo = new THREE.ConeGeometry(Math.max(roofW, roofD) * 0.72, roofRise, 4)
      geometries.push(hipGeo)
      const hip = new THREE.Mesh(hipGeo, roofMat)
      hip.rotation.y = Math.PI / 4
      hip.scale.set(roofW / Math.max(roofW, roofD), 1, roofD / Math.max(roofW, roofD))
      hip.position.y = roofRise / 2
      hip.castShadow = true
      hip.receiveShadow = true
      hip.userData.buildingId = placed.id
      roofGroup.add(hip)
    } else {
      // Two pitched slopes meeting cleanly at a central horizontal ridge beam (song_gable, timber_gable, thatch_gable)
      const halfSpan = roofD / 2
      const slopeLen = Math.hypot(halfSpan, roofRise)
      const slopeAngle = Math.atan2(roofRise, halfSpan)
      const slopeThick = bp.roofStyle === 'thatch_gable' ? 0.34 : 0.16
      const slopeGeo = new THREE.BoxGeometry(roofW, slopeThick, slopeLen + 0.16)
      geometries.push(slopeGeo)

      const frontSlope = new THREE.Mesh(slopeGeo, roofMat)
      frontSlope.position.set(0, roofRise / 2, halfSpan / 2)
      frontSlope.rotation.x = slopeAngle
      frontSlope.castShadow = true
      frontSlope.receiveShadow = true
      frontSlope.userData.buildingId = placed.id

      const backSlope = new THREE.Mesh(slopeGeo, roofMat)
      backSlope.position.set(0, roofRise / 2, -halfSpan / 2)
      backSlope.rotation.x = -slopeAngle
      backSlope.castShadow = true
      backSlope.receiveShadow = true
      backSlope.userData.buildingId = placed.id
      roofGroup.add(frontSlope, backSlope)

      // Triangular gable infill panels on left & right ends
      const gableShape = new THREE.Shape()
      gableShape.moveTo(-d / 2, 0)
      gableShape.lineTo(d / 2, 0)
      gableShape.lineTo(0, roofRise - 0.12)
      gableShape.closePath()
      const gableGeo = new THREE.ShapeGeometry(gableShape)
      geometries.push(gableGeo)

      const leftGable = new THREE.Mesh(gableGeo, gableMat)
      leftGable.rotation.y = -Math.PI / 2
      leftGable.position.set(-w / 2 + 0.05, 0, 0)
      const rightGable = new THREE.Mesh(gableGeo, gableMat)
      rightGable.rotation.y = Math.PI / 2
      rightGable.position.set(w / 2 - 0.05, 0, 0)
      roofGroup.add(leftGable, rightGable)

      // Raised ornamental ridge beam + Song upturned corner eaves or Thatch cross-poles!
      const ridgeGeo = new THREE.BoxGeometry(roofW + 0.24, 0.22, 0.24)
      geometries.push(ridgeGeo)
      const ridge = new THREE.Mesh(ridgeGeo, ridgeMat)
      ridge.position.set(0, roofRise + 0.04, 0)
      ridge.castShadow = true
      roofGroup.add(ridge)

      if (bp.roofStyle === 'thatch_gable') {
        const poleGeo = new THREE.BoxGeometry(0.14, 0.65, 0.14)
        geometries.push(poleGeo)
        for (const sx of [-roofW * 0.36, 0, roofW * 0.36]) {
          const p1 = new THREE.Mesh(poleGeo, ridgeMat)
          p1.position.set(sx, roofRise + 0.14, 0)
          p1.rotation.x = 0.45
          const p2 = new THREE.Mesh(poleGeo, ridgeMat)
          p2.position.set(sx, roofRise + 0.14, 0)
          p2.rotation.x = -0.45
          roofGroup.add(p1, p2)
        }
      } else if (bp.roofStyle === 'song_gable') {
        // Subtle Song-dynasty upturned eave finials at the 4 corners & ridge ends
        const finialGeo = new THREE.BoxGeometry(0.28, 0.26, 0.24)
        geometries.push(finialGeo)
        for (const sx of [-1, 1]) {
          const rf = new THREE.Mesh(finialGeo, ridgeMat)
          rf.position.set(sx * (roofW / 2 + 0.06), roofRise + 0.16, 0)
          roofGroup.add(rf)
          for (const sz of [-1, 1]) {
            const cf = new THREE.Mesh(finialGeo, ridgeMat)
            cf.position.set(sx * (roofW / 2 - 0.06), 0.16, sz * (roofD / 2 - 0.06))
            cf.rotation.z = sx * -0.25
            roofGroup.add(cf)
          }
        }
      }
    }

    // Optional brick chimney
    if (bp.hasChimney) {
      const chimGeo = new THREE.BoxGeometry(0.56, 1.4, 0.56)
      const chimMat = new THREE.MeshStandardMaterial({
        color: '#8f4c3a',
        roughness: 0.92,
        transparent: true,
        opacity: 1,
      })
      geometries.push(chimGeo)
      materials.push(chimMat)
      roofMaterials.push(chimMat)
      const chim = new THREE.Mesh(chimGeo, chimMat)
      chim.position.set(w * 0.26, roofRise * 0.8, -d * 0.18)
      chim.castShadow = true
      roofGroup.add(chim)
    }

    bGroup.add(roofGroup)
    root.add(bGroup)

    buildings.push({
      id: placed.id,
      locationId: placed.locationId,
      name: placed.name,
      placed,
      group: bGroup,
      roofGroup,
      frontCutawayGroup,
      interiorLight,
      roofMaterials,
      windowMaterials,
      porchLanternMats,
      peelTarget: 0,
      peelCurrent: 0,
      baseRoofY,
    })
  }

  return {
    group: root,
    buildings,
    dispose: () => {
      for (const g of geometries) g.dispose()
      for (const m of materials) m.dispose()
      for (const t of textures) t.dispose()
    },
  }
}
