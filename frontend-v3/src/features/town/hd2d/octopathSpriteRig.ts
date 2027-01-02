/**
 * HD-2D 3D Character Billboard Rig (Real Artwork Spritesheets & Portraits — Zero Code Stick Figures!).
 *
 * Loads real drawn 21-frame RPG character spritesheets (1024x1024, 6x5 grid @ 170x204 frames)
 * OR single custom portraits directly onto lit, shadow-casting 3D HD-2D upright billboard planes!
 *
 * Frame layout (standard DiceFrame Worlds 21-frame sheet):
 * - Row 0 (cols 0..5): walk-left (flip X for walk-right)
 * - Row 1 (cols 0..5): walk-down
 * - Row 2 (cols 0..5): walk-up
 * - Row 3: col 0 = idle-down | col 1 = idle-up | col 2 = idle-left (flip X for idle-right)
 *
 * Future Octopath-style pixel spritesheets generated via Seedream/GPT/Gemini API drop right in
 * via `spriteSheetUrl` with zero renderer code changes!
 */

import * as THREE from 'three'
import type { Direction } from '../types'

const SHEET_W = 1024
const SHEET_H = 1024
const CELL_W = 170
const CELL_H = 204
const WALK_FRAMES = 6

const textureLoader = new THREE.TextureLoader()
textureLoader.setCrossOrigin('anonymous')

export interface Hd2dActorSpec {
  id: string
  name: string
  spriteSheetUrl?: string
  avatarUrl?: string
  themeId?: string
}

export interface Hd2dActorInstance {
  id: string
  group: THREE.Group
  mesh: THREE.Mesh
  material: THREE.MeshStandardMaterial
  x: number
  z: number
  facing: Direction
  isMoving: boolean
  walkPhase: number
  path: Array<{ x: number; z: number }>
  setFrame: (dir: Direction, frameIdx: number, moving: boolean) => void
  dispose: () => void
}

function defaultFallbackSheetUrl(id: string, themeId?: string): string {
  const qyPool = [
    '/shared-assets/town-assets/worlds/qingyun/characters/su_mochen/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/shen_shuang/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/hua_niang/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/gu_qing/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/lu_weng/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/a_zhu/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/liu_shan/spritesheet.webp',
  ]
  const mbPool = [
    '/shared-assets/town-assets/worlds/mistbrook/characters/aelin/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/bram/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/clara/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/finn/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/maeve/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/orik/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/raven/spritesheet.webp',
  ]
  const svPool = [
    '/shared-assets/town-assets/worlds/snow_village/characters/sv_aelin/spritesheet.webp',
    '/shared-assets/town-assets/worlds/snow_village/characters/sv_raven/spritesheet.webp',
    '/shared-assets/town-assets/worlds/snow_village/characters/sv_maeve/spritesheet.webp',
    '/shared-assets/town-assets/worlds/snow_village/characters/sv_bram/spritesheet.webp',
    '/shared-assets/town-assets/worlds/snow_village/characters/sv_clara/spritesheet.webp',
    '/shared-assets/town-assets/worlds/snow_village/characters/sv_orik/spritesheet.webp',
    '/shared-assets/town-assets/worlds/snow_village/characters/sv_finn/spritesheet.webp',
  ]
  const tiPool = [
    '/shared-assets/town-assets/worlds/tropical_island/characters/ti_diver/spritesheet.webp',
    '/shared-assets/town-assets/worlds/tropical_island/characters/ti_shen/spritesheet.webp',
    '/shared-assets/town-assets/worlds/tropical_island/characters/ti_su/spritesheet.webp',
    '/shared-assets/town-assets/worlds/tropical_island/characters/ti_hua/spritesheet.webp',
    '/shared-assets/town-assets/worlds/tropical_island/characters/ti_gu/spritesheet.webp',
    '/shared-assets/town-assets/worlds/tropical_island/characters/ti_lu/spritesheet.webp',
    '/shared-assets/town-assets/worlds/tropical_island/characters/ti_liu/spritesheet.webp',
  ]
  const pool =
    themeId === 'qingyun' || themeId === 'bianjing'
      ? qyPool
      : themeId === 'snow_village'
        ? svPool
        : themeId === 'tropical_island'
          ? tiPool
          : mbPool
  let h = 0
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) | 0
  return pool[Math.abs(h) % pool.length]
}

export function createHd2dActor(
  spec: Hd2dActorSpec,
  startX: number,
  startZ: number,
): Hd2dActorInstance {
  const rawSheet = (spec.spriteSheetUrl || '').trim()
  const isTokenPortrait = rawSheet.startsWith('token:')
  const isLegacyRemovedScheme = /^(doll|doll2|doll4):/.test(rawSheet)
  const sheetUrl = isTokenPortrait
    ? rawSheet.slice(6) || spec.avatarUrl || ''
    : (isLegacyRemovedScheme ? '' : rawSheet) || defaultFallbackSheetUrl(spec.id, spec.themeId)

  let loadedTex: THREE.Texture | null = null
  let isSingleImage = isTokenPortrait

  const material = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    emissive: new THREE.Color('#ffffff'),
    emissiveIntensity: 0.24,
    transparent: false,
    alphaTest: 0.42,
    side: THREE.DoubleSide,
    roughness: 0.86,
    metalness: 0.0,
  })

  // Tall graceful RPG hero billboard (1.55 wide x 1.86 tall, anchored cleanly at feet!)
  const geo = new THREE.PlaneGeometry(1.55, 1.86)
  const mesh = new THREE.Mesh(geo, material)
  mesh.position.y = 0.88
  mesh.castShadow = true
  mesh.receiveShadow = true
  mesh.userData.actorId = spec.id

  // Soft grounded foot contact shadow
  const shadowGeo = new THREE.CircleGeometry(0.42, 14)
  const shadowMat = new THREE.MeshBasicMaterial({
    color: 0x120d08,
    transparent: true,
    opacity: 0.36,
    depthWrite: false,
  })
  const shadowMesh = new THREE.Mesh(shadowGeo, shadowMat)
  shadowMesh.rotation.x = -Math.PI / 2
  shadowMesh.position.y = 0.03

  const group = new THREE.Group()
  group.add(shadowMesh, mesh)
  group.position.set(startX, 0, startZ)
  group.userData.actorId = spec.id

  const applyUv = (dir: Direction, frameIdx: number, moving: boolean) => {
    if (!loadedTex) return
    if (isSingleImage) {
      loadedTex.repeat.set(dir === 'right' ? -1 : 1, 1)
      loadedTex.offset.set(dir === 'right' ? 1 : 0, 0)
      return
    }
    const uW = CELL_W / SHEET_W
    const vH = CELL_H / SHEET_H
    let row = 1
    let col = 0
    let flipX = false

    if (moving) {
      col = ((Math.floor(frameIdx) % WALK_FRAMES) + WALK_FRAMES) % WALK_FRAMES
      if (dir === 'left') {
        row = 0
      } else if (dir === 'right') {
        row = 0
        flipX = true
      } else if (dir === 'up') {
        row = 2
      } else {
        row = 1
      }
    } else {
      row = 3
      if (dir === 'down') {
        col = 0
      } else if (dir === 'up') {
        col = 1
      } else if (dir === 'left') {
        col = 2
      } else {
        col = 2
        flipX = true
      }
    }

    const u0 = (col * CELL_W) / SHEET_W
    // Three.js UV V=0 is bottom of image, so invert row from top
    const vBottom = 1 - ((row + 1) * CELL_H) / SHEET_H

    if (flipX) {
      loadedTex.repeat.set(-uW, vH)
      loadedTex.offset.set(u0 + uW, vBottom)
    } else {
      loadedTex.repeat.set(uW, vH)
      loadedTex.offset.set(u0, vBottom)
    }
  }

  let curDir: Direction = 'down'
  let curFrame = 0
  let curMoving = false
  let disposed = false

  const mountTexture = (tex: THREE.Texture, singleImg = false) => {
    if (disposed) {
      tex.dispose()
      return
    }
    tex.colorSpace = THREE.SRGBColorSpace
    tex.magFilter = THREE.NearestFilter
    tex.minFilter = THREE.NearestFilter
    tex.generateMipmaps = false
    tex.wrapS = THREE.ClampToEdgeWrapping
    tex.wrapT = THREE.ClampToEdgeWrapping
    tex.needsUpdate = true
    if (singleImg) isSingleImage = true
    loadedTex = tex
    material.map = tex
    material.emissiveMap = tex
    material.needsUpdate = true
    applyUv(curDir, curFrame, curMoving)
  }

  const loadImageUrl = (targetUrl: string, allowFallback: boolean) => {
    const resolvedUrl =
      targetUrl.startsWith('/shared-assets/town-assets/worlds/') && !targetUrl.includes('?')
        ? `${targetUrl}?v=px2`
        : targetUrl
    textureLoader.load(
      resolvedUrl,
      (tex) => {
        const img = tex.image as { width?: number; height?: number } | undefined
        const isSmall = Boolean(img && img.width && img.height && img.width < 600)
        mountTexture(tex, isSmall)
      },
      undefined,
      () => {
        if (allowFallback && !disposed) {
          const fb = defaultFallbackSheetUrl(spec.id, spec.themeId)
          if (fb && fb !== targetUrl) loadImageUrl(fb, false)
        }
      },
    )
  }

  if (sheetUrl) {
    loadImageUrl(sheetUrl, true)
  }

  const setFrame = (dir: Direction, frameIdx: number, moving: boolean) => {
    curDir = dir
    curFrame = frameIdx
    curMoving = moving
    applyUv(dir, frameIdx, moving)
    if (isSingleImage && moving) {
      mesh.position.y = 0.88 + Math.abs(Math.sin(frameIdx * 0.9)) * 0.14
    } else {
      mesh.position.y = 0.88
    }
  }

  return {
    id: spec.id,
    group,
    mesh,
    material,
    x: startX,
    z: startZ,
    facing: 'down',
    isMoving: false,
    walkPhase: 0,
    path: [],
    setFrame,
    dispose: () => {
      disposed = true
      geo.dispose()
      shadowGeo.dispose()
      shadowMat.dispose()
      material.dispose()
      if (loadedTex) loadedTex.dispose()
    },
  }
}
