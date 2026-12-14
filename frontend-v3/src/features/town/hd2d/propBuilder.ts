/**
 * HD-2D Interactive 3D World Props Builder (20 Rich Pixel-Matched 3D Props!).
 *
 * Renders all 20 built-in world props as cohesive 3D HD-2D assemblies with real shadows,
 * theme-adaptive materials, rotation support, and dynamic PointLights on fire/lantern props.
 */

import * as THREE from 'three'
import type { TownDecorProp } from '../types'
import type { ThemeSkinDef } from './registry'

export interface BuiltHd2dProp {
  id: string
  kind: string
  group: THREE.Group
  pointLight?: THREE.PointLight
  flameMesh?: THREE.Mesh
  dispose: () => void
}

export function buildHd2dProp(
  prop: TownDecorProp,
  wx: number,
  wz: number,
  skin: ThemeSkinDef,
): BuiltHd2dProp {
  const group = new THREE.Group()
  group.position.set(wx, 0, wz)
  if (prop.rotY) {
    group.rotation.y = (prop.rotY * Math.PI) / 180
  }
  const sc = Math.max(0.5, Math.min(2.2, Number(prop.scale) || 1.0))
  if (Math.abs(sc - 1.0) > 0.02) {
    group.scale.setScalar(sc)
  }
  group.userData.propId = prop.id

  const geometries: THREE.BufferGeometry[] = []
  const materials: THREE.Material[] = []
  let pointLight: THREE.PointLight | undefined
  let flameMesh: THREE.Mesh | undefined

  const woodMat = new THREE.MeshStandardMaterial({ color: skin.palette.timberMid, roughness: 0.88 })
  const darkWoodMat = new THREE.MeshStandardMaterial({ color: skin.palette.timberDark, roughness: 0.88 })
  const stoneMat = new THREE.MeshStandardMaterial({ color: skin.palette.stoneWallB, roughness: 0.92 })
  const lightStoneMat = new THREE.MeshStandardMaterial({ color: skin.palette.stoneWallA, roughness: 0.9 })
  const ironMat = new THREE.MeshStandardMaterial({ color: '#2b2f38', roughness: 0.65, metalness: 0.45 })
  materials.push(woodMat, darkWoodMat, stoneMat, lightStoneMat, ironMat)

  const addBox = (
    w: number,
    h: number,
    d: number,
    x: number,
    y: number,
    z: number,
    mat: THREE.Material,
  ) => {
    const g = new THREE.BoxGeometry(w, h, d)
    geometries.push(g)
    const m = new THREE.Mesh(g, mat)
    m.position.set(x, y, z)
    m.castShadow = true
    m.receiveShadow = true
    m.userData.propId = prop.id
    group.add(m)
    return m
  }

  const kind = prop.kind || 'bench'

  if (kind === 'campfire') {
    for (let i = 0; i < 6; i++) {
      const ang = (i / 6) * Math.PI * 2
      addBox(0.24, 0.18, 0.24, Math.cos(ang) * 0.44, 0.09, Math.sin(ang) * 0.44, stoneMat)
    }
    const l1 = addBox(0.72, 0.14, 0.16, 0, 0.12, 0, darkWoodMat)
    l1.rotation.y = 0.55
    const l2 = addBox(0.72, 0.14, 0.16, 0, 0.16, 0, woodMat)
    l2.rotation.y = -0.65
    const flameMat = new THREE.MeshStandardMaterial({
      color: '#ffae38',
      emissive: new THREE.Color('#ff7b1c'),
      emissiveIntensity: 2.2,
      roughness: 0.3,
    })
    materials.push(flameMat)
    flameMesh = addBox(0.32, 0.48, 0.32, 0, 0.36, 0, flameMat)
    flameMesh.castShadow = false
    pointLight = new THREE.PointLight(0xff9238, 6.5, 9.5, 1.6)
    pointLight.position.set(0, 0.9, 0)
    group.add(pointLight)
  } else if (kind === 'lantern_post') {
    const bulbMat = new THREE.MeshStandardMaterial({
      color: '#ffe8a8',
      emissive: new THREE.Color(skin.palette.lanternGlow),
      emissiveIntensity: 1.8,
    })
    materials.push(bulbMat)
    addBox(0.14, 1.85, 0.14, 0, 0.92, 0, ironMat)
    addBox(0.45, 0.1, 0.12, 0.18, 1.78, 0, ironMat)
    addBox(0.26, 0.34, 0.26, 0.34, 1.56, 0, bulbMat)
    pointLight = new THREE.PointLight(0xffc466, 5.5, 8.8, 1.6)
    pointLight.position.set(0.34, 1.55, 0)
    group.add(pointLight)
  } else if (kind === 'wind_lantern') {
    // Tall ornamental festival/palace lantern pillar with red-gold silk glow
    const redMat = new THREE.MeshStandardMaterial({ color: '#a82d28', roughness: 0.85 })
    const lanternMat = new THREE.MeshStandardMaterial({
      color: '#ffdf9e',
      emissive: new THREE.Color('#ff9d3b'),
      emissiveIntensity: 1.9,
      roughness: 0.35,
    })
    materials.push(redMat, lanternMat)
    addBox(0.56, 0.24, 0.56, 0, 0.12, 0, stoneMat)
    addBox(0.16, 2.2, 0.16, 0, 1.24, 0, redMat)
    addBox(0.68, 0.1, 0.14, 0.26, 2.24, 0, darkWoodMat)
    addBox(0.38, 0.46, 0.38, 0.48, 1.88, 0, lanternMat)
    addBox(0.44, 0.1, 0.44, 0.48, 2.14, 0, darkWoodMat)
    addBox(0.1, 0.24, 0.1, 0.48, 1.54, 0, redMat)
    pointLight = new THREE.PointLight(0xffb357, 6.2, 10.5, 1.55)
    pointLight.position.set(0.48, 1.86, 0)
    group.add(pointLight)
  } else if (kind === 'brazier') {
    // Iron tripod fire bowl with flickering flame
    const flameMat = new THREE.MeshStandardMaterial({
      color: '#ffb742',
      emissive: new THREE.Color('#ff6e14'),
      emissiveIntensity: 2.3,
      roughness: 0.3,
    })
    materials.push(flameMat)
    addBox(0.7, 0.18, 0.7, 0, 0.09, 0, stoneMat)
    addBox(0.32, 0.56, 0.32, 0, 0.46, 0, ironMat)
    addBox(0.74, 0.28, 0.74, 0, 0.86, 0, ironMat)
    flameMesh = addBox(0.36, 0.42, 0.36, 0, 1.14, 0, flameMat)
    flameMesh.castShadow = false
    pointLight = new THREE.PointLight(0xff8b2e, 6.4, 9.4, 1.6)
    pointLight.position.set(0, 1.35, 0)
    group.add(pointLight)
  } else if (kind === 'stall') {
    const canopyMat = new THREE.MeshStandardMaterial({ color: '#bd4537', roughness: 0.9 })
    const trimMat = new THREE.MeshStandardMaterial({ color: '#f5ead6', roughness: 0.9 })
    const greenMat = new THREE.MeshStandardMaterial({ color: '#61964d', roughness: 0.9 })
    const goldMat = new THREE.MeshStandardMaterial({ color: '#e0a943', roughness: 0.9 })
    materials.push(canopyMat, trimMat, greenMat, goldMat)
    addBox(1.9, 0.68, 0.92, 0, 0.34, 0, woodMat)
    for (const sx of [-0.88, 0.88]) {
      for (const sz of [-0.42, 0.42]) {
        addBox(0.12, 1.72, 0.12, sx, 0.86, sz, darkWoodMat)
      }
    }
    const roof = addBox(2.15, 0.12, 1.28, 0, 1.78, 0, canopyMat)
    roof.rotation.x = 0.16
    addBox(2.16, 0.16, 0.08, 0, 1.68, 0.62, trimMat)
    addBox(0.38, 0.22, 0.38, -0.46, 0.78, 0, greenMat)
    addBox(0.38, 0.22, 0.38, 0.42, 0.78, 0, goldMat)
  } else if (kind === 'noticeboard') {
    const paperMat = new THREE.MeshStandardMaterial({ color: '#f5ebd6', roughness: 0.95 })
    materials.push(paperMat)
    addBox(0.12, 1.55, 0.12, -0.58, 0.77, 0, darkWoodMat)
    addBox(0.12, 1.55, 0.12, 0.58, 0.77, 0, darkWoodMat)
    addBox(1.18, 0.82, 0.1, 0, 1.08, 0, woodMat)
    addBox(1.38, 0.14, 0.42, 0, 1.56, 0, darkWoodMat)
    addBox(0.32, 0.38, 0.03, -0.26, 1.12, 0.07, paperMat)
    addBox(0.32, 0.34, 0.03, 0.22, 1.04, 0.07, paperMat)
  } else if (kind === 'stone_well') {
    // Classic stone village well with pitched wooden canopy & hanging bucket
    const waterMat = new THREE.MeshStandardMaterial({ color: skin.palette.waterMid, roughness: 0.25, metalness: 0.15 })
    const roofMat = new THREE.MeshStandardMaterial({ color: skin.palette.roofPrimaryA, roughness: 0.88 })
    materials.push(waterMat, roofMat)
    addBox(1.36, 0.68, 1.36, 0, 0.34, 0, stoneMat)
    addBox(0.96, 0.14, 0.96, 0, 0.64, 0, waterMat)
    addBox(0.12, 1.48, 0.12, -0.58, 1.1, 0, darkWoodMat)
    addBox(0.12, 1.48, 0.12, 0.58, 1.1, 0, darkWoodMat)
    addBox(1.24, 0.1, 0.1, 0, 1.24, 0, woodMat)
    const s1 = addBox(1.56, 0.14, 0.9, 0, 1.86, 0.36, roofMat)
    s1.rotation.x = 0.45
    const s2 = addBox(1.56, 0.14, 0.9, 0, 1.86, -0.36, roofMat)
    s2.rotation.x = -0.45
    addBox(0.28, 0.28, 0.28, 0, 0.92, 0, woodMat)
  } else if (kind === 'statue') {
    // Carved stone hero/guardian monument on stepped pedestal
    addBox(1.28, 0.22, 1.28, 0, 0.11, 0, stoneMat)
    addBox(0.92, 0.72, 0.92, 0, 0.58, 0, lightStoneMat)
    addBox(0.56, 0.96, 0.44, 0, 1.42, 0, lightStoneMat)
    addBox(0.38, 0.38, 0.38, 0, 2.08, 0, lightStoneMat)
    addBox(0.74, 0.22, 0.28, 0, 1.62, 0.04, stoneMat)
  } else if (kind === 'supply_crate') {
    // Stacked banded expedition supply crates
    addBox(0.68, 0.64, 0.68, -0.26, 0.32, 0.06, woodMat)
    addBox(0.7, 0.08, 0.7, -0.26, 0.56, 0.06, ironMat)
    addBox(0.56, 0.52, 0.56, 0.34, 0.26, -0.1, darkWoodMat)
    addBox(0.46, 0.42, 0.46, -0.12, 0.85, 0.04, woodMat)
  } else if (kind === 'barrel_stack') {
    // Oak barrels with iron hoops
    addBox(0.52, 0.68, 0.52, -0.3, 0.34, 0.08, woodMat)
    addBox(0.54, 0.07, 0.54, -0.3, 0.52, 0.08, ironMat)
    addBox(0.54, 0.07, 0.54, -0.3, 0.18, 0.08, ironMat)
    addBox(0.52, 0.68, 0.52, 0.28, 0.34, -0.06, darkWoodMat)
    addBox(0.54, 0.07, 0.54, 0.28, 0.52, -0.06, ironMat)
    const topBarrel = addBox(0.48, 0.62, 0.48, 0, 0.92, 0, woodMat)
    topBarrel.rotation.z = Math.PI / 2
  } else if (kind === 'camp_tent') {
    // Canvas A-frame adventurer tent with ridge pole & lantern flap
    const canvasMat = new THREE.MeshStandardMaterial({ color: '#dfd2b5', roughness: 0.92 })
    const accentMat = new THREE.MeshStandardMaterial({ color: '#8f3f33', roughness: 0.9 })
    materials.push(canvasMat, accentMat)
    const leftWall = addBox(1.58, 0.12, 1.95, -0.52, 0.72, 0, canvasMat)
    leftWall.rotation.z = 0.86
    const rightWall = addBox(1.58, 0.12, 1.95, 0.52, 0.72, 0, canvasMat)
    rightWall.rotation.z = -0.86
    addBox(0.14, 0.14, 2.12, 0, 1.38, 0, darkWoodMat)
    addBox(1.24, 0.14, 1.82, 0, 0.07, 0, accentMat)
  } else if (kind === 'signpost') {
    // Crossroad wooden signpost with twin directional arrows
    addBox(0.16, 1.72, 0.16, 0, 0.86, 0, darkWoodMat)
    const s1 = addBox(0.92, 0.22, 0.08, 0.26, 1.48, 0.04, woodMat)
    s1.rotation.y = 0.18
    const s2 = addBox(0.86, 0.22, 0.08, -0.24, 1.18, -0.04, woodMat)
    s2.rotation.y = -0.26
  } else if (kind === 'flower_bed') {
    // Timber/stone raised planter filled with themed blossoms & herbs
    const soilMat = new THREE.MeshStandardMaterial({ color: '#5b3f28', roughness: 0.95 })
    const leafMat = new THREE.MeshStandardMaterial({ color: skin.palette.foliageA, roughness: 0.9 })
    const flA = new THREE.MeshStandardMaterial({ color: skin.palette.flowerA, roughness: 0.85 })
    const flB = new THREE.MeshStandardMaterial({ color: skin.palette.flowerB, roughness: 0.85 })
    materials.push(soilMat, leafMat, flA, flB)
    addBox(1.68, 0.28, 0.96, 0, 0.14, 0, stoneMat)
    addBox(1.48, 0.16, 0.76, 0, 0.24, 0, soilMat)
    for (const sx of [-0.48, 0, 0.48]) {
      addBox(0.36, 0.22, 0.36, sx, 0.38, 0, leafMat)
      addBox(0.16, 0.16, 0.16, sx - 0.08, 0.52, 0.06, flA)
      addBox(0.14, 0.14, 0.14, sx + 0.1, 0.5, -0.08, flB)
    }
  } else if (kind === 'altar') {
    // Outdoor stone shrine altar with glowing offering candles
    const clothMat = new THREE.MeshStandardMaterial({ color: '#a83434', roughness: 0.9 })
    const glowMat = new THREE.MeshStandardMaterial({
      color: '#fff0be',
      emissive: new THREE.Color('#ffbe55'),
      emissiveIntensity: 1.7,
    })
    materials.push(clothMat, glowMat)
    addBox(1.56, 0.22, 1.16, 0, 0.11, 0, stoneMat)
    addBox(1.22, 0.72, 0.82, 0, 0.58, 0, lightStoneMat)
    addBox(0.92, 0.1, 0.86, 0, 0.92, 0.04, clothMat)
    addBox(0.14, 0.34, 0.14, -0.36, 1.12, 0, glowMat)
    addBox(0.14, 0.34, 0.14, 0.36, 1.12, 0, glowMat)
    addBox(0.28, 0.42, 0.18, 0, 1.16, -0.1, stoneMat)
    pointLight = new THREE.PointLight(0xffe09a, 4.4, 7.6, 1.7)
    pointLight.position.set(0, 1.45, 0)
    group.add(pointLight)
  } else if (kind === 'drying_rack') {
    // Wooden coastal/village drying rack with hanging cloth & dried goods
    const clothA = new THREE.MeshStandardMaterial({ color: '#d8ccb2', roughness: 0.92 })
    const clothB = new THREE.MeshStandardMaterial({ color: '#5b849c', roughness: 0.92 })
    materials.push(clothA, clothB)
    addBox(0.12, 1.48, 0.12, -0.76, 0.74, 0, darkWoodMat)
    addBox(0.12, 1.48, 0.12, 0.76, 0.74, 0, darkWoodMat)
    addBox(1.74, 0.1, 0.1, 0, 1.42, 0, woodMat)
    addBox(0.54, 0.78, 0.06, -0.34, 1.0, 0, clothA)
    addBox(0.54, 0.72, 0.06, 0.34, 1.02, 0, clothB)
  } else if (kind === 'wooden_boat') {
    // Beached wooden rowboat / skiff with oars
    addBox(2.2, 0.24, 0.92, 0, 0.12, 0, darkWoodMat)
    addBox(2.0, 0.32, 0.12, 0, 0.36, 0.42, woodMat)
    addBox(2.0, 0.32, 0.12, 0, 0.36, -0.42, woodMat)
    addBox(0.18, 0.34, 0.88, -0.96, 0.36, 0, woodMat)
    addBox(0.18, 0.34, 0.88, 0.96, 0.36, 0, woodMat)
    addBox(0.28, 0.08, 0.8, 0, 0.38, 0, darkWoodMat)
    const oar = addBox(1.65, 0.06, 0.1, 0.1, 0.46, 0.14, lightStoneMat)
    oar.rotation.y = 0.22
  } else if (kind === 'haystack') {
    // Golden farm hay mound with rope bands
    const hayMat = new THREE.MeshStandardMaterial({ color: '#d4a94e', roughness: 0.95 })
    const hayDarkMat = new THREE.MeshStandardMaterial({ color: '#b48834', roughness: 0.95 })
    materials.push(hayMat, hayDarkMat)
    addBox(1.24, 0.56, 1.12, 0, 0.28, 0, hayDarkMat)
    addBox(0.98, 0.46, 0.92, 0, 0.72, 0, hayMat)
    addBox(0.62, 0.3, 0.58, 0, 1.06, 0, hayMat)
  } else if (kind === 'wood_fence') {
    // Modular 2-tile wooden fence section
    addBox(0.16, 0.96, 0.16, -0.92, 0.48, 0, darkWoodMat)
    addBox(0.16, 0.96, 0.16, 0, 0.48, 0, darkWoodMat)
    addBox(0.16, 0.96, 0.16, 0.92, 0.48, 0, darkWoodMat)
    addBox(2.06, 0.12, 0.1, 0, 0.74, 0, woodMat)
    addBox(2.06, 0.12, 0.1, 0, 0.36, 0, woodMat)
  } else if (kind === 'stone_table') {
    // Courtyard round-feel stone tea table & 4 stone stools
    const potMat = new THREE.MeshStandardMaterial({ color: '#d9d3c3', roughness: 0.45 })
    materials.push(potMat)
    addBox(0.42, 0.56, 0.42, 0, 0.28, 0, stoneMat)
    addBox(1.12, 0.14, 1.12, 0, 0.62, 0, lightStoneMat)
    addBox(0.2, 0.18, 0.2, 0.06, 0.76, 0, potMat)
    for (const [sx, sz] of [[-0.82, 0], [0.82, 0], [0, -0.82], [0, 0.82]]) {
      addBox(0.34, 0.38, 0.34, sx, 0.19, sz, stoneMat)
    }
  } else {
    // Default wooden park bench
    addBox(1.36, 0.12, 0.44, 0, 0.42, 0, woodMat)
    addBox(1.36, 0.34, 0.08, 0, 0.68, -0.18, woodMat)
    addBox(0.12, 0.42, 0.4, -0.54, 0.21, 0, darkWoodMat)
    addBox(0.12, 0.42, 0.4, 0.54, 0.21, 0, darkWoodMat)
  }

  return {
    id: prop.id,
    kind,
    group,
    pointLight,
    flameMesh,
    dispose: () => {
      for (const g of geometries) g.dispose()
      for (const m of materials) m.dispose()
    },
  }
}
