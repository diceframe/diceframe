/**
 * Tiled (.tmj) MapManager ported from MIT WorldX (YGYOOO/WorldX).
 * Parses 8px (344x192) collision grids, enterable interior regions,
 * and interactive map objects directly from Tiled JSON.
 */

import { buildWalkableGrid, getWorldMapConfig, NAV_CELL, NAV_COLS, NAV_ROWS } from './worldMaps'

export interface LocationRect {
  id: string
  name: string
  x: number
  y: number
  width: number
  height: number
  synthetic?: boolean
}

export interface InteractiveObjectRect {
  objectId: string
  name: string
  x: number
  y: number
  width: number
  height: number
}

interface TiledLayerProp {
  name?: string
  value?: unknown
}

interface TiledObject {
  name?: string
  x?: number
  y?: number
  width?: number
  height?: number
  properties?: TiledLayerProp[]
}

interface TiledLayer {
  type?: string
  name?: string
  data?: number[]
  objects?: TiledObject[]
}

export interface TiledMapJson {
  width: number
  height: number
  tilewidth?: number
  layers?: TiledLayer[]
}

export class MapManager {
  /** 0 = walkable, 1 = blocked (flat row-major Uint8Array for fast A*) */
  collision!: Uint8Array
  /** Precomputed wall-adjacency repulsion penalty (EDGE_COST = 3) */
  edgePenalty!: Uint8Array
  gridWidth = 0
  gridHeight = 0
  tileSize = 8
  pixelWidth = 2752
  pixelHeight = 1536

  locations = new Map<string, LocationRect>()
  interactiveObjects = new Map<string, InteractiveObjectRect>()

  loadFromTiledJSON(json: TiledMapJson): void {
    this.tileSize = Number(json.tilewidth || 8)
    this.gridWidth = Number(json.width || 344)
    this.gridHeight = Number(json.height || 192)
    this.pixelWidth = this.gridWidth * this.tileSize
    this.pixelHeight = this.gridHeight * this.tileSize
    this.collision = new Uint8Array(this.gridWidth * this.gridHeight)
    this.locations.clear()
    this.interactiveObjects.clear()

    for (const layer of json.layers ?? []) {
      if (layer.type === 'tilelayer' && layer.name === 'collision' && Array.isArray(layer.data)) {
        const data = layer.data
        for (let i = 0; i < this.collision.length && i < data.length; i++) {
          this.collision[i] = data[i] === 0 ? 0 : 1
        }
      } else if (layer.type === 'objectgroup' && layer.name === 'regions') {
        for (const obj of layer.objects ?? []) {
          const id = String(obj.properties?.find((p) => p.name === 'id')?.value ?? '').trim()
          if (!id) continue
          this.locations.set(id, {
            id,
            name: String(obj.name || id),
            x: Number(obj.x || 0),
            y: Number(obj.y || 0),
            width: Number(obj.width || 0),
            height: Number(obj.height || 0),
          })
        }
      } else if (layer.type === 'objectgroup' && layer.name === 'interactive_objects') {
        for (const obj of layer.objects ?? []) {
          const objectId = String(obj.properties?.find((p) => p.name === 'objectId')?.value ?? '').trim()
          if (!objectId) continue
          this.interactiveObjects.set(objectId, {
            objectId,
            name: String(obj.name || objectId),
            x: Number(obj.x || 0),
            y: Number(obj.y || 0),
            width: Number(obj.width || 0),
            height: Number(obj.height || 0),
          })
        }
      }
    }

    if (!this.locations.has('main_area')) {
      this.locations.set('main_area', {
        id: 'main_area',
        name: 'Main Area',
        x: 0,
        y: 0,
        width: this.pixelWidth,
        height: this.pixelHeight,
        synthetic: true,
      })
    }

    this.buildEdgePenalties()
  }

  /** Clean fallback for legacy qingyun/mistbrook saves without a .tmj file. */
  loadLegacyTheme(themeId: string): void {
    const cfg = getWorldMapConfig(themeId)
    const legacyWalk = buildWalkableGrid(cfg)
    this.tileSize = NAV_CELL
    this.gridWidth = NAV_COLS
    this.gridHeight = NAV_ROWS
    this.pixelWidth = NAV_COLS * NAV_CELL
    this.pixelHeight = NAV_ROWS * NAV_CELL
    this.collision = new Uint8Array(NAV_COLS * NAV_ROWS)
    for (let i = 0; i < legacyWalk.length; i++) {
      this.collision[i] = legacyWalk[i] === 1 ? 0 : 1
    }
    this.locations.clear()
    this.interactiveObjects.clear()
    for (const r of cfg.regions) {
      const cx = r.cx * this.pixelWidth
      const cy = r.cy * this.pixelHeight
      const rad = r.radius * this.pixelWidth
      this.locations.set(r.id, {
        id: r.id,
        name: r.id,
        x: Math.max(0, cx - rad),
        y: Math.max(0, cy - rad * 0.7),
        width: rad * 2,
        height: rad * 1.4,
      })
    }
    this.locations.set('main_area', {
      id: 'main_area',
      name: 'Main Area',
      x: 0,
      y: 0,
      width: this.pixelWidth,
      height: this.pixelHeight,
      synthetic: true,
    })
    this.buildEdgePenalties()
  }

  private buildEdgePenalties(): void {
    this.edgePenalty = new Uint8Array(this.gridWidth * this.gridHeight)
    const EDGE_COST = 3
    for (let gy = 0; gy < this.gridHeight; gy++) {
      for (let gx = 0; gx < this.gridWidth; gx++) {
        if (!this.isWalkable(gx, gy)) continue
        if (
          !this.isWalkable(gx - 1, gy) ||
          !this.isWalkable(gx + 1, gy) ||
          !this.isWalkable(gx, gy - 1) ||
          !this.isWalkable(gx, gy + 1)
        ) {
          this.edgePenalty[gy * this.gridWidth + gx] = EDGE_COST
        }
      }
    }
  }

  pixelToGrid(px: number, py: number): { gx: number; gy: number } {
    return {
      gx: Math.max(0, Math.min(this.gridWidth - 1, Math.floor(px / this.tileSize))),
      gy: Math.max(0, Math.min(this.gridHeight - 1, Math.floor(py / this.tileSize))),
    }
  }

  gridToPixel(gx: number, gy: number): { x: number; y: number } {
    return {
      x: gx * this.tileSize + this.tileSize * 0.5,
      y: gy * this.tileSize + this.tileSize * 0.5,
    }
  }

  isWalkable(gx: number, gy: number): boolean {
    if (gx < 0 || gy < 0 || gx >= this.gridWidth || gy >= this.gridHeight) return false
    return this.collision[gy * this.gridWidth + gx] === 0
  }

  isPixelWalkable(px: number, py: number): boolean {
    const g = this.pixelToGrid(px, py)
    return this.isWalkable(g.gx, g.gy)
  }

  findNearestWalkable(gx: number, gy: number, maxRadius = 24): { gx: number; gy: number } | null {
    const c0 = Math.max(0, Math.min(this.gridWidth - 1, gx))
    const r0 = Math.max(0, Math.min(this.gridHeight - 1, gy))
    if (this.isWalkable(c0, r0)) return { gx: c0, gy: r0 }
    for (let rad = 1; rad <= maxRadius; rad++) {
      for (let dy = -rad; dy <= rad; dy++) {
        for (let dx = -rad; dx <= rad; dx++) {
          if (Math.abs(dx) !== rad && Math.abs(dy) !== rad) continue
          if (this.isWalkable(c0 + dx, r0 + dy)) return { gx: c0 + dx, gy: r0 + dy }
        }
      }
    }
    return null
  }

  getObjectInteractionPosition(objectId: string): { x: number; y: number } | null {
    const obj = this.interactiveObjects.get(objectId)
    if (!obj) return null
    const cx = obj.x + obj.width * 0.5
    const cy = obj.y + obj.height + this.tileSize * 3
    const g = this.pixelToGrid(cx, cy)
    const safe = this.findNearestWalkable(g.gx, g.gy, 20)
    return safe ? this.gridToPixel(safe.gx, safe.gy) : { x: cx, y: cy }
  }

  getRandomWalkablePointInLocation(locationId: string): { x: number; y: number } {
    const loc = this.locations.get(locationId) ?? this.locations.get('main_area')
    if (!loc) return { x: this.pixelWidth * 0.5, y: this.pixelHeight * 0.5 }
    const insetX = loc.synthetic ? this.pixelWidth * 0.08 : loc.width * 0.14
    const insetY = loc.synthetic ? this.pixelHeight * 0.12 : loc.height * 0.14
    const x0 = loc.x + insetX
    const y0 = loc.y + insetY
    const w = Math.max(this.tileSize * 2, loc.width - insetX * 2)
    const h = Math.max(this.tileSize * 2, loc.height - insetY * 2)

    const minGX = Math.max(0, Math.floor(x0 / this.tileSize))
    const minGY = Math.max(0, Math.floor(y0 / this.tileSize))
    const maxGX = Math.min(this.gridWidth - 1, Math.ceil((x0 + w) / this.tileSize))
    const maxGY = Math.min(this.gridHeight - 1, Math.ceil((y0 + h) / this.tileSize))

    // Prefer interior cells without edge penalty so characters stand comfortably away from walls
    const openCells: Array<{ gx: number; gy: number }> = []
    const fallbackCells: Array<{ gx: number; gy: number }> = []
    for (let gy = minGY; gy <= maxGY; gy += 2) {
      for (let gx = minGX; gx <= maxGX; gx += 2) {
        if (!this.isWalkable(gx, gy)) continue
        if (this.edgePenalty[gy * this.gridWidth + gx] === 0) openCells.push({ gx, gy })
        else fallbackCells.push({ gx, gy })
      }
    }
    const pool = openCells.length > 0 ? openCells : fallbackCells
    if (pool.length > 0) {
      const pick = pool[Math.floor(Math.random() * pool.length)]
      return this.gridToPixel(pick.gx, pick.gy)
    }
    const center = this.pixelToGrid(loc.x + loc.width * 0.5, loc.y + loc.height * 0.5)
    const safe = this.findNearestWalkable(center.gx, center.gy, 30)
    return safe ? this.gridToPixel(safe.gx, safe.gy) : { x: this.pixelWidth * 0.5, y: this.pixelHeight * 0.5 }
  }

  getRandomWalkablePointNear(px: number, py: number, radiusPx = 180): { x: number; y: number } | null {
    const minGX = Math.max(0, Math.floor((px - radiusPx) / this.tileSize))
    const minGY = Math.max(0, Math.floor((py - radiusPx) / this.tileSize))
    const maxGX = Math.min(this.gridWidth - 1, Math.ceil((px + radiusPx) / this.tileSize))
    const maxGY = Math.min(this.gridHeight - 1, Math.ceil((py + radiusPx) / this.tileSize))
    const pool: Array<{ gx: number; gy: number }> = []
    for (let gy = minGY; gy <= maxGY; gy += 2) {
      for (let gx = minGX; gx <= maxGX; gx += 2) {
        if (!this.isWalkable(gx, gy)) continue
        if (this.edgePenalty[gy * this.gridWidth + gx] !== 0) continue
        const p = this.gridToPixel(gx, gy)
        const d = Math.hypot(p.x - px, p.y - py)
        if (d >= 40 && d <= radiusPx) pool.push({ gx, gy })
      }
    }
    if (pool.length === 0) return null
    const pick = pool[Math.floor(Math.random() * pool.length)]
    return this.gridToPixel(pick.gx, pick.gy)
  }

  /** Pick two clean face-to-face positions comfortably spaced (~115px on 2752px maps). */
  findDialoguePairPositions(
    anchor: { x: number; y: number },
    desiredSpacingPx: number,
  ): { posA: { x: number; y: number }; posB: { x: number; y: number } } {
    const half = Math.max(36, desiredSpacingPx * 0.52)
    const offsets: Array<[number, number, number, number]> = [
      [-half, 0, half, 0],
      [-half, -12, half, -12],
      [-half, 14, half, 14],
      [0, -half * 0.85, 0, half * 0.85],
    ]
    for (const [ax, ay, bx, by] of offsets) {
      const pA = { x: anchor.x + ax, y: anchor.y + ay }
      const pB = { x: anchor.x + bx, y: anchor.y + by }
      if (this.isPixelWalkable(pA.x, pA.y) && this.isPixelWalkable(pB.x, pB.y)) {
        return { posA: pA, posB: pB }
      }
    }
    const g = this.pixelToGrid(anchor.x, anchor.y)
    const safe = this.findNearestWalkable(g.gx, g.gy, 24)
    const c = safe ? this.gridToPixel(safe.gx, safe.gy) : anchor
    return {
      posA: { x: c.x - 36, y: c.y },
      posB: { x: c.x + 36, y: c.y },
    }
  }
}
