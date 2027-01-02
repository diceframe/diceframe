import { loadedSkin } from './splatAssets'
import { paintSplat } from './splatCanvas'
import {
  drawOrganicBlob,
  paintBoulder,
  paintGrassTuft,
  paintSpeckleNoise,
  paintStoneFlagstones,
  paintTreeCanopy,
  paintWindingPath,
} from './proceduralMapProps'
import {
  buildProceduralMapCacheKey,
  extractProceduralMapSpec,
  mulberry32,
  THEME_PALETTES,
  type ProceduralLightSource,
  type ProceduralMapSpec,
  type ProceduralMapTheme,
  type ProceduralWallSegment,
} from './proceduralMapSpec'
import {
  paintBrazier,
  paintDifficultCells,
  paintWallSegment,
  paintWaterCells,
} from './proceduralMapTextures'

export { prepareSkin } from './splatAssets'
export { buildProceduralMapCacheKey, extractProceduralMapSpec, mulberry32 }
export type {
  ProceduralLightSource,
  ProceduralMapSpec,
  ProceduralMapTheme,
  ProceduralWallSegment,
}

const CACHE_MAX_ENTRIES = 16
const DEFAULT_CELL_DRAW_PX = 48
const MAX_CANVAS_SIDE = 1600
const mapUrlCache = new Map<string, string>()

export function clearProceduralMapCache(): void {
  mapUrlCache.clear()
}

function setCacheEntry(key: string, url: string): void {
  if (mapUrlCache.has(key)) mapUrlCache.delete(key)
  mapUrlCache.set(key, url)
  while (mapUrlCache.size > CACHE_MAX_ENTRIES) {
    const oldest = mapUrlCache.keys().next().value
    if (oldest === undefined) break
    mapUrlCache.delete(oldest)
  }
}

function findWallClusterCenters(
  walls: ReadonlyArray<ProceduralWallSegment>,
  spec: ProceduralMapSpec,
  scaleX: number,
  scaleY: number,
  cellPx: number,
): Array<{ x: number; y: number }> {
  const margin = spec.gridSize * 0.6
  const buckets = new Set<string>()
  const centers: Array<{ x: number; y: number }> = []
  for (const w of walls) {
    if (w.kind !== 'solid') continue
    const minX = Math.min(w.x0, w.x1)
    const maxX = Math.max(w.x0, w.x1)
    const minY = Math.min(w.y0, w.y1)
    const maxY = Math.max(w.y0, w.y1)
    const onBorder =
      (maxX <= spec.offsetX + spec.gridSize + margin && minX >= spec.offsetX - margin && maxY - minY > spec.gridSize * 2)
      || (minX >= spec.offsetX + spec.width - spec.gridSize - margin && maxY - minY > spec.gridSize * 2)
      || (maxY <= spec.offsetY + spec.gridSize + margin && minY >= spec.offsetY - margin && maxX - minX > spec.gridSize * 2)
      || (minY >= spec.offsetY + spec.height - spec.gridSize - margin && maxX - minX > spec.gridSize * 2)
    if (onBorder) continue
    const len = Math.hypot(w.x1 - w.x0, w.y1 - w.y0)
    const steps = Math.max(1, Math.round(len / spec.gridSize))
    for (let i = 0; i <= steps; i++) {
      const t = i / steps
      const wx = (w.x0 + (w.x1 - w.x0) * t - spec.offsetX) * scaleX
      const wy = (w.y0 + (w.y1 - w.y0) * t - spec.offsetY) * scaleY
      const key = `${Math.round(wx / (cellPx * 0.9))}:${Math.round(wy / (cellPx * 0.9))}`
      if (buckets.has(key)) continue
      buckets.add(key)
      centers.push({ x: wx, y: wy })
    }
  }
  return centers
}

function paintCaveRockFill(
  ctx: CanvasRenderingContext2D,
  spec: ProceduralMapSpec,
  drawW: number,
  drawH: number,
  cellPx: number,
  rng: () => number,
): void {
  ctx.save()
  ctx.fillStyle = '#201c18'
  ctx.fillRect(0, 0, drawW, cellPx * 0.92)
  ctx.fillRect(0, drawH - cellPx * 0.92, drawW, cellPx * 0.92)
  ctx.fillRect(0, 0, cellPx * 0.92, drawH)
  ctx.fillRect(drawW - cellPx * 0.92, 0, cellPx * 0.92, drawH)

  const count = Math.round((spec.cols + spec.rows) * 1.4)
  for (let i = 0; i < count; i++) {
    const edge = i % 4
    let rx: number
    let ry: number
    if (edge === 0) {
      rx = rng() * drawW
      ry = cellPx * (0.2 + rng() * 0.72)
    } else if (edge === 1) {
      rx = rng() * drawW
      ry = drawH - cellPx * (0.2 + rng() * 0.72)
    } else if (edge === 2) {
      rx = cellPx * (0.2 + rng() * 0.72)
      ry = rng() * drawH
    } else {
      rx = drawW - cellPx * (0.2 + rng() * 0.72)
      ry = rng() * drawH
    }
    drawOrganicBlob(ctx, rx, ry, cellPx * (0.45 + rng() * 0.35), cellPx * (0.38 + rng() * 0.3), rng, 8, 0.26)
    ctx.fillStyle = rng() < 0.5 ? '#26211d' : '#1b1815'
    ctx.fill()
  }
  ctx.restore()
}

function paintScatterDetails(
  ctx: CanvasRenderingContext2D,
  spec: ProceduralMapSpec,
  drawW: number,
  drawH: number,
  cellPx: number,
  rng: () => number,
): void {
  const palette = THEME_PALETTES[spec.theme]
  if (spec.theme === 'cave') {
    const cracks = Math.round(spec.cols * spec.rows * 0.08)
    ctx.save()
    ctx.strokeStyle = 'rgba(18, 14, 12, 0.36)'
    ctx.lineWidth = 1.2
    for (let i = 0; i < cracks; i++) {
      let x = cellPx + rng() * (drawW - cellPx * 2)
      let y = cellPx + rng() * (drawH - cellPx * 2)
      ctx.beginPath()
      ctx.moveTo(x, y)
      for (let s = 0; s < 3; s++) {
        x += (rng() - 0.5) * cellPx * 0.7
        y += (rng() - 0.5) * cellPx * 0.7
        ctx.lineTo(x, y)
      }
      ctx.stroke()
    }
    ctx.restore()
    const mossCount = Math.round(spec.cols * 0.7)
    for (let i = 0; i < mossCount; i++) {
      drawOrganicBlob(ctx, cellPx + rng() * (drawW - cellPx * 2), cellPx + rng() * (drawH - cellPx * 2), cellPx * 0.42, cellPx * 0.36, rng, 8, 0.3)
      ctx.fillStyle = 'rgba(72, 88, 52, 0.26)'
      ctx.fill()
    }
    return
  }
  if (spec.theme === 'interior') return

  const grassCount = Math.round(spec.cols * spec.rows * (spec.theme === 'forest' ? 0.22 : 0.14))
  for (let i = 0; i < grassCount; i++) {
    paintGrassTuft(
      ctx,
      cellPx * 0.6 + rng() * (drawW - cellPx * 1.2),
      cellPx * 0.6 + rng() * (drawH - cellPx * 1.2),
      cellPx * (0.2 + rng() * 0.14),
      palette,
      rng,
    )
  }

  if (spec.theme === 'forest') {
    const leafColors = ['rgba(158, 108, 56, 0.48)', 'rgba(130, 86, 44, 0.42)', 'rgba(182, 134, 62, 0.38)']
    const leaves = Math.round(spec.cols * spec.rows * 0.2)
    for (let i = 0; i < leaves; i++) {
      ctx.fillStyle = leafColors[Math.floor(rng() * leafColors.length)]
      ctx.beginPath()
      ctx.ellipse(rng() * drawW, rng() * drawH, 2.2 + rng() * 2, 1.2 + rng() * 1.2, rng() * Math.PI, 0, Math.PI * 2)
      ctx.fill()
    }
  }
}

function paintNightOverlay(
  ctx: CanvasRenderingContext2D,
  spec: ProceduralMapSpec,
  drawW: number,
  drawH: number,
  scaleX: number,
  scaleY: number,
): void {
  if (!spec.night) return
  ctx.save()
  ctx.fillStyle = 'rgba(16, 26, 52, 0.42)'
  ctx.fillRect(0, 0, drawW, drawH)

  ctx.globalCompositeOperation = 'lighter'
  for (const light of spec.lights) {
    const lx = (light.x - spec.offsetX) * scaleX
    const ly = (light.y - spec.offsetY) * scaleY
    const r = Math.max(drawW, drawH) * 0.22
    const g = ctx.createRadialGradient(lx, ly, r * 0.05, lx, ly, r)
    g.addColorStop(0, 'rgba(255, 186, 98, 0.34)')
    g.addColorStop(0.5, 'rgba(255, 148, 62, 0.14)')
    g.addColorStop(1, 'rgba(0, 0, 0, 0)')
    ctx.fillStyle = g
    ctx.beginPath()
    ctx.arc(lx, ly, r, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
}

function renderProceduralMapCanvas(canvas: HTMLCanvasElement, spec: ProceduralMapSpec): boolean {
  const ctx = canvas.getContext?.('2d')
  if (!ctx) return false

  const rawW = spec.cols * DEFAULT_CELL_DRAW_PX
  const rawH = spec.rows * DEFAULT_CELL_DRAW_PX
  const fit = Math.min(1, MAX_CANVAS_SIDE / Math.max(rawW, rawH))
  const drawW = Math.max(64, Math.round(rawW * fit))
  const drawH = Math.max(64, Math.round(rawH * fit))
  canvas.width = drawW
  canvas.height = drawH

  const scaleX = drawW / spec.width
  const scaleY = drawH / spec.height
  const cellPx = drawW / spec.cols
  const palette = THEME_PALETTES[spec.theme]
  const rng = mulberry32(spec.seed ^ 0x9e3779b9)

  const baseGrad = ctx.createLinearGradient(0, 0, drawW, drawH)
  baseGrad.addColorStop(0, palette.baseA)
  baseGrad.addColorStop(1, palette.baseB)
  ctx.fillStyle = baseGrad
  ctx.fillRect(0, 0, drawW, drawH)

  if (spec.theme === 'interior') {
    paintStoneFlagstones(ctx, drawW, drawH, cellPx, rng)
  } else {
    const patchCount = Math.round(spec.cols * spec.rows * 0.16)
    for (let i = 0; i < patchCount; i++) {
      const pr = cellPx * (1.1 + rng() * 2.1)
      drawOrganicBlob(ctx, rng() * drawW, rng() * drawH, pr, pr * (0.65 + rng() * 0.45), rng, 10, 0.28)
      ctx.fillStyle = rng() < 0.55 ? palette.patchA : palette.patchB
      ctx.globalAlpha = spec.theme === 'riverside' || spec.theme === 'field' ? 0.34 : 0.42
      ctx.fill()
    }
    ctx.globalAlpha = 1
  }

  if (spec.theme === 'forest' || spec.theme === 'field') {
    paintWindingPath(ctx, drawW, drawH, cellPx, palette.pathColor, rng)
  }
  paintSpeckleNoise(ctx, drawW, drawH, palette, rng)
  paintWaterCells(ctx, spec.deepWaterCells, cellPx, palette, spec.theme, rng)
  paintDifficultCells(ctx, spec.difficultCells, cellPx, palette, spec.theme, rng)
  if (spec.theme === 'cave') paintCaveRockFill(ctx, spec, drawW, drawH, cellPx, rng)
  paintScatterDetails(ctx, spec, drawW, drawH, cellPx, rng)

  for (const seg of spec.walls) {
    paintWallSegment(
      ctx,
      {
        ...seg,
        x0: seg.x0 - spec.offsetX,
        y0: seg.y0 - spec.offsetY,
        x1: seg.x1 - spec.offsetX,
        y1: seg.y1 - spec.offsetY,
      },
      scaleX,
      scaleY,
      cellPx,
      palette,
    )
  }

  if (spec.theme !== 'interior') {
    for (const pt of findWallClusterCenters(spec.walls, spec, scaleX, scaleY, cellPx)) {
      if (spec.theme === 'forest') paintTreeCanopy(ctx, pt.x, pt.y, cellPx * (0.48 + rng() * 0.2), rng)
      else if (rng() < 0.52) paintBoulder(ctx, pt.x, pt.y, cellPx * (0.24 + rng() * 0.14), palette, rng)
    }
  }

  ctx.save()
  ctx.strokeStyle = palette.gridLine
  ctx.lineWidth = 1
  ctx.beginPath()
  for (let c = 1; c < spec.cols; c++) {
    const x = Math.round(c * cellPx) + 0.5
    ctx.moveTo(x, 0)
    ctx.lineTo(x, drawH)
  }
  for (let r = 1; r < spec.rows; r++) {
    const y = Math.round(r * cellPx) + 0.5
    ctx.moveTo(0, y)
    ctx.lineTo(drawW, y)
  }
  ctx.stroke()
  ctx.restore()

  for (const light of spec.lights) {
    paintBrazier(ctx, (light.x - spec.offsetX) * scaleX, (light.y - spec.offsetY) * scaleY, cellPx)
  }
  paintNightOverlay(ctx, spec, drawW, drawH, scaleX, scaleY)

  const vig = ctx.createRadialGradient(
    drawW * 0.5, drawH * 0.5, Math.min(drawW, drawH) * 0.34,
    drawW * 0.5, drawH * 0.5, Math.max(drawW, drawH) * 0.72,
  )
  vig.addColorStop(0, 'rgba(0, 0, 0, 0)')
  vig.addColorStop(1, 'rgba(12, 10, 8, 0.32)')
  ctx.fillStyle = vig
  ctx.fillRect(0, 0, drawW, drawH)
  return true
}

/**
 * Render a deterministic hand-drawn painterly VTT battlemap data URL for a
 * procedural scene. Returns `""` when the scene is not procedural or when
 * running without a real Canvas 2D context (SSR / happy-dom).
 */
export function renderProceduralBattlemapUrl(scene: unknown, ruleId?: string): string {
  const spec = extractProceduralMapSpec(scene)
  if (!spec) return ''
  const pack = loadedSkin(spec.theme, ruleId, spec.genre)
  const cacheKey = (pack?.id ?? '') + '|' + buildProceduralMapCacheKey(spec)
  const cached = mapUrlCache.get(cacheKey)
  if (cached) {
    setCacheEntry(cacheKey, cached)
    return cached
  }
  if (typeof document === 'undefined' || typeof document.createElement !== 'function') {
    return ''
  }
  try {
    const canvas = document.createElement('canvas')
    if (pack) {
      try {
        paintSplat(canvas, spec, pack)
      } catch {
        if (!renderProceduralMapCanvas(canvas, spec)) return ''
      }
    } else if (!renderProceduralMapCanvas(canvas, spec)) return ''
    if (typeof canvas.toDataURL !== 'function') return ''
    let url = ''
    try {
      url = canvas.toDataURL('image/webp', 0.88)
    } catch {
      url = ''
    }
    if (!url || !url.startsWith('data:image/')) {
      url = canvas.toDataURL('image/png')
    }
    if (!url) return ''
    setCacheEntry(cacheKey, url)
    return url
  } catch {
    return ''
  }
}
