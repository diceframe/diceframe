/**
 * Deterministic Organic Town Layout Generator & Smoothed A* Pathfinder for HD-2D Worlds.
 *
 * Clean-room original generator: produces natural winding rivers, curved cobbled/dirt avenues,
 * stone town squares, non-overlapping courtyard building lots, bridge crossings, docks,
 * streetlamps, and lush framing foliage from any (themeId, seed) with zero external API calls.
 */

import {
  resolveCustomBuildingBlueprint,
  type BuildingBlueprintDef,
  type Hd2dTopology,
  type ThemeSkinDef,
} from './registry'

export const WORLD_TILES_W = 72
export const WORLD_TILES_H = 48

export type CellKind = 'grass' | 'water' | 'road' | 'plaza' | 'bridge' | 'courtyard' | 'building'

export interface PlacedBuilding {
  id: string
  locationId: string
  name: string
  blueprint: BuildingBlueprintDef
  /** Center X, Z in world tiles (0..WORLD_TILES_W, 0..WORLD_TILES_H) */
  cx: number
  cz: number
  /** Optional building rotation in degrees (0, 90, 180, 270) */
  rotY?: number
  /** Doorway tile coordinate just in front of front entrance */
  doorX: number
  doorZ: number
  /** Face-to-face indoor staging spots for TRPG dialogue & acting */
  indoorSeats: Array<{ x: number; z: number }>
}

export interface PlacedLamp {
  x: number
  z: number
}

export interface PlacedFoliage {
  x: number
  z: number
  scale: number
  variant: number
}

export interface PlacedBridge {
  cx: number
  cz: number
  width: number
  depth: number
}

export interface PlacedDock {
  x: number
  z: number
  side: 'left' | 'right'
}

export interface Hd2dTownLayout {
  width: number
  height: number
  topology: Hd2dTopology
  hasOceanPerimeter: boolean
  hasBridge: boolean
  cells: CellKind[]
  /** 1 = walkable, 0 = blocked */
  walkable: Uint8Array
  riverCenterX: number[]
  riverHalfW: number[]
  plazaCenter: { x: number; z: number }
  buildings: PlacedBuilding[]
  bridge: PlacedBridge
  dock: PlacedDock
  lamps: PlacedLamp[]
  foliage: PlacedFoliage[]
}

export interface CustomHd2dBuildingSpec {
  id: string
  kind: string
  name: string
  cx: number
  cz: number
  rotY?: number
}

function hashSeed(text: string): number {
  let h = 2166136261 >>> 0
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

function makeRng(seed: number): () => number {
  let s = seed >>> 0
  return () => {
    s = (s + 0x6d2b79f5) | 0
    let t = Math.imul(s ^ (s >>> 15), 1 | s)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export function generateHd2dTownLayout(
  skin: ThemeSkinDef,
  seedText: string,
  locationNames?: Record<string, string>,
  topologyOverride?: Hd2dTopology,
  extraCustomBuildings?: CustomHd2dBuildingSpec[],
): Hd2dTownLayout {
  const W = WORLD_TILES_W
  const H = WORLD_TILES_H
  const topology: Hd2dTopology = topologyOverride || skin.defaultTopology || 'river_valley'
  const rng = makeRng(hashSeed(`hd2d:${skin.id}:${topology}:${seedText || 'default'}`))
  const cells: CellKind[] = new Array<CellKind>(W * H).fill('grass')

  const idx = (x: number, z: number) => z * W + x
  const inBounds = (x: number, z: number) => x >= 0 && x < W && z >= 0 && z < H

  const hasOceanPerimeter = topology === 'island_ring' || topology === 'peninsula'
  const hasBridge = topology === 'river_valley' || topology === 'twin_rivers'

  // 1. Carve seeded water topology (6 distinct ecological topologies across 72x48!)
  const riverBaseX = W * 0.34 + (rng() - 0.5) * 6.0
  const riverPhase = rng() * Math.PI * 2
  const riverAmp = 2.4 + rng() * 2.0
  const riverCenterX: number[] = []
  const riverHalfW: number[] = []

  if (topology === 'island_ring') {
    const icx = W * 0.5 + (rng() - 0.5) * 2.4
    const icz = H * 0.5 + (rng() - 0.5) * 1.8
    const rx = W * 0.41
    const rz = H * 0.41
    for (let z = 0; z < H; z++) {
      riverCenterX.push(-10)
      riverHalfW.push(0)
      for (let x = 0; x < W; x++) {
        const ang = Math.atan2(z - icz, x - icx)
        const wobble = 1 + Math.sin(ang * 3 + riverPhase) * 0.08 + Math.cos(ang * 5) * 0.04
        const d = Math.hypot((x + 0.5 - icx) / (rx * wobble), (z + 0.5 - icz) / (rz * wobble))
        if (d > 1.0) cells[idx(x, z)] = 'water'
      }
    }
  } else if (topology === 'peninsula') {
    for (let z = 0; z < H; z++) {
      riverCenterX.push(-10)
      riverHalfW.push(0)
      for (let x = 0; x < W; x++) {
        const southShore = H - 7.5 + Math.sin(x * 0.14 + riverPhase) * 2.2
        const eastShore = W - 9.0 + Math.cos(z * 0.16 + riverPhase) * 2.2
        if (z > southShore || x > eastShore) {
          cells[idx(x, z)] = 'water'
        }
      }
    }
  } else if (topology === 'snow_hollow' || topology === 'ring_town') {
    // Gentle curved northern brook so the entire center opens up into a grand town ring
    for (let z = 0; z < H; z++) {
      riverCenterX.push(-10)
      riverHalfW.push(0)
      for (let x = 0; x < W; x++) {
        const brookZ = 3.4 + Math.sin(x * 0.12 + riverPhase) * 1.5
        if (z < brookZ) cells[idx(x, z)] = 'water'
      }
    }
  } else {
    // river_valley or twin_rivers
    for (let z = 0; z < H; z++) {
      const t = z / (H - 1)
      const cx = riverBaseX + Math.sin(t * Math.PI * 2 + riverPhase) * riverAmp
      const hw = 2.6 + Math.sin(t * Math.PI * 3 + 0.7) * 0.45
      riverCenterX.push(cx)
      riverHalfW.push(hw)
      for (let x = 0; x < W; x++) {
        if (Math.abs(x + 0.5 - cx) <= hw) {
          cells[idx(x, z)] = 'water'
        }
        if (topology === 'twin_rivers') {
          const cx2 = W - 16.5 + Math.cos(t * Math.PI * 1.8 + riverPhase) * 2.2
          if (Math.abs(x + 0.5 - cx2) <= 2.1) {
            cells[idx(x, z)] = 'water'
          }
        }
      }
    }
  }

  // 2. Central Town Square Plaza
  const plazaZ = Math.round(
    topology === 'peninsula' ? H * 0.42 : H * 0.5 + (rng() - 0.5) * 2.4,
  )
  const plazaX = Math.round(
    hasBridge
      ? Math.max(riverCenterX[plazaZ] + 13.5, W * 0.6 + (rng() - 0.5) * 2.8)
      : topology === 'peninsula'
        ? W * 0.42 + (rng() - 0.5) * 2.4
        : W * 0.5 + (rng() - 0.5) * 2.0,
  )
  const plazaRx = topology === 'snow_hollow' || topology === 'ring_town' ? 6.4 : 5.6
  const plazaRz = topology === 'snow_hollow' || topology === 'ring_town' ? 4.8 : 4.2
  for (let z = 0; z < H; z++) {
    for (let x = 0; x < W; x++) {
      const dx = (x + 0.5 - plazaX) / plazaRx
      const dz = (z + 0.5 - plazaZ) / plazaRz
      if (dx * dx + dz * dz <= 1.0 && cells[idx(x, z)] !== 'water') {
        cells[idx(x, z)] = 'plaza'
      }
    }
  }

  // 3. Organic Roads (circular ring road for island/snow/ring topologies, curving avenue + bridge for river!)
  const roadZAt = (x: number) => {
    const t = x / (W - 1)
    return plazaZ + Math.sin(t * Math.PI * 2 + 0.4) * 2.1
  }
  const bridgeZ = Math.round(roadZAt(hasBridge ? riverCenterX[plazaZ] : W * 0.5))
  const bridgeCenterX = hasBridge ? riverCenterX[Math.max(0, Math.min(H - 1, bridgeZ))] : plazaX
  const bridgeWidth = hasBridge
    ? Math.ceil(riverHalfW[Math.max(0, Math.min(H - 1, bridgeZ))] * 2 + 2.8)
    : 4

  if (topology === 'island_ring' || topology === 'snow_hollow' || topology === 'ring_town') {
    const ringRx = topology === 'island_ring' ? 18.5 : 21.0
    const ringRz = topology === 'island_ring' ? 12.2 : 13.5
    for (let z = 1; z < H - 1; z++) {
      for (let x = 1; x < W - 1; x++) {
        if (cells[idx(x, z)] === 'water' || cells[idx(x, z)] === 'plaza') continue
        const d = Math.hypot((x + 0.5 - plazaX) / ringRx, (z + 0.5 - plazaZ) / ringRz)
        if (Math.abs(d - 1.0) <= 0.11) {
          cells[idx(x, z)] = 'road'
        }
      }
    }
    // Cross spokes linking central square to the outer ring boulevard
    for (let x = Math.round(plazaX - ringRx); x <= Math.round(plazaX + ringRx); x++) {
      for (let dz = -1; dz <= 1; dz++) {
        const zz = plazaZ + dz
        if (inBounds(x, zz) && cells[idx(x, zz)] === 'grass') cells[idx(x, zz)] = 'road'
      }
    }
    for (let z = Math.round(plazaZ - ringRz); z <= Math.round(plazaZ + ringRz); z++) {
      for (let dx = -1; dx <= 1; dx++) {
        const xx = plazaX + dx
        if (inBounds(xx, z) && cells[idx(xx, z)] === 'grass') cells[idx(xx, z)] = 'road'
      }
    }
  } else {
    for (let x = 0; x < W; x++) {
      const rz = roadZAt(x)
      for (let z = Math.floor(rz - 1.8); z <= Math.ceil(rz + 1.8); z++) {
        if (!inBounds(x, z)) continue
        if (Math.abs(z + 0.5 - rz) <= 1.35) {
          const cur = cells[idx(x, z)]
          if (cur === 'water') {
            if (hasBridge) cells[idx(x, z)] = 'bridge'
          } else if (cur !== 'plaza') {
            cells[idx(x, z)] = 'road'
          }
        }
      }
    }
    // Secondary gentle north-south avenue passing through plaza
    for (let z = 3; z < H - 3; z++) {
      const lx = plazaX + Math.sin((z / H) * Math.PI * 2) * 1.8
      for (let x = Math.floor(lx - 1.3); x <= Math.ceil(lx + 1.3); x++) {
        if (!inBounds(x, z)) continue
        if (Math.abs(x + 0.5 - lx) <= 1.1 && cells[idx(x, z)] === 'grass') {
          cells[idx(x, z)] = 'road'
        }
      }
    }
  }

  // West bank village lane curving north & south from bridge approach
  const westLaneX = Math.max(8, Math.round(bridgeCenterX - 11.5))
  if (hasBridge) {
    for (let z = 4; z < H - 4; z++) {
      const lx = westLaneX + Math.sin((z / H) * Math.PI * 1.8) * 1.5
      for (let x = Math.floor(lx - 1.2); x <= Math.ceil(lx + 1.2); x++) {
        if (!inBounds(x, z)) continue
        if (Math.abs(x + 0.5 - lx) <= 1.05 && cells[idx(x, z)] === 'grass') {
          cells[idx(x, z)] = 'road'
        }
      }
    }
  }

  // 4. Expanded Scenic Building Anchors (8-9 richly spaced buildings per 72x48 town!)
  const desiredSlots: Array<{ cx: number; cz: number }> =
    topology === 'island_ring'
      ? [
          { cx: plazaX, cz: plazaZ - 8.2 },
          { cx: plazaX - 11.5, cz: plazaZ - 5.8 },
          { cx: plazaX + 11.5, cz: plazaZ - 5.6 },
          { cx: plazaX - 13.2, cz: plazaZ + 2.8 },
          { cx: plazaX + 13.2, cz: plazaZ + 2.8 },
          { cx: plazaX - 8.4, cz: plazaZ + 9.2 },
          { cx: plazaX + 8.4, cz: plazaZ + 9.0 },
          { cx: plazaX, cz: plazaZ + 11.5 },
        ]
      : topology === 'snow_hollow' || topology === 'ring_town'
        ? [
            { cx: plazaX, cz: plazaZ - 9.2 },
            { cx: plazaX - 13.0, cz: plazaZ - 7.5 },
            { cx: plazaX + 13.0, cz: plazaZ - 7.5 },
            { cx: plazaX - 15.8, cz: plazaZ + 0.8 },
            { cx: plazaX + 15.8, cz: plazaZ + 0.8 },
            { cx: plazaX - 12.6, cz: plazaZ + 9.4 },
            { cx: plazaX + 12.6, cz: plazaZ + 9.4 },
            { cx: plazaX, cz: plazaZ + 11.2 },
            { cx: plazaX - 24.0, cz: plazaZ - 2.0 },
          ]
        : [
            { cx: Math.min(W - 8, plazaX - 6.8), cz: Math.max(6.5, plazaZ - 10.2) },
            { cx: Math.min(W - 8, plazaX + 8.2), cz: Math.max(6.5, plazaZ - 10.0) },
            { cx: Math.min(W - 7, plazaX + 12.4), cz: plazaZ - 0.4 },
            { cx: Math.min(W - 8, plazaX + 8.5), cz: Math.min(H - 6.5, plazaZ + 10.2) },
            { cx: Math.min(W - 8, plazaX - 6.2), cz: Math.min(H - 6.5, plazaZ + 10.4) },
            { cx: Math.max(7.5, westLaneX - 2.2), cz: Math.max(6.5, bridgeZ - 10.2) },
            { cx: Math.max(7.5, westLaneX + 2.2), cz: Math.min(H - 6.5, bridgeZ + 9.8) },
            { cx: Math.max(7.5, westLaneX - 6.0), cz: Math.max(7.0, bridgeZ + 1.2) },
            { cx: Math.min(W - 7, plazaX + 18.5), cz: Math.max(7.5, plazaZ - 7.8) },
          ]

  const buildings: PlacedBuilding[] = []
  const bps = skin.blueprints
  for (let i = 0; i < desiredSlots.length; i++) {
    const bp = bps[i % bps.length]
    const slot = desiredSlots[i]
    // Small deterministic organic nudge so every seed feels alive yet cleanly structured
    let cx = slot.cx + (rng() - 0.5) * 1.4
    let cz = slot.cz + (rng() - 0.5) * 1.1
    const hw = bp.widthTiles / 2
    const hd = bp.depthTiles / 2
    cx = Math.max(hw + 2.2, Math.min(W - hw - 2.2, cx))
    cz = Math.max(hd + 2.2, Math.min(H - hd - 3.2, cz))

    // Ensure building never touches river/ocean water
    if (hasBridge) {
      const rivX = riverCenterX[Math.max(0, Math.min(H - 1, Math.round(cz)))]
      const rivHalf = riverHalfW[Math.max(0, Math.min(H - 1, Math.round(cz)))]
      if (cx > rivX && cx - hw < rivX + rivHalf + 1.6) {
        cx = rivX + rivHalf + hw + 1.8
      } else if (cx <= rivX && cx + hw > rivX - rivHalf - 1.6) {
        cx = Math.max(hw + 1.8, rivX - rivHalf - hw - 1.8)
      }
    } else {
      const gxC = Math.max(1, Math.min(W - 2, Math.round(cx)))
      const gzC = Math.max(1, Math.min(H - 2, Math.round(cz)))
      if (cells[idx(gxC, gzC)] === 'water') continue
    }

    // Avoid overlap with already placed buildings
    let overlap = false
    for (const prev of buildings) {
      if (
        Math.abs(cx - prev.cx) < hw + prev.blueprint.widthTiles / 2 + 1.6 &&
        Math.abs(cz - prev.cz) < hd + prev.blueprint.depthTiles / 2 + 1.8
      ) {
        overlap = true
        break
      }
    }
    if (overlap) continue

    // Stamp courtyard apron around & in front of building + building footprint
    for (let z = Math.floor(cz - hd - 1); z <= Math.ceil(cz + hd + 1.6); z++) {
      for (let x = Math.floor(cx - hw - 1); x <= Math.ceil(cx + hw + 1); x++) {
        if (!inBounds(x, z)) continue
        const cur = cells[idx(x, z)]
        if (cur === 'grass') {
          cells[idx(x, z)] = 'courtyard'
        }
      }
    }
    for (let z = Math.floor(cz - hd + 0.15); z <= Math.floor(cz + hd - 0.15); z++) {
      for (let x = Math.floor(cx - hw + 0.15); x <= Math.floor(cx + hw - 0.15); x++) {
        if (!inBounds(x, z)) continue
        cells[idx(x, z)] = 'building'
      }
    }

    // Connect front doorway cleanly to nearest road/plaza
    const doorX = Math.round(cx)
    const doorZ = Math.min(H - 2, Math.ceil(cz + hd + 0.6))
    let curX = doorX
    let curZ = doorZ
    for (let step = 0; step < 26; step++) {
      if (inBounds(curX, curZ)) {
        const c = cells[idx(curX, curZ)]
        if (c === 'road' || c === 'plaza' || c === 'bridge') break
        if (c === 'grass' || c === 'courtyard') {
          cells[idx(curX, curZ)] = 'road'
          if (inBounds(curX - 1, curZ) && cells[idx(curX - 1, curZ)] === 'grass') {
            cells[idx(curX - 1, curZ)] = 'road'
          }
        }
      }
      const targetZ = Math.round(roadZAt(curX))
      if (curZ !== targetZ) {
        curZ += targetZ > curZ ? 1 : -1
      } else if (curX !== plazaX) {
        curX += plazaX > curX ? 1 : -1
      } else {
        break
      }
    }

    const locId = bp.defaultLocationId
    buildings.push({
      id: `bldg-${i + 1}-${bp.id}`,
      locationId: locId,
      name: locationNames?.[locId] || bp.kind,
      blueprint: bp,
      cx,
      cz,
      doorX,
      doorZ,
      indoorSeats: [
        { x: cx - Math.min(1.1, hw * 0.42), z: cz + 0.35 },
        { x: cx + Math.min(1.1, hw * 0.42), z: cz + 0.35 },
      ],
    })
  }

  // 4B. Append any player-constructed custom 3D buildings placed in-world (all 12 archetypes!)
  for (const cb of extraCustomBuildings ?? []) {
    const bp = resolveCustomBuildingBlueprint(cb.kind, skin)
    const rotDeg = ((cb.rotY || 0) % 360 + 360) % 360
    const swapped = rotDeg === 90 || rotDeg === 270
    const hw = (swapped ? bp.depthTiles : bp.widthTiles) / 2
    const hd = (swapped ? bp.widthTiles : bp.depthTiles) / 2
    const cx = Math.max(hw + 1.5, Math.min(W - hw - 1.5, cb.cx))
    const cz = Math.max(hd + 1.5, Math.min(H - hd - 2.0, cb.cz))
    for (let z = Math.floor(cz - hd - 0.8); z <= Math.ceil(cz + hd + 1.0); z++) {
      for (let x = Math.floor(cx - hw - 0.8); x <= Math.ceil(cx + hw + 0.8); x++) {
        if (inBounds(x, z) && cells[idx(x, z)] === 'grass') cells[idx(x, z)] = 'courtyard'
      }
    }
    for (let z = Math.floor(cz - hd + 0.15); z <= Math.floor(cz + hd - 0.15); z++) {
      for (let x = Math.floor(cx - hw + 0.15); x <= Math.floor(cx + hw - 0.15); x++) {
        if (inBounds(x, z)) cells[idx(x, z)] = 'building'
      }
    }
    const doorX = Math.round(cx)
    const doorZ = Math.min(H - 2, Math.ceil(cz + hd + 0.6))
    buildings.push({
      id: cb.id,
      locationId: cb.id,
      name: cb.name || bp.kind,
      blueprint: bp,
      cx,
      cz,
      rotY: rotDeg,
      doorX,
      doorZ,
      indoorSeats: [
        { x: cx - Math.min(1.0, hw * 0.4), z: cz + 0.35 },
        { x: cx + Math.min(1.0, hw * 0.4), z: cz + 0.35 },
      ],
    })
  }

  // 5. Scenic Riverside / Coastal Dock Pier
  const dockZ = hasBridge ? Math.min(H - 5, bridgeZ + 6) : Math.min(H - 4, plazaZ + 9)
  const dockX = hasBridge
    ? riverCenterX[dockZ] - riverHalfW[dockZ] - 0.2
    : Math.max(5, plazaX - 2)

  // 6. Warm Streetlamps along Plaza, Bridge approaches & Outer Lanes
  const lamps: PlacedLamp[] = [
    ...(hasBridge
      ? [
          { x: bridgeCenterX - bridgeWidth / 2 - 0.6, z: bridgeZ - 1.8 },
          { x: bridgeCenterX + bridgeWidth / 2 + 0.6, z: bridgeZ - 1.8 },
          { x: westLaneX - 1.6, z: bridgeZ + 3.2 },
          { x: westLaneX - 1.6, z: bridgeZ - 5.6 },
        ]
      : [
          { x: plazaX - 11.2, z: plazaZ - 1.8 },
          { x: plazaX + 11.2, z: plazaZ - 1.8 },
        ]),
    { x: plazaX - 5.2, z: plazaZ - 3.4 },
    { x: plazaX + 5.2, z: plazaZ - 3.4 },
    { x: plazaX - 5.2, z: plazaZ + 3.6 },
    { x: plazaX + 5.2, z: plazaZ + 3.6 },
    { x: plazaX + 0.2, z: Math.max(5, plazaZ - 8.5) },
    { x: plazaX + 0.2, z: Math.min(H - 5, plazaZ + 8.5) },
  ]

  // 7. Framing Trees / Bamboo Groves on outer grass margins & riverbanks (never on roads/buildings!)
  const foliage: PlacedFoliage[] = []
  for (let attempt = 0; attempt < 520 && foliage.length < 105; attempt++) {
    const fx = 1.2 + rng() * (W - 2.4)
    const fz = 1.2 + rng() * (H - 2.4)
    const gx = Math.floor(fx)
    const gz = Math.floor(fz)
    if (!inBounds(gx, gz) || cells[idx(gx, gz)] !== 'grass') continue
    // Keep 1-tile clearance from roads/buildings/water
    let clear = true
    for (let dz = -1; dz <= 1 && clear; dz++) {
      for (let dx = -1; dx <= 1; dx++) {
        if (!inBounds(gx + dx, gz + dz)) continue
        const c = cells[idx(gx + dx, gz + dz)]
        if (c !== 'grass' && c !== 'water') {
          clear = false
          break
        }
      }
    }
    if (!clear) continue
    if (foliage.some((f) => Math.hypot(f.x - fx, f.z - fz) < 2.2)) continue
    foliage.push({
      x: fx,
      z: fz,
      scale: 0.82 + rng() * 0.45,
      variant: Math.floor(rng() * 3),
    })
  }

  // 8. Build exact walkable grid (roads, plaza, bridges, courtyards, plus building interiors via front doors!)
  const walkable = new Uint8Array(W * H)
  for (let z = 0; z < H; z++) {
    for (let x = 0; x < W; x++) {
      const c = cells[idx(x, z)]
      walkable[idx(x, z)] = c === 'water' || c === 'building' ? 0 : 1
    }
  }
  // Open front doorway corridor & interior floor seats so residents truly walk into buildings for TRPG scenes!
  for (const b of buildings) {
    const minIx = Math.ceil(b.cx - b.blueprint.widthTiles / 2 + 0.7)
    const maxIx = Math.floor(b.cx + b.blueprint.widthTiles / 2 - 0.7)
    const minIz = Math.ceil(b.cz - b.blueprint.depthTiles / 2 + 0.7)
    const maxIz = Math.floor(b.cz + b.blueprint.depthTiles / 2 + 0.6)
    for (let z = minIz; z <= maxIz; z++) {
      for (let x = minIx; x <= maxIx; x++) {
        if (inBounds(x, z)) walkable[idx(x, z)] = 1
      }
    }
    // Ensure front entrance threshold connects interior cleanly to outdoor path
    for (let z = Math.floor(b.cz); z <= b.doorZ + 1; z++) {
      for (let dx = -1; dx <= 1; dx++) {
        const tx = Math.round(b.cx) + dx
        if (inBounds(tx, z) && cells[idx(tx, z)] !== 'water') {
          walkable[idx(tx, z)] = 1
        }
      }
    }
  }
  // Mark tree trunks and central plaza fountain as non-walkable so NPCs never clip through them
  for (const f of foliage) {
    const gx = Math.floor(f.x)
    const gz = Math.floor(f.z)
    if (inBounds(gx, gz)) walkable[idx(gx, gz)] = 0
  }
  for (let dz = -1; dz <= 1; dz++) {
    for (let dx = -1; dx <= 1; dx++) {
      const fx = Math.round(plazaX) + dx
      const fz = Math.round(plazaZ) + dz
      if (inBounds(fx, fz)) walkable[idx(fx, fz)] = 0
    }
  }

  return {
    width: W,
    height: H,
    topology,
    hasOceanPerimeter,
    hasBridge,
    cells,
    walkable,
    riverCenterX,
    riverHalfW,
    plazaCenter: { x: plazaX, z: plazaZ },
    buildings,
    bridge: {
      cx: bridgeCenterX,
      cz: bridgeZ,
      width: bridgeWidth,
      depth: 3.0,
    },
    dock: {
      x: dockX,
      z: dockZ,
      side: 'left',
    },
    lamps,
    foliage,
  }
}

/** Fast A* pathfinder on HD-2D tile grid (prefers roads/plaza with lower cost so NPCs walk naturally on streets!) */
export function findHd2dPath(
  layout: Hd2dTownLayout,
  startX: number,
  startZ: number,
  goalX: number,
  goalZ: number,
): Array<{ x: number; z: number }> {
  const W = layout.width
  const H = layout.height
  const clampX = (v: number) => Math.max(1, Math.min(W - 2, Math.round(v)))
  const clampZ = (v: number) => Math.max(1, Math.min(H - 2, Math.round(v)))

  let sx = clampX(startX)
  let sz = clampZ(startZ)
  let gx = clampX(goalX)
  let gz = clampZ(goalZ)

  const nearestWalkable = (tx: number, tz: number): [number, number] => {
    if (layout.walkable[tz * W + tx] === 1) return [tx, tz]
    for (let r = 1; r <= 6; r++) {
      for (let dz = -r; dz <= r; dz++) {
        for (let dx = -r; dx <= r; dx++) {
          const nx = tx + dx
          const nz = tz + dz
          if (nx >= 1 && nx < W - 1 && nz >= 1 && nz < H - 1 && layout.walkable[nz * W + nx] === 1) {
            return [nx, nz]
          }
        }
      }
    }
    return [tx, tz]
  }

  ;[sx, sz] = nearestWalkable(sx, sz)
  ;[gx, gz] = nearestWalkable(gx, gz)
  if (sx === gx && sz === gz) return [{ x: gx + 0.5, z: gz + 0.5 }]

  const startKey = sz * W + sx
  const goalKey = gz * W + gx
  const gScore = new Float32Array(W * H).fill(1e9)
  const cameFrom = new Int32Array(W * H).fill(-1)
  const closed = new Uint8Array(W * H)

  const openKeys: number[] = [startKey]
  const openF: number[] = [Math.hypot(gx - sx, gz - sz)]
  gScore[startKey] = 0

  const heapPush = (key: number, f: number) => {
    let i = openKeys.length
    openKeys.push(key)
    openF.push(f)
    while (i > 0) {
      const p = (i - 1) >> 1
      if (openF[p] <= f) break
      openKeys[i] = openKeys[p]
      openF[i] = openF[p]
      i = p
    }
    openKeys[i] = key
    openF[i] = f
  }

  const heapPop = (): number => {
    const topKey = openKeys[0]
    const lastKey = openKeys.pop()!
    const lastF = openF.pop()!
    const len = openKeys.length
    if (len > 0) {
      let i = 0
      while (true) {
        const l = (i << 1) + 1
        const r = l + 1
        let smallest = i
        if (l < len && openF[l] < lastF) smallest = l
        if (r < len && openF[r] < (smallest === i ? lastF : openF[l])) smallest = r
        if (smallest === i) break
        openKeys[i] = openKeys[smallest]
        openF[i] = openF[smallest]
        i = smallest
      }
      openKeys[i] = lastKey
      openF[i] = lastF
    }
    return topKey
  }

  const dirs = [
    [1, 0, 1],
    [-1, 0, 1],
    [0, 1, 1],
    [0, -1, 1],
    [1, 1, 1.414],
    [-1, 1, 1.414],
    [1, -1, 1.414],
    [-1, -1, 1.414],
  ] as const

  let iterations = 0
  while (openKeys.length > 0 && iterations++ < 2600) {
    const curKey = heapPop()
    if (curKey === goalKey) break
    if (closed[curKey]) continue
    closed[curKey] = 1

    const cx = curKey % W
    const cz = (curKey - cx) / W
    for (const [dx, dz, stepDist] of dirs) {
      const nx = cx + dx
      const nz = cz + dz
      if (nx < 1 || nx >= W - 1 || nz < 1 || nz >= H - 1) continue
      const nk = nz * W + nx
      if (closed[nk] || layout.walkable[nk] === 0) continue
      // Prevent corner cutting across blocked tiles
      if (dx !== 0 && dz !== 0) {
        if (layout.walkable[cz * W + nx] === 0 || layout.walkable[nz * W + cx] === 0) continue
      }
      const cell = layout.cells[nk]
      const terrainWeight = cell === 'road' || cell === 'plaza' || cell === 'bridge' ? 0.72 : cell === 'courtyard' ? 0.85 : 1.35
      const tentativeG = gScore[curKey] + stepDist * terrainWeight
      if (tentativeG < gScore[nk]) {
        cameFrom[nk] = curKey
        gScore[nk] = tentativeG
        heapPush(nk, tentativeG + Math.hypot(gx - nx, gz - nz) * 0.72)
      }
    }
  }

  if (cameFrom[goalKey] === -1) return [{ x: gx + 0.5, z: gz + 0.5 }]

  const raw: Array<{ x: number; z: number }> = []
  let k = goalKey
  while (k !== -1 && k !== startKey) {
    const x = k % W
    const z = (k - x) / W
    raw.push({ x: x + 0.5, z: z + 0.5 })
    k = cameFrom[k]
  }
  raw.reverse()
  return raw
}

/** Validate whether a 3D world tile is open & safe for placing a world prop (no water, walls, or doorways). */
export function isHd2dPropTileValid(layout: Hd2dTownLayout, wx: number, wz: number): boolean {
  const gx = Math.floor(wx)
  const gz = Math.floor(wz)
  if (gx < 1 || gx >= layout.width - 1 || gz < 1 || gz >= layout.height - 1) return false
  const cell = layout.cells[gz * layout.width + gx]
  if (cell === 'water' || cell === 'building' || cell === 'bridge') return false
  if (layout.walkable[gz * layout.width + gx] === 0) return false
  // Keep building front doorways clear so NPCs never get trapped indoors
  for (const b of layout.buildings) {
    if (Math.hypot(wx - b.doorX, wz - b.doorZ) < 1.35) return false
  }
  return true
}

/** Validate whether a 5x4 tile building construction lot is clear of water, roads & existing buildings. */
export function isHd2dBuildingLotValid(layout: Hd2dTownLayout, cx: number, cz: number): boolean {
  const hw = 2.6
  const hd = 2.2
  if (cx < hw + 1.5 || cx > layout.width - hw - 1.5 || cz < hd + 1.5 || cz > layout.height - hd - 2.2) {
    return false
  }
  for (let z = Math.floor(cz - hd); z <= Math.ceil(cz + hd); z++) {
    for (let x = Math.floor(cx - hw); x <= Math.ceil(cx + hw); x++) {
      const c = layout.cells[z * layout.width + x]
      if (c === 'water' || c === 'building' || c === 'bridge' || c === 'plaza') return false
    }
  }
  for (const b of layout.buildings) {
    if (
      Math.abs(cx - b.cx) < hw + b.blueprint.widthTiles / 2 + 0.8 &&
      Math.abs(cz - b.cz) < hd + b.blueprint.depthTiles / 2 + 0.8
    ) {
      return false
    }
  }
  return true
}
