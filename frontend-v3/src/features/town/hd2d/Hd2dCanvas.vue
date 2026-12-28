<script setup lang="ts">
/**
 * DiceFrame Worlds Original Clean-Room Three.js HD-2D Viewport (MIT).
 *
 * Features:
 * - Octopath-Traveler-inspired narrow-FOV 3D diorama camera (35..55 deg pitch, gentle +-25 deg yaw)
 * - Crisp PPU=16 NearestFilter pixel textures, organic curved paths & shimmering river
 * - Real DirectionalLight sun/moon shadows + dynamic PointLight night lamps & glowing windows
 * - Hover/Enter smooth building roof peel-away revealing 3D pixel interior furniture
 * - 2.7-head-ratio 32x48 8-frame layered pixel residents synced live with `useTownStore()`
 */

import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { useAppLocale } from '@/lib/i18n'
import { useTownStore } from '../store'
import {
  isTownBuildingKind,
  TOWN_BUILDING_KINDS,
  TOWN_WORLD_PROP_KINDS,
  type Direction,
  type MinimapEntityDot,
  type OverlayAnchor,
  type TownPropKind,
} from '../types'
import { buildHd2dBuildings, type BuiltHd2dBuilding } from './buildingBuilder'
import {
  findHd2dPath,
  generateHd2dTownLayout,
  isHd2dBuildingLotValid,
  isHd2dPropTileValid,
  WORLD_TILES_H,
  WORLD_TILES_W,
  type CustomHd2dBuildingSpec,
  type Hd2dTownLayout,
} from './layoutEngine'
import { createHd2dLightingRig, type Hd2dLightingRig } from './lightingRig'
import {
  createHd2dActor,
  type Hd2dActorInstance,
} from './octopathSpriteRig'
import { buildThemeTextureSet, type ThemeTextureSet } from './pixelTextures'
import { buildHd2dProp, type BuiltHd2dProp } from './propBuilder'
import { resolveThemeSkin, type Hd2dTopology } from './registry'
import { buildHd2dTerrain, sampleHd2dGroundY, type TerrainBuildResult } from './terrainBuilder'
import { createHd2dTouchGestures, findBuildingIdFromHits } from './hd2dTouchGestures'

const store = useTownStore()
const { t } = useAppLocale()
const hostRef = ref<HTMLElement | null>(null)

// Classic Octopath low-angle diorama camera state (defaults to lowest pitch)
const MIN_PITCH_DEG = 28
const MAX_PITCH_DEG = 56
const pitchDeg = ref(MIN_PITCH_DEG)
const yawDeg = ref(0)
const zoomDist = ref(20)

// Direct 3D Ground Prop & Building Placement (Green/Red Tile Cursor + R-key Rotation)
const propPaletteOpen = ref(false)
const buildPaletteOpen = ref(false)
const activePlaceKind = ref<TownPropKind | ''>('')
const placeRotY = ref(0)
const placeCursorValid = ref(false)
const pendingTouchPlace = ref<{ x: number; z: number } | null>(null)
const tappedBuildingId = ref('')
const placePropKinds = TOWN_WORLD_PROP_KINDS
const buildHouseKinds = TOWN_BUILDING_KINDS
let placeCursorMesh: THREE.Mesh | null = null
let placeCursorMat: THREE.MeshBasicMaterial | null = null
let placeCursorWorldX = 0
let placeCursorWorldZ = 0
let lastChoreoEventId = ''

function isBuildingPlaceKind(kind: string): boolean {
  return isTownBuildingKind(kind)
}

function rotatePlacement() {
  placeRotY.value = (placeRotY.value + 90) % 360
}

function isNpcEliminated(npcId: string): boolean {
  const town = store.activeTown
  if (!town) return false
  if (town.scenarioKind === 'werewolf' && town.werewolfGame?.seats) {
    const seat = town.werewolfGame.seats.find((s) => s.npcId === npcId)
    if (seat && !seat.alive) return true
  }
  if (town.scenarioKind === 'battle_royale' && town.battleRoyale?.survivors) {
    const surv = town.battleRoyale.survivors.find((s) => s.npcId === npcId)
    if (surv && !surv.alive) return true
  }
  return false
}

let renderer: THREE.WebGLRenderer | null = null
let scene: THREE.Scene | null = null
let camera: THREE.PerspectiveCamera | null = null
let resizeObserver: ResizeObserver | null = null
let rafId = 0

let currentWorldKey = ''
let layout: Hd2dTownLayout | null = null
let texSet: ThemeTextureSet | null = null
let terrainRes: TerrainBuildResult | null = null
let buildingsRes: { group: THREE.Group; buildings: BuiltHd2dBuilding[]; dispose: () => void } | null = null
let lightingRig: Hd2dLightingRig | null = null

const npcActors = new Map<string, Hd2dActorInstance>()
const npcSheetUrls = new Map<string, string>()
const npcIdleTimers = new Map<string, number>()
let playerActor: Hd2dActorInstance | null = null
let playerSheetUrl = ''
const propInstances = new Map<string, BuiltHd2dProp>()

// Camera pan target in world tile coordinates
const camTarget = new THREE.Vector3(24, 0, 15)
const camTargetGoal = new THREE.Vector3(24, 0, 15)
let targetZoomGoal = 23
let lastCamCmdSeq = -1
let hoveredBuildingId = ''

// Pointer interaction state
let leftDragging = false
let rightDragging = false
let dragMoved = false
let pointerStartX = 0
let pointerStartY = 0
let camStartTargetX = 0
let camStartTargetZ = 0
let yawStartDeg = 0
const raycaster = new THREE.Raycaster()
const pointerNdc = new THREE.Vector2(-2, -2)
const touchGestures = createHd2dTouchGestures({
  onMultiTouchStart: () => { leftDragging = false; rightDragging = false; dragMoved = true },
  onPinchZoom: (mult) => { targetZoomGoal = Math.max(10, Math.min(54, targetZoomGoal * mult)) },
  onTwoFingerYaw: (dx) => { yawDeg.value = Math.max(-25, Math.min(25, yawDeg.value - dx * 0.18)) },
})

// Keyboard movement state for Avatar Mode
const heldKeys = new Set<string>()

function world2dToHd2d(x2d: number, y2d: number): { x: number; z: number } {
  const town = store.activeTown
  if (!town || !layout) return { x: 23, z: 15 }
  const ww = Math.max(1, town.worldWidth || 2752)
  const wh = Math.max(1, town.worldHeight || 1536)
  return {
    x: Math.max(1.5, Math.min(layout.width - 1.5, (x2d / ww) * layout.width)),
    z: Math.max(1.5, Math.min(layout.height - 1.5, (y2d / wh) * layout.height)),
  }
}

function hd2dToWorld2d(wx: number, wz: number): { x: number; y: number } {
  const town = store.activeTown
  if (!town || !layout) return { x: 1200, y: 760 }
  const ww = Math.max(1, town.worldWidth || 2752)
  const wh = Math.max(1, town.worldHeight || 1536)
  return {
    x: Math.round((wx / layout.width) * ww),
    y: Math.round((wz / layout.height) * wh),
  }
}

function disposeWorldContents() {
  if (!scene) return
  for (const a of npcActors.values()) {
    scene.remove(a.group)
    a.dispose()
  }
  npcActors.clear()
  npcSheetUrls.clear()
  npcIdleTimers.clear()
  if (playerActor) {
    scene.remove(playerActor.group)
    playerActor.dispose()
    playerActor = null
    playerSheetUrl = ''
  }
  for (const p of propInstances.values()) {
    scene.remove(p.group)
    p.dispose()
  }
  propInstances.clear()
  if (buildingsRes) {
    scene.remove(buildingsRes.group)
    buildingsRes.dispose()
    buildingsRes = null
  }
  if (terrainRes) {
    scene.remove(terrainRes.group)
    terrainRes.dispose()
    terrainRes = null
  }
  if (lightingRig) {
    lightingRig.dispose()
    lightingRig = null
  }
  if (placeCursorMesh) {
    scene.remove(placeCursorMesh)
    placeCursorMesh.geometry.dispose()
    placeCursorMesh = null
  }
  if (placeCursorMat) {
    placeCursorMat.dispose()
    placeCursorMat = null
  }
  if (texSet) {
    texSet.dispose()
    texSet = null
  }
  // Remove remaining lights from scene before rebuilding
  for (const child of [...scene.children]) {
    scene.remove(child)
  }
}

function pickSpawnSpot(index: number): { x: number; z: number } {
  if (!layout) return { x: 24, z: 15 }
  const anchors: Array<{ x: number; z: number }> = [
    { x: layout.plazaCenter.x - 1.8, z: layout.plazaCenter.z + 1.2 },
    { x: layout.plazaCenter.x + 2.1, z: layout.plazaCenter.z - 0.8 },
    ...(layout.hasBridge
      ? [
          { x: layout.bridge.cx + layout.bridge.width * 0.45, z: layout.bridge.cz + 0.2 },
          { x: layout.bridge.cx - layout.bridge.width * 0.45, z: layout.bridge.cz - 0.2 },
        ]
      : [
          { x: layout.plazaCenter.x - 2.4, z: layout.plazaCenter.z - 1.4 },
          { x: layout.plazaCenter.x + 2.4, z: layout.plazaCenter.z + 1.4 },
        ]),
    ...layout.buildings.map((b) => ({ x: b.doorX + 0.5, z: b.doorZ + 0.5 })),
  ]
  const pick = anchors[index % anchors.length]
  return { x: pick.x, z: pick.z }
}

function syncNpcs() {
  if (!scene || !layout || !store.activeTown) return
  const town = store.activeTown
  const activeIds = new Set<string>()

  town.npcs.forEach((npc, idx) => {
    activeIds.add(npc.id)
    const desiredSheet = npc.spriteSheetUrl || ''
    const existing = npcActors.get(npc.id)
    if (existing && npcSheetUrls.get(npc.id) !== desiredSheet) {
      const keepX = existing.x
      const keepZ = existing.z
      scene!.remove(existing.group)
      existing.dispose()
      const rebuilt = createHd2dActor(
        {
          id: npc.id,
          name: npc.name,
          spriteSheetUrl: npc.spriteSheetUrl,
          avatarUrl: npc.avatarUrl,
          themeId: town.themeId,
        },
        keepX,
        keepZ,
      )
      rebuilt.group.position.y = sampleHd2dGroundY(layout!, keepX, keepZ)
      scene!.add(rebuilt.group)
      npcActors.set(npc.id, rebuilt)
      npcSheetUrls.set(npc.id, desiredSheet)
    } else if (!existing) {
      const spot = pickSpawnSpot(idx)
      const actor = createHd2dActor(
        {
          id: npc.id,
          name: npc.name,
          spriteSheetUrl: npc.spriteSheetUrl,
          avatarUrl: npc.avatarUrl,
          themeId: town.themeId,
        },
        spot.x,
        spot.z,
      )
      actor.group.position.y = sampleHd2dGroundY(layout!, spot.x, spot.z)
      scene!.add(actor.group)
      npcActors.set(npc.id, actor)
      npcSheetUrls.set(npc.id, desiredSheet)
      npcIdleTimers.set(npc.id, 1.5 + (idx % 4) * 1.1)
    }
  })

  for (const [id, actor] of Array.from(npcActors.entries())) {
    if (!activeIds.has(id)) {
      scene.remove(actor.group)
      actor.dispose()
      npcActors.delete(id)
      npcSheetUrls.delete(id)
      npcIdleTimers.delete(id)
    }
  }
}

function syncPlayerAvatar() {
  if (!scene || !layout || !store.activeTown) return
  const prof = store.activeTown.playerProfile
  const desiredSheet = store.avatarSpriteUrl || prof?.spriteSheetUrl || ''
  if (store.avatarMode && playerActor && playerSheetUrl !== desiredSheet) {
    const keepX = playerActor.x
    const keepZ = playerActor.z
    scene.remove(playerActor.group)
    playerActor.dispose()
    playerActor = createHd2dActor(
      {
        id: 'player',
        name: prof?.name || 'Traveler',
        spriteSheetUrl: desiredSheet,
        avatarUrl: prof?.avatarUrl,
        themeId: store.activeTown.themeId,
      },
      keepX,
      keepZ,
    )
    playerSheetUrl = desiredSheet
    playerActor.group.position.y = sampleHd2dGroundY(layout, keepX, keepZ)
    scene.add(playerActor.group)
  } else if (store.avatarMode && !playerActor) {
    playerActor = createHd2dActor(
      {
        id: 'player',
        name: prof?.name || 'Traveler',
        spriteSheetUrl: desiredSheet,
        avatarUrl: prof?.avatarUrl,
        themeId: store.activeTown.themeId,
      },
      layout.plazaCenter.x + 0.5,
      layout.plazaCenter.z + 2.4,
    )
    playerSheetUrl = desiredSheet
    playerActor.group.position.y = sampleHd2dGroundY(layout, playerActor.x, playerActor.z)
    scene.add(playerActor.group)
  } else if (!store.avatarMode && playerActor) {
    scene.remove(playerActor.group)
    playerActor.dispose()
    playerActor = null
    playerSheetUrl = ''
  }
}

function syncDecorProps() {
  if (!scene || !layout || !store.activeTown) return
  const skin = resolveThemeSkin(store.activeTown.themeId)
  const activeZone = store.activeTown.activeZoneId || 'main'
  const seen = new Set<string>()
  for (const p of store.activeTown.decorProps ?? []) {
    if ((p.zoneId || 'main') !== activeZone) continue
    if (isBuildingPlaceKind(p.kind || '')) continue
    seen.add(p.id)
    if (!propInstances.has(p.id)) {
      const pos = world2dToHd2d(p.x, p.y)
      const built = buildHd2dProp(p, pos.x, pos.z, skin)
      built.group.position.y = sampleHd2dGroundY(layout, pos.x, pos.z)
      scene.add(built.group)
      propInstances.set(p.id, built)
    }
  }
  for (const [id, built] of Array.from(propInstances.entries())) {
    if (!seen.has(id)) {
      scene.remove(built.group)
      built.dispose()
      propInstances.delete(id)
    }
  }
}

function extractCustomBuildings(): CustomHd2dBuildingSpec[] {
  const town = store.activeTown
  if (!town) return []
  const ww = Math.max(1, town.worldWidth || 2752)
  const wh = Math.max(1, town.worldHeight || 1536)
  const activeZone = town.activeZoneId || 'main'
  const out: CustomHd2dBuildingSpec[] = []
  for (const p of town.decorProps ?? []) {
    if ((p.zoneId || 'main') !== activeZone) continue
    if (!isBuildingPlaceKind(p.kind || '')) continue
    out.push({
      id: p.id,
      kind: p.kind || 'build_cottage',
      name: p.label || 'House',
      cx: Math.max(5, Math.min(WORLD_TILES_W - 5, (p.x / ww) * WORLD_TILES_W)),
      cz: Math.max(5, Math.min(WORLD_TILES_H - 6, (p.y / wh) * WORLD_TILES_H)),
      rotY: Number(p.rotY || 0),
    })
  }
  return out
}

function syncTideAndEliminations() {
  const town = store.activeTown
  if (!town) return
  if (terrainRes) {
    const ring = town.scenarioKind === 'battle_royale' ? (town.battleRoyale?.tideRing || 1) : 0
    terrainRes.setTideRing(ring)
  }
  for (const [id, actor] of npcActors.entries()) {
    actor.group.visible = !isNpcEliminated(id)
  }
}

function rebuildWorld() {
  const town = store.activeTown
  if (!scene || !town) return
  const customBldgs = extractCustomBuildings()
  const buildSig = customBldgs
    .map((b) => `${b.id}:${b.kind}:${b.name}@${b.cx.toFixed(1)},${b.cz.toFixed(1)}r${b.rotY || 0}`)
    .join(';')
  const topo = (town.hd2dTopology || '') as Hd2dTopology | ''
  const key = `${town.id}|${town.themeId}|${town.seed || ''}|${topo}|${buildSig}`
  if (key === currentWorldKey && layout) {
    syncNpcs()
    syncPlayerAvatar()
    syncDecorProps()
    syncTideAndEliminations()
    return
  }
  currentWorldKey = key
  disposeWorldContents()

  const skin = resolveThemeSkin(town.themeId)
  const locNames: Record<string, string> = {}
  for (const loc of town.locations ?? []) {
    locNames[loc.id] = loc.name
  }

  layout = generateHd2dTownLayout(
    skin,
    town.seed || town.id,
    locNames,
    topo ? (topo as Hd2dTopology) : undefined,
    customBldgs,
  )
  texSet = buildThemeTextureSet(skin)
  terrainRes = buildHd2dTerrain(layout, skin, texSet)
  buildingsRes = buildHd2dBuildings(layout, skin, texSet)
  lightingRig = createHd2dLightingRig(scene, skin, layout.width, layout.height)

  scene.add(terrainRes.group)
  scene.add(buildingsRes.group)

  // Publish live 1:1 synchronized HD-2D minimap into store!
  store.hd2dMinimapUrl = terrainRes.minimapDataUrl

  // Create glowing 3D placement cursor tile (shown when 3D prop/building placement is active)
  const cursorGeo = new THREE.PlaneGeometry(1.0, 1.0)
  placeCursorMat = new THREE.MeshBasicMaterial({
    color: 0x22c55e,
    transparent: true,
    opacity: 0.55,
    side: THREE.DoubleSide,
    depthWrite: false,
  })
  placeCursorMesh = new THREE.Mesh(cursorGeo, placeCursorMat)
  placeCursorMesh.rotation.x = -Math.PI / 2
  placeCursorMesh.position.set(layout.plazaCenter.x, 0.08, layout.plazaCenter.z)
  placeCursorMesh.visible = false
  scene.add(placeCursorMesh)

  camTarget.set(layout.plazaCenter.x - 1.5, 0, layout.plazaCenter.z)
  camTargetGoal.copy(camTarget)
  targetZoomGoal = 20
  zoomDist.value = 20
  pitchDeg.value = MIN_PITCH_DEG

  syncNpcs()
  syncPlayerAvatar()
  syncDecorProps()
  syncTideAndEliminations()
}

/** Choreograph live TRPG scene: move speaker & listener face-to-face (including indoors!) */
function choreographActiveTrpgScene() {
  const turn = store.activeStageTurn
  if (!turn || !layout || turn.eventId === lastChoreoEventId) return
  lastChoreoEventId = turn.eventId

  const speaker = npcActors.get(turn.speakerId)
  const listener = turn.listenerId ? npcActors.get(turn.listenerId) : undefined
  if (!speaker) return

  // Match locationId to a building interior OR fall back to central plaza / bridge
  const loc = (turn.locationId || '').toLowerCase()
  const matchedBldg = layout.buildings.find(
    (b) =>
      b.locationId.toLowerCase() === loc ||
      b.blueprint.kind.toLowerCase() === loc ||
      (loc && b.name.toLowerCase().includes(loc)),
  )

  let spotA: { x: number; z: number }
  let spotB: { x: number; z: number }
  if (matchedBldg && matchedBldg.indoorSeats.length >= 2) {
    spotA = matchedBldg.indoorSeats[0]
    spotB = matchedBldg.indoorSeats[1]
  } else if (loc.includes('bridge') || loc.includes('桥')) {
    spotA = { x: layout.bridge.cx - 0.9, z: layout.bridge.cz }
    spotB = { x: layout.bridge.cx + 0.9, z: layout.bridge.cz }
  } else {
    spotA = { x: layout.plazaCenter.x - 2.1, z: layout.plazaCenter.z + 1.6 }
    spotB = { x: layout.plazaCenter.x - 0.5, z: layout.plazaCenter.z + 1.6 }
  }

  if (Math.hypot(speaker.x - spotA.x, speaker.z - spotA.z) > 1.2) {
    speaker.path = findHd2dPath(layout, speaker.x, speaker.z, spotA.x, spotA.z)
  }
  npcIdleTimers.set(speaker.id, 7.5)

  if (listener) {
    if (Math.hypot(listener.x - spotB.x, listener.z - spotB.z) > 1.2) {
      listener.path = findHd2dPath(layout, listener.x, listener.z, spotB.x, spotB.z)
    }
    npcIdleTimers.set(listener.id, 7.5)
  }
}

function stepActorAlongPath(actor: Hd2dActorInstance, dt: number, speed: number) {
  if (actor.path.length === 0) {
    if (actor.isMoving) {
      actor.isMoving = false
      actor.setFrame(actor.facing, 0, false)
    }
    return
  }

  const next = actor.path[0]
  const dx = next.x - actor.x
  const dz = next.z - actor.z
  const dist = Math.hypot(dx, dz)

  // Lookahead + 1.35x axis hysteresis to prevent diagonal facing flicker
  const look = actor.path[Math.min(2, actor.path.length - 1)]
  const ldx = look.x - actor.x
  const ldz = look.z - actor.z
  const absX = Math.abs(ldx)
  const absZ = Math.abs(ldz)
  let dir: Direction = actor.facing
  if (absX > 0.08 || absZ > 0.08) {
    const horiz = actor.facing === 'left' || actor.facing === 'right'
    if (actor.isMoving && horiz) {
      dir = absZ > absX * 1.35 ? (ldz < 0 ? 'up' : 'down') : ldx < 0 ? 'left' : 'right'
    } else if (actor.isMoving && !horiz) {
      dir = absX > absZ * 1.35 ? (ldx < 0 ? 'left' : 'right') : ldz < 0 ? 'up' : 'down'
    } else {
      dir = absX >= absZ ? (ldx < 0 ? 'left' : 'right') : ldz < 0 ? 'up' : 'down'
    }
  }

  actor.facing = dir
  actor.isMoving = true
  actor.walkPhase += dt * 8.0
  actor.setFrame(dir, Math.floor(actor.walkPhase) % 6, true)

  if (dist <= speed * dt + 0.06) {
    actor.x = next.x
    actor.z = next.z
    actor.path.shift()
    if (actor.path.length === 0) {
      actor.isMoving = false
      actor.setFrame(actor.facing, 0, false)
    }
  } else {
    actor.x += (dx / dist) * speed * dt
    actor.z += (dz / dist) * speed * dt
  }
  const gy = layout ? sampleHd2dGroundY(layout, actor.x, actor.z) : 0
  actor.group.position.set(actor.x, gy, actor.z)
}

function updateNpcsAndPlayer(dt: number) {
  if (!layout || !store.activeTown) return
  const speedMult = store.timeSpeed === 2 ? 1.85 : store.timeSpeed === 0.5 ? 0.55 : 1.0
  const simRunning = store.timeSpeed > 0 && !store.replayMode

  // Companion following: smoothly follow player avatar when set
  const compId = store.activeTown.socialLinks?.companionNpcId || ''

  for (const [id, actor] of npcActors.entries()) {
    if (store.avatarMode && playerActor && compId === id) {
      const d = Math.hypot(playerActor.x - actor.x, playerActor.z - actor.z)
      if (d > 2.2 && actor.path.length === 0) {
        actor.path = findHd2dPath(layout, actor.x, actor.z, playerActor.x - 1.0, playerActor.z + 0.4)
      }
      stepActorAlongPath(actor, dt, 3.2 * speedMult)
      continue
    }

    if (actor.path.length > 0 && simRunning) {
      stepActorAlongPath(actor, dt, 2.2 * speedMult)
    } else {
      if (actor.isMoving) {
        actor.isMoving = false
        actor.setFrame(actor.facing, 0, false)
      }
      if (!simRunning) continue
      // Face active dialogue partner when standing nearby in a TRPG scene!
      const turn = store.activeStageTurn
      if (turn && (turn.speakerId === id || turn.listenerId === id)) {
        const partnerId = turn.speakerId === id ? turn.listenerId : turn.speakerId
        const partner = partnerId ? npcActors.get(partnerId) : undefined
        if (partner && Math.hypot(partner.x - actor.x, partner.z - actor.z) < 3.6) {
          const pdx = partner.x - actor.x
          const pdz = partner.z - actor.z
          const faceDir: Direction =
            Math.abs(pdx) >= Math.abs(pdz) ? (pdx < 0 ? 'left' : 'right') : pdz < 0 ? 'up' : 'down'
          if (actor.facing !== faceDir) {
            actor.facing = faceDir
            actor.setFrame(faceDir, 0, false)
          }
        }
      }

      const rem = (npcIdleTimers.get(id) ?? 2.5) - dt
      if (rem <= 0) {
        npcIdleTimers.set(id, 3.4 + Math.random() * 4.6)
        // Pick an organic walkable destination (including genuine indoor visits to Teahouse/Tavern/Archive!)
        const roll = Math.random()
        let tx = layout.plazaCenter.x + (Math.random() - 0.5) * 6.5
        let tz = layout.plazaCenter.z + (Math.random() - 0.5) * 5.0
        if (roll < 0.34 && layout.buildings.length > 0) {
          const b = layout.buildings[Math.floor(Math.random() * layout.buildings.length)]
          const seat = b.indoorSeats[Math.floor(Math.random() * b.indoorSeats.length)]
          tx = seat ? seat.x : b.cx
          tz = seat ? seat.z : b.cz
        } else if (roll < 0.62 && layout.buildings.length > 0) {
          const b = layout.buildings[Math.floor(Math.random() * layout.buildings.length)]
          tx = b.doorX + (Math.random() - 0.5) * 1.4
          tz = b.doorZ + (Math.random() - 0.5) * 1.0
        } else if (roll < 0.78 && layout.hasBridge) {
          tx = layout.bridge.cx + (Math.random() - 0.5) * layout.bridge.width
          tz = layout.bridge.cz + (Math.random() - 0.5) * 1.2
        }
        actor.path = findHd2dPath(layout, actor.x, actor.z, tx, tz)
      } else {
        npcIdleTimers.set(id, rem)
      }
    }
  }

  // Player Avatar WASD + path walking
  if (store.avatarMode && playerActor) {
    let vx = 0
    let vz = 0
    if (heldKeys.has('w') || heldKeys.has('arrowup')) vz -= 1
    if (heldKeys.has('s') || heldKeys.has('arrowdown')) vz += 1
    if (heldKeys.has('a') || heldKeys.has('arrowleft')) vx -= 1
    if (heldKeys.has('d') || heldKeys.has('arrowright')) vx += 1

    if (vx !== 0 || vz !== 0) {
      playerActor.path = []
      const len = Math.hypot(vx, vz)
      const spd = heldKeys.has('shift') ? 6.2 : 4.2
      const nx = Math.max(1, Math.min(layout.width - 1, playerActor.x + (vx / len) * spd * dt))
      const nz = Math.max(1, Math.min(layout.height - 1, playerActor.z + (vz / len) * spd * dt))
      const gx = Math.floor(nx)
      const gz = Math.floor(nz)
      if (layout.walkable[gz * layout.width + gx] === 1) {
        playerActor.x = nx
        playerActor.z = nz
        playerActor.group.position.set(nx, sampleHd2dGroundY(layout, nx, nz), nz)
      }
      const dir: Direction =
        Math.abs(vx) >= Math.abs(vz) ? (vx < 0 ? 'left' : 'right') : vz < 0 ? 'up' : 'down'
      playerActor.facing = dir
      playerActor.isMoving = true
      playerActor.walkPhase += dt * 9.5
      playerActor.setFrame(dir, Math.floor(playerActor.walkPhase) % 6, true)
    } else if (playerActor.path.length > 0) {
      stepActorAlongPath(playerActor, dt, 4.6)
    } else if (playerActor.isMoving) {
      playerActor.isMoving = false
      playerActor.setFrame(playerActor.facing, 0, false)
    }

    camTargetGoal.set(playerActor.x, 0, playerActor.z)
  }
}

function updateCameraAndProjection(dt: number, elapsedSec: number) {
  if (!camera || !renderer || !layout || !store.activeTown) return

  // Process store HUD camera commands (zoom/fit/focus-npc/minimap pan)
  const cmd = store.cameraCommand
  if (cmd && cmd.seq !== lastCamCmdSeq) {
    lastCamCmdSeq = cmd.seq
    if (cmd.kind === 'zoom_in') {
      targetZoomGoal = Math.max(10, targetZoomGoal * 0.82)
    } else if (cmd.kind === 'zoom_out') {
      targetZoomGoal = Math.min(54, targetZoomGoal * 1.22)
    } else if (cmd.kind === 'reset') {
      targetZoomGoal = 20
      camTargetGoal.set(layout.plazaCenter.x - 1.5, 0, layout.plazaCenter.z)
      yawDeg.value = 0
      pitchDeg.value = MIN_PITCH_DEG
    } else if (cmd.kind === 'focus_npc' && cmd.npcId) {
      const actor = npcActors.get(cmd.npcId)
      if (actor) {
        camTargetGoal.set(actor.x, 0, actor.z)
        targetZoomGoal = Math.min(targetZoomGoal, 16)
      }
    } else if (cmd.kind === 'pan_norm' && typeof cmd.nx === 'number' && typeof cmd.ny === 'number') {
      camTargetGoal.set(cmd.nx * layout.width, 0, cmd.ny * layout.height)
    }
  }

  if (store.followedNpcId && !store.avatarMode) {
    const fActor = npcActors.get(store.followedNpcId)
    if (fActor) {
      camTargetGoal.set(fActor.x, 0, fActor.z)
    }
  }

  // Clamp camera pan cleanly within world bounds
  camTargetGoal.x = Math.max(4, Math.min(layout.width - 4, camTargetGoal.x))
  camTargetGoal.z = Math.max(4, Math.min(layout.height - 4, camTargetGoal.z))

  camTarget.lerp(camTargetGoal, Math.min(1, dt * 8))
  zoomDist.value = THREE.MathUtils.lerp(zoomDist.value, targetZoomGoal, Math.min(1, dt * 8))

  const pitchRad = THREE.MathUtils.degToRad(pitchDeg.value)
  const yawRad = THREE.MathUtils.degToRad(yawDeg.value)
  const horiz = zoomDist.value * Math.cos(pitchRad)
  const vert = zoomDist.value * Math.sin(pitchRad)
  camera.position.set(
    camTarget.x + Math.sin(yawRad) * horiz,
    vert,
    camTarget.z + Math.cos(yawRad) * horiz,
  )
  camera.lookAt(camTarget.x, 0.5, camTarget.z)

  // Gentle billboard alignment: keep sprites facing camera yaw so they never look paper-thin!
  for (const a of npcActors.values()) {
    a.mesh.rotation.y = yawRad
  }
  if (playerActor) {
    playerActor.mesh.rotation.y = yawRad
  }

  // Animate shimmering river UV, bobbing rowboat, gentle wind sway on foliage & roof peel-away!
  if (terrainRes) {
    const wMat = terrainRes.waterMesh.material as THREE.MeshStandardMaterial
    if (wMat.map) {
      wMat.map.offset.y = -(elapsedSec * 0.14) % 1
    }
    terrainRes.boatGroup.position.y = 0.14 + Math.sin(elapsedSec * 2.1) * 0.04
    terrainRes.boatGroup.rotation.z = Math.sin(elapsedSec * 1.5) * 0.035
    terrainRes.foliageGroups.forEach((fg, idx) => {
      fg.rotation.z = Math.sin(elapsedSec * 1.4 + idx * 0.9) * 0.018
    })
  }
  for (const p of propInstances.values()) {
    if (p.flameMesh) {
      const s = 0.88 + Math.sin(elapsedSec * 11 + p.group.position.x) * 0.14
      p.flameMesh.scale.set(s, 0.85 + Math.cos(elapsedSec * 14) * 0.22, s)
    }
    if (p.pointLight && p.kind === 'campfire') {
      p.pointLight.intensity = 6.2 + Math.sin(elapsedSec * 9.5) * 0.9
    }
  }

  // Smooth Roof Peel-Away when hovered, when player enters, when placing props, OR during indoor TRPG dialogue!
  if (buildingsRes) {
    const activeTurn = store.activeStageTurn
    const speakingActor = activeTurn ? npcActors.get(activeTurn.speakerId) : undefined
    for (const b of buildingsRes.buildings) {
      let shouldPeel = hoveredBuildingId === b.id || tappedBuildingId.value === b.id || Boolean(activePlaceKind.value)
      if (!shouldPeel && playerActor) {
        const dx = Math.abs(playerActor.x - b.placed.cx)
        const dz = Math.abs(playerActor.z - b.placed.cz)
        if (dx < b.placed.blueprint.widthTiles * 0.65 && dz < b.placed.blueprint.depthTiles * 0.72) {
          shouldPeel = true
        }
      }
      if (!shouldPeel && speakingActor) {
        const dx = Math.abs(speakingActor.x - b.placed.cx)
        const dz = Math.abs(speakingActor.z - b.placed.cz)
        if (dx < b.placed.blueprint.widthTiles * 0.56 && dz < b.placed.blueprint.depthTiles * 0.56) {
          shouldPeel = true
        }
      }
      b.peelTarget = shouldPeel ? 1 : 0
      b.peelCurrent = THREE.MathUtils.lerp(b.peelCurrent, b.peelTarget, Math.min(1, dt * 10))
      const op = 1 - b.peelCurrent * 0.92
      b.roofGroup.visible = op > 0.12
      b.roofGroup.position.y = b.baseRoofY + b.peelCurrent * 0.45
      for (const rm of b.roofMaterials) {
        rm.opacity = op
      }
      // Smoothly lower front cutaway wall & illuminate cozy interior lamp when peeking inside!
      b.frontCutawayGroup.scale.y = Math.max(0.18, 1 - b.peelCurrent * 0.82)
      b.interiorLight.intensity = b.peelCurrent * 6.8
    }
  }

  // Project 3D actor heads to exact CSS coordinates for WorldLabelLayer & Minimap!
  const el = hostRef.value
  if (!el) return
  const viewW = Math.max(1, el.clientWidth)
  const viewH = Math.max(1, el.clientHeight)
  const town = store.activeTown
  const now = Date.now()
  const bubbles = store.activeBubbleMap

  const anchors: OverlayAnchor[] = []
  const dots: MinimapEntityDot[] = []
  const tmpProj = new THREE.Vector3()
  const pseudoZoom = Math.max(0.55, Math.min(1.45, 22 / Math.max(8, zoomDist.value)))

  for (const npc of town.npcs) {
    const actor = npcActors.get(npc.id)
    if (!actor || !actor.group.visible) continue
    tmpProj.set(actor.x, actor.group.position.y + 1.92, actor.z).project(camera)
    const sx = (tmpProj.x * 0.5 + 0.5) * viewW
    const sy = (-tmpProj.y * 0.5 + 0.5) * viewH
    const activeB = bubbles[npc.id]
    const bubbleValid = Boolean(activeB && activeB.expiresAt > now)
    if (tmpProj.z < 1) {
      anchors.push({
        id: npc.id,
        name: npc.name,
        roleTitle: store.npcRoleLabel(npc),
        screenX: sx,
        screenY: sy,
        zoom: pseudoZoom,
        isSpeaking: bubbleValid,
        isFollowed: store.followedNpcId === npc.id,
        mood: npc.mood,
        statusText: npc.statusText || '',
        bubbleSpeech: bubbleValid ? activeB.speech : '',
        bubbleThought: bubbleValid ? activeB.innerThought : '',
      })
    }
    dots.push({
      id: npc.id,
      nx: actor.x / layout.width,
      ny: actor.z / layout.height,
      color: npc.accentColor || '#60a5fa',
      isSpeaking: bubbleValid,
      isFollowed: store.followedNpcId === npc.id,
    })
  }

  if (store.avatarMode && playerActor) {
    dots.push({
      id: 'player',
      nx: playerActor.x / layout.width,
      ny: playerActor.z / layout.height,
      color: '#22c55e',
      isPlayer: true,
    })
    // Nearby interactable [E] check
    let bestDist = 3.2
    let bestTarget: {
      targetType: 'npc' | 'object'
      targetId: string
      name: string
      screenX: number
      screenY: number
    } | null = null
    for (const npc of town.npcs) {
      const a = npcActors.get(npc.id)
      if (!a) continue
      const d = Math.hypot(a.x - playerActor.x, a.z - playerActor.z)
      if (d < bestDist) {
        bestDist = d
        tmpProj.set(a.x, a.group.position.y + 1.92, a.z).project(camera)
        bestTarget = {
          targetType: 'npc',
          targetId: npc.id,
          name: npc.name,
          screenX: (tmpProj.x * 0.5 + 0.5) * viewW,
          screenY: (-tmpProj.y * 0.5 + 0.5) * viewH,
        }
      }
    }
    store.nearbyInteractable = bestTarget
  } else if (store.nearbyInteractable !== null) {
    store.nearbyInteractable = null
  }

  const spanW = Math.min(1, (zoomDist.value * 1.15) / layout.width)
  const spanH = Math.min(1, (zoomDist.value * 0.85) / layout.height)
  store.updateProjectionFrame(anchors, dots, {
    x: Math.max(0, Math.min(1 - spanW, camTarget.x / layout.width - spanW / 2)),
    y: Math.max(0, Math.min(1 - spanH, camTarget.z / layout.height - spanH / 2)),
    w: spanW,
    h: spanH,
    zoom: pseudoZoom,
  })
}

function applyPlaceCursorAt(gx: number, gz: number) {
  if (!activePlaceKind.value || !placeCursorMesh || !placeCursorMat || !layout) return
  placeCursorWorldX = gx
  placeCursorWorldZ = gz
  const isBuild = isBuildingPlaceKind(activePlaceKind.value)
  placeCursorMesh.scale.set(isBuild ? 5.0 : 1.0, isBuild ? 4.0 : 1.0, 1)
  const valid = isBuild ? isHd2dBuildingLotValid(layout, gx, gz) : isHd2dPropTileValid(layout, gx, gz)
  placeCursorValid.value = valid
  placeCursorMesh.position.set(gx, 0.08, gz)
  placeCursorMat.color.setHex(valid ? 0x22c55e : 0xef4444)
  placeCursorMesh.visible = true
}

function updateHoverRaycast() {
  if (!camera || !buildingsRes || leftDragging || rightDragging) return
  if (activePlaceKind.value && placeCursorMesh && placeCursorMat && terrainRes && layout) {
    if (pendingTouchPlace.value) {
      applyPlaceCursorAt(pendingTouchPlace.value.x, pendingTouchPlace.value.z)
      return
    }
    raycaster.setFromCamera(pointerNdc, camera)
    const gHits = raycaster.intersectObject(terrainRes.group, true)
    if (gHits.length > 0) applyPlaceCursorAt(Math.floor(gHits[0].point.x) + 0.5, Math.floor(gHits[0].point.z) + 0.5)
    else placeCursorMesh.visible = false
    return
  } else if (placeCursorMesh) {
    placeCursorMesh.visible = false
  }
  raycaster.setFromCamera(pointerNdc, camera)
  hoveredBuildingId = findBuildingIdFromHits(raycaster.intersectObjects(buildingsRes.group.children, true))
}

function updatePointerNdc(e: PointerEvent) {
  const el = hostRef.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  pointerNdc.x = ((e.clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1
  pointerNdc.y = -((e.clientY - rect.top) / Math.max(1, rect.height)) * 2 + 1
}

function commitPlacement() {
  if (!activePlaceKind.value || !placeCursorValid.value) return
  const kind = activePlaceKind.value
  const pos2d = hd2dToWorld2d(placeCursorWorldX, placeCursorWorldZ)
  const label = store.hd2dPlacementLabel || (store.copy.v4.forgePropKinds as Partial<Record<TownPropKind, { label: string }>>)[kind]?.label || kind
  const isBuild = isBuildingPlaceKind(kind)
  pendingTouchPlace.value = null
  void store.placeWorldProp({ kind, label, x: pos2d.x, y: pos2d.y, rotY: placeRotY.value }).then((res) => {
    if (res?.ok && isBuild) {
      store.notify(store.copy.v4.hd2dHouseBuiltToast)
      store.hd2dPlacementLabel = ''
      buildPaletteOpen.value = false
      activePlaceKind.value = ''
    }
  })
}

function onPointerDown(e: PointerEvent) {
  if (!hostRef.value) return
  if (e.pointerType !== 'mouse') {
    try { hostRef.value.setPointerCapture(e.pointerId) } catch { /* ignore */ }
  }
  updatePointerNdc(e)
  if (touchGestures.onPointerDown(e)) return
  pointerStartX = e.clientX
  pointerStartY = e.clientY
  dragMoved = false
  if (e.button === 2) {
    rightDragging = true
    yawStartDeg = yawDeg.value
  } else if (e.button === 0) {
    leftDragging = true
    camStartTargetX = camTargetGoal.x
    camStartTargetZ = camTargetGoal.z
  }
}

function onPointerMove(e: PointerEvent) {
  if (!hostRef.value) return
  updatePointerNdc(e)
  if (touchGestures.onPointerMove(e)) return
  const dx = e.clientX - pointerStartX
  const dy = e.clientY - pointerStartY
  if (Math.hypot(dx, dy) > 5) dragMoved = true
  if (rightDragging) {
    yawDeg.value = Math.max(-25, Math.min(25, yawStartDeg - dx * 0.14))
    return
  }
  if (leftDragging && dragMoved) {
    if (store.followedNpcId) store.followedNpcId = null
    const panScale = zoomDist.value * 0.0018
    const yawRad = THREE.MathUtils.degToRad(yawDeg.value)
    const rx = Math.cos(yawRad)
    const rz = -Math.sin(yawRad)
    const fx = Math.sin(yawRad)
    const fz = Math.cos(yawRad)
    camTargetGoal.x = camStartTargetX - (dx * rx + dy * fx) * panScale
    camTargetGoal.z = camStartTargetZ - (dx * rz + dy * fz) * panScale
  }
}

function onPointerCancel(e: PointerEvent) {
  touchGestures.onPointerCancel(e)
  try { if (hostRef.value?.hasPointerCapture?.(e.pointerId)) hostRef.value.releasePointerCapture(e.pointerId) } catch { /* ignore */ }
  leftDragging = false
  rightDragging = false
  dragMoved = false
}

function onPointerUp(e: PointerEvent) {
  updatePointerNdc(e)
  const { wasMultiTouch } = touchGestures.onPointerUp(e)
  try { if (hostRef.value?.hasPointerCapture?.(e.pointerId)) hostRef.value.releasePointerCapture(e.pointerId) } catch { /* ignore */ }
  const wasDrag = dragMoved
  const btn = e.button
  leftDragging = false
  rightDragging = false
  dragMoved = false
  if (wasMultiTouch || btn !== 0 || wasDrag || !camera || !scene || !layout) return

  if (activePlaceKind.value && terrainRes) {
    if (e.pointerType !== 'mouse') {
      raycaster.setFromCamera(pointerNdc, camera)
      const gHits = raycaster.intersectObject(terrainRes.group, true)
      if (gHits.length > 0) {
        const gx = Math.floor(gHits[0].point.x) + 0.5
        const gz = Math.floor(gHits[0].point.z) + 0.5
        pendingTouchPlace.value = { x: gx, z: gz }
        applyPlaceCursorAt(gx, gz)
      }
      return
    }
    commitPlacement()
    return
  }

  raycaster.setFromCamera(pointerNdc, camera)
  const npcMeshes = Array.from(npcActors.values()).map((a) => a.mesh)
  const npcHits = raycaster.intersectObjects(npcMeshes, false)
  if (npcHits.length > 0) {
    const id = String(npcHits[0].object.userData?.actorId || '')
    if (id && id !== 'player') { store.inspectNpc(id, true); return }
  }
  if (e.pointerType !== 'mouse' && buildingsRes) {
    const bId = findBuildingIdFromHits(raycaster.intersectObjects(buildingsRes.group.children, true))
    if (bId) { tappedBuildingId.value = tappedBuildingId.value === bId ? '' : bId; return }
  }
  if (store.avatarMode && playerActor && terrainRes) {
    const groundHits = raycaster.intersectObject(terrainRes.group, true)
    if (groundHits.length > 0) {
      const pt = groundHits[0].point
      playerActor.path = findHd2dPath(layout, playerActor.x, playerActor.z, pt.x, pt.z)
    }
  }
}

function onWheel(e: WheelEvent) {
  if (store.bookOpen || store.godDirectorOpen || store.worldIntroOpen || store.dfImportOpen) return
  e.preventDefault()
  const factor = e.deltaY > 0 ? 1.09 : 0.91
  targetZoomGoal = Math.max(10, Math.min(54, targetZoomGoal * factor))
}

function onKeyDown(e: KeyboardEvent) {
  const target = e.target as HTMLElement | null
  if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) {
    return
  }
  const k = e.key.toLowerCase()
  if (k === 'r' && activePlaceKind.value) {
    rotatePlacement()
    return
  }
  if (k === 'escape' && activePlaceKind.value) {
    cancelPlacementMode()
    return
  }
  heldKeys.add(k)
}

function onKeyUp(e: KeyboardEvent) {
  heldKeys.delete(e.key.toLowerCase())
}

function setStreetView() {
  pitchDeg.value = MIN_PITCH_DEG
  targetZoomGoal = 16
}

function setOverlookView() {
  pitchDeg.value = 54
  targetZoomGoal = 29
  yawDeg.value = 0
}

function togglePropPalette() {
  buildPaletteOpen.value = false
  propPaletteOpen.value = !propPaletteOpen.value
  activePlaceKind.value = propPaletteOpen.value ? 'campfire' : ''
  pendingTouchPlace.value = null
}

function toggleBuildPalette() {
  propPaletteOpen.value = false
  buildPaletteOpen.value = !buildPaletteOpen.value
  activePlaceKind.value = buildPaletteOpen.value ? 'build_cottage' : ''
  pendingTouchPlace.value = null
}

function cancelPlacementMode() {
  propPaletteOpen.value = false
  buildPaletteOpen.value = false
  activePlaceKind.value = ''
  pendingTouchPlace.value = null
}

watch(activePlaceKind, () => { pendingTouchPlace.value = null })

watch(() => store.hd2dPlacementRequest, (reqKind) => {
  if (!reqKind) return
  propPaletteOpen.value = !isBuildingPlaceKind(reqKind)
  buildPaletteOpen.value = isBuildingPlaceKind(reqKind)
  activePlaceKind.value = reqKind
  store.hd2dPlacementRequest = ''
})

watch(() => store.activeStageTurn?.eventId, () => choreographActiveTrpgScene())
watch(() => [store.avatarSpriteUrl, store.activeTown?.playerProfile?.spriteSheetUrl, store.avatarMode], () => syncPlayerAvatar())
watch(
  () => [
    store.activeTown?.id, store.activeTown?.themeId, store.activeTown?.seed, store.activeTown?.hd2dTopology,
    store.activeTown?.scenarioKind, store.activeTown?.battleRoyale?.tideRing, store.activeTown?.werewolfGame?.round,
    store.activeTown?.werewolfGame?.phase, store.activeTown?.npcs.length, store.activeTown?.decorProps?.length,
    store.avatarMode, store.sceneVersion,
  ],
  () => rebuildWorld(),
)

function onWindowBlur() {
  touchGestures.reset()
  leftDragging = false; rightDragging = false; dragMoved = false
}

onMounted(() => {
  const el = hostRef.value
  if (!el) return

  scene = new THREE.Scene()
  const w = Math.max(320, el.clientWidth)
  const h = Math.max(240, el.clientHeight)
  // Narrow 34-degree telephoto FOV gives authentic Octopath HD-2D miniature diorama depth!
  camera = new THREE.PerspectiveCamera(34, w / h, 0.5, 220)

  renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' })
  renderer.setPixelRatio(Math.min(Math.max(window.devicePixelRatio || 1, 1), 2))
  renderer.setSize(w, h, false)
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = THREE.PCFSoftShadowMap
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.05
  renderer.outputColorSpace = THREE.SRGBColorSpace
  renderer.domElement.style.width = '100%'
  renderer.domElement.style.height = '100%'
  renderer.domElement.style.display = 'block'
  el.appendChild(renderer.domElement)

  rebuildWorld()

  resizeObserver = new ResizeObserver(() => {
    if (!renderer || !camera || !hostRef.value) return
    const nw = Math.max(320, hostRef.value.clientWidth)
    const nh = Math.max(240, hostRef.value.clientHeight)
    camera.aspect = nw / nh
    camera.updateProjectionMatrix()
    renderer.setSize(nw, nh, false)
  })
  resizeObserver.observe(el)

  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('keyup', onKeyUp)

  let prevMs = performance.now()
  let elapsedSec = 0
  const animate = (nowMs: number) => {
    rafId = requestAnimationFrame(animate)
    const dt = Math.min(0.05, Math.max(0.001, (nowMs - prevMs) / 1000))
    prevMs = nowMs
    elapsedSec += dt

    if (store.activeTown && lightingRig && buildingsRes && terrainRes) {
      const mins = store.activeTown.minutesOfDay ?? 560
      const isRainy = store.activeTown.weather === 'rainy'
      lightingRig.update(
        mins,
        isRainy,
        dt,
        elapsedSec,
        buildingsRes.buildings,
        terrainRes.lampLights,
        terrainRes.lampEmissiveMats,
      )
    }

    updateHoverRaycast()
    updateNpcsAndPlayer(dt)
    updateCameraAndProjection(dt, elapsedSec)

    if (renderer && scene && camera) {
      renderer.render(scene, camera)
    }
  }
  window.addEventListener('blur', onWindowBlur)
  rafId = requestAnimationFrame(animate)
})

onBeforeUnmount(() => {
  touchGestures.reset()
  cancelAnimationFrame(rafId)
  window.removeEventListener('keydown', onKeyDown)
  window.removeEventListener('keyup', onKeyUp)
  window.removeEventListener('blur', onWindowBlur)
  if (resizeObserver) {
    resizeObserver.disconnect()
    resizeObserver = null
  }
  disposeWorldContents()
  store.hd2dMinimapUrl = ''
  if (renderer) {
    renderer.dispose()
    renderer.domElement.remove()
    renderer = null
  }
  scene = null
  camera = null
})
</script>

<template>
  <div
    ref="hostRef"
    class="town-hd2d-host"
    :data-art-style="store.activeTown?.artStyle?.preset || 'watercolor_rpg'"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="onPointerUp"
    @pointercancel="onPointerCancel"
    @wheel="onWheel"
    @contextmenu.prevent
  >
    <!-- Gentle Octopath-style top/bottom edge vignette depth cue (leaves playable center 100% razor sharp) -->
    <div class="hd2d-tilt-frame" aria-hidden="true" />

    <!-- 3D Prop & Building Placement Status Pill (when placing directly on 3D HD-2D ground) -->
    <div v-if="activePlaceKind" class="hd2d-place-banner" :class="{ blocked: !placeCursorValid }" @pointerdown.stop @pointerup.stop @pointercancel.stop>
      <span>
        {{ isBuildingPlaceKind(activePlaceKind) ? (placeCursorValid ? store.copy.v4.hd2dBuildHintOk : store.copy.v4.hd2dBuildHintBlocked) : (placeCursorValid ? store.copy.v4.hd2dPlaceHintOk : store.copy.v4.hd2dPlaceHintBlocked) }}
      </span>
      <button data-df-ui="town" class="hd2d-cam-btn" @click="rotatePlacement">{{ store.copy.v4.hd2dRotateHint(placeRotY) }}</button>
      <button data-df-ui="town" class="hd2d-cam-btn" @click="cancelPlacementMode">{{ store.copy.v4.hd2dPlaceCancelBtn }}</button>
    </div>

    <div v-if="activePlaceKind && pendingTouchPlace" class="hd2d-touch-confirm" @pointerdown.stop @pointerup.stop @pointercancel.stop>
      <button data-df-ui="town" class="hd2d-cam-btn active" :disabled="!placeCursorValid" @click="commitPlacement">{{ t('mobileConfirmPlace') }}</button>
      <button data-df-ui="town" class="hd2d-cam-btn" @click="rotatePlacement">{{ t('mobileRotatePlace') }} ({{ placeRotY }}°)</button>
      <button data-df-ui="town" class="hd2d-cam-btn" @click="cancelPlacementMode">{{ t('cancel') }}</button>
    </div>

    <!-- Right-edge compact Octopath camera pitch & 3D placement rail -->
    <div class="hd2d-cam-rail" :class="{ shifted: store.trpgFeedOpen || !store.sidePanelCollapsed }" @pointerdown.stop @pointerup.stop @pointercancel.stop @wheel.stop>
      <button data-df-ui="town" class="hd2d-cam-btn" :class="{ active: propPaletteOpen }" @click="togglePropPalette">
        {{ store.copy.v4.hd2dPlacePropBtn }}
      </button>
      <div v-if="propPaletteOpen" class="hd2d-prop-picker hd2d-prop-picker-scroll">
        <button v-for="pk in placePropKinds" :key="pk" data-df-ui="town" class="hd2d-prop-chip" :class="{ active: activePlaceKind === pk }" :title="store.copy.v4.forgePropKinds[pk]?.desc" @click="activePlaceKind = pk">
          {{ store.copy.v4.forgePropKinds[pk]?.label.slice(0, 4) || pk }}
        </button>
      </div>
      <button data-df-ui="town" class="hd2d-cam-btn" :class="{ active: buildPaletteOpen }" @click="toggleBuildPalette">
        {{ store.copy.v4.hd2dBuildHouseBtn }}
      </button>
      <div v-if="buildPaletteOpen" class="hd2d-prop-picker hd2d-prop-picker-scroll">
        <button v-for="bk in buildHouseKinds" :key="bk" data-df-ui="town" class="hd2d-prop-chip" :class="{ active: activePlaceKind === bk }" :title="store.copy.v4.forgePropKinds[bk]?.desc" @click="activePlaceKind = bk">
          {{ store.copy.v4.forgePropKinds[bk]?.label.slice(0, 4) || bk }}
        </button>
      </div>
      <span class="hd2d-cam-label">{{ store.copy.v4.hd2dPitchLabel }}</span>
      <input v-model.number="pitchDeg" type="range" :min="MIN_PITCH_DEG" :max="MAX_PITCH_DEG" step="1" class="hd2d-pitch-slider" :aria-label="store.copy.v4.hd2dPitchLabel" />
      <button data-df-ui="town" class="hd2d-cam-btn" @click="setStreetView">{{ store.copy.v4.hd2dStreetBtn }}</button>
      <button data-df-ui="town" class="hd2d-cam-btn" @click="setOverlookView">{{ store.copy.v4.hd2dOverlookBtn }}</button>
    </div>
  </div>
</template>

<style scoped>
.town-hd2d-host {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  overflow: hidden;
  cursor: grab;
  user-select: none;
  touch-action: none;
}

.town-hd2d-host:active {
  cursor: grabbing;
}

/* Real-time HD-2D art style tone grading (pairs with AI imagegen styleHint) */
.town-hd2d-host[data-art-style='ink_wuxia'] :deep(canvas) {
  filter: saturate(0.84) contrast(1.07) hue-rotate(-6deg);
}
.town-hd2d-host[data-art-style='cozy_ghibli'] :deep(canvas) {
  filter: saturate(1.18) brightness(1.04) contrast(1.02);
}
.town-hd2d-host[data-art-style='steampunk_brass'] :deep(canvas) {
  filter: sepia(0.24) saturate(1.12) contrast(1.06);
}
.town-hd2d-host[data-art-style='dark_gothic'] :deep(canvas) {
  filter: saturate(0.74) contrast(1.12) brightness(0.92) hue-rotate(8deg);
}

.hd2d-tilt-frame {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(
    to bottom,
    rgba(16, 22, 28, 0.16) 0%,
    rgba(16, 22, 28, 0) 11%,
    rgba(16, 22, 28, 0) 88%,
    rgba(16, 22, 28, 0.22) 100%
  );
}

.hd2d-cam-rail {
  position: absolute;
  right: 16px;
  bottom: 92px;
  z-index: 16;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 8px 6px;
  border-radius: 14px;
  background: var(--tw-obsidian-soft);
  border: 1px solid var(--tw-brass-dim);
  box-shadow: var(--tw-shadow-game);
  backdrop-filter: blur(8px);
  transition: right 0.2s ease;
}

.hd2d-cam-rail.shifted {
  right: 368px;
}

.hd2d-cam-label {
  font-size: 10px;
  font-weight: 700;
  color: var(--tw-parchment-muted);
}

.hd2d-pitch-slider {
  writing-mode: vertical-lr;
  direction: rtl;
  width: 18px;
  height: 76px;
  accent-color: var(--tw-brass);
  cursor: pointer;
}

.hd2d-cam-btn {
  border: 1px solid var(--tw-brass-dim);
  background: linear-gradient(180deg, var(--tw-btn-top), var(--tw-btn-bottom));
  color: var(--tw-parchment);
  font-size: 11px;
  font-weight: 600;
  border-radius: 8px;
  padding: 3px 6px;
  cursor: pointer;
  transition: background 0.15s ease;
}

.hd2d-cam-btn:hover,
.hd2d-cam-btn.active {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass);
  color: var(--tw-brass-bright);
}

.hd2d-prop-picker {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--tw-brass-dim);
}

.hd2d-prop-picker-scroll {
  max-height: 220px;
  overflow-y: auto;
  padding-right: 2px;
}

.hd2d-prop-chip {
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  font-size: 10px;
  font-weight: 700;
  border-radius: 6px;
  padding: 2px 4px;
  cursor: pointer;
}

.hd2d-prop-chip.active {
  background: #22c55e;
  color: #ffffff;
  border-color: #16a34a;
}

.hd2d-place-banner {
  position: absolute;
  top: 74px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 20;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 12px;
  border-radius: 999px;
  background: rgba(20, 83, 45, 0.92);
  border: 1px solid rgba(74, 222, 128, 0.6);
  color: #ecfdf5;
  font-size: 12px;
  font-weight: 700;
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25);
}

.hd2d-place-banner.blocked {
  background: rgba(127, 29, 29, 0.92);
  border-color: rgba(248, 113, 113, 0.65);
  color: #fef2f2;
}
</style>
