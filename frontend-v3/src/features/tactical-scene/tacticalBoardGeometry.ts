import type { TacticalSceneProjection } from '@/api/types'

export interface BoardRect {
  x: number
  y: number
  width: number
  height: number
}

export interface BoardRuler {
  x0: number
  y0: number
  x1: number
  y1: number
}

export interface GridLine {
  x1: number
  y1: number
  x2: number
  y2: number
  major: boolean
}

export interface CoordHeaders {
  cols: Array<{ x: number; label: string }>
  rows: Array<{ y: number; label: string }>
}

export interface BoardToken {
  id: string
  x: number
  y: number
  w: number
  h: number
  cx: number
  cy: number
  r: number
  rotation: number
  alpha: number
  portrait: string
  barPct: number | null
  name: string
  short: string
  initials: string
  fontSize: number
  plateW: number
  plateH: number
  rim: string
  fill: string
}

export interface BoardWall {
  id: string
  x0: number
  y0: number
  x1: number
  y1: number
  mx: number
  my: number
  door: number
  doorState: number
}

export interface BoardLight {
  id: string
  x: number
  y: number
  dimR: number
  brightR: number
  color: string
}

export function sceneRectOf(scene: TacticalSceneProjection | null): BoardRect {
  const d = scene?.dimensions
  if (!d) return { x: 0, y: 0, width: 1200, height: 800 }
  const px = d.width * (d.padding || 0)
  const py = d.height * (d.padding || 0)
  return { x: d.offset_x - px, y: d.offset_y - py, width: d.width + px * 2, height: d.height + py * 2 }
}

export function cellSizeOf(scene: TacticalSceneProjection | null): number {
  return scene?.grid?.size && scene.grid.size > 0 ? scene.grid.size : 100
}

export function gridSummaryOf(scene: TacticalSceneProjection | null, cellSize: number): string {
  const s = scene
  if (!s) return ''
  const cols = Math.max(1, Math.round(s.dimensions.width / cellSize))
  const rows = Math.max(1, Math.round(s.dimensions.height / cellSize))
  const dist = s.grid.distance > 0 ? ` · ${s.grid.distance}${s.grid.units ? ` ${s.grid.units}` : ''}` : ''
  return `${cols}×${rows}${dist}`
}

export function colLetter(idx: number): string {
  let n = idx + 1
  let out = ''
  while (n > 0) {
    const rem = (n - 1) % 26
    out = String.fromCharCode(65 + rem) + out
    n = Math.floor((n - 1) / 26)
  }
  return out
}

export function gridLinesOf(
  scene: TacticalSceneProjection | null,
  rect: BoardRect,
  cellSize: number,
): GridLine[] {
  const lines: GridLine[] = []
  const c = cellSize
  const ox = scene?.dimensions.offset_x || 0
  const oy = scene?.dimensions.offset_y || 0
  const maxC = Math.min(80, Math.ceil(rect.width / c) + 2)
  const maxR = Math.min(80, Math.ceil(rect.height / c) + 2)
  for (let i = 0; i <= maxC; i++) {
    const x = ox + i * c
    if (x >= rect.x && x <= rect.x + rect.width) {
      lines.push({ x1: x, y1: rect.y, x2: x, y2: rect.y + rect.height, major: i % 5 === 0 })
    }
  }
  for (let j = 0; j <= maxR; j++) {
    const y = oy + j * c
    if (y >= rect.y && y <= rect.y + rect.height) {
      lines.push({ x1: rect.x, y1: y, x2: rect.x + rect.width, y2: y, major: j % 5 === 0 })
    }
  }
  return lines
}

export function coordHeadersOf(scene: TacticalSceneProjection | null, cellSize: number): CoordHeaders {
  const s = scene
  if (!s) return { cols: [], rows: [] }
  const c = cellSize
  const ox = s.dimensions.offset_x || 0
  const oy = s.dimensions.offset_y || 0
  const maxC = Math.min(40, Math.ceil(s.dimensions.width / c))
  const maxR = Math.min(40, Math.ceil(s.dimensions.height / c))
  const cols = Array.from({ length: maxC }, (_, i) => ({ x: ox + i * c + c / 2, label: colLetter(i) }))
  const rows = Array.from({ length: maxR }, (_, j) => ({ y: oy + j * c + c / 2, label: String(j + 1) }))
  return { cols, rows }
}

export function boardTokensOf(
  scene: TacticalSceneProjection | null,
  cellSize: number,
  localTokenPos: Record<string, { x: number; y: number }>,
  tokenPortraits: Record<string, string>,
): BoardToken[] {
  const map = scene?.placeables?.tokens || {}
  return Object.values(map)
    .filter(tok => !tok.hidden)
    .map((tok) => {
      const pos = localTokenPos[tok.canonical_id] || tok.position
      const w = Math.max(0.5, tok.size?.width || 1) * cellSize
      const h = Math.max(0.5, tok.size?.height || 1) * cellSize
      const r = Math.min(w, h) * 0.42
      const extName = ((tok as unknown as Record<string, unknown>).extensions as Record<string, unknown> | undefined)?.name
      const name = String(tok.display?.name || extName || tok.name || tok.canonical_id)
      const short = name.length > 12 ? `${name.slice(0, 11)}…` : name
      let units = 0
      for (const ch of short) units += /[\u2e80-\uffff]/.test(ch) ? 1.85 : 1
      const fontSize = Math.max(11, Math.min(16, r * 0.3))
      const plateW = Math.max(r * 1.15, units * fontSize * 0.6 + 16)
      const plateH = Math.max(19, fontSize * 1.55)
      const d = tok.disposition
      const isHostile = d === -1 || d === 'hostile'
      const isFriendly = d === 1 || d === 'friendly'
      const isSecret = d === -2 || d === 'secret'
      const rim = isHostile ? '#f87171' : isFriendly ? '#34d399' : isSecret ? '#c084fc' : '#60a5fa'
      const fill = isHostile ? '#451a1f' : isFriendly ? '#12352c' : isSecret ? '#2c173d' : '#182b47'
      const firstBar = Object.values(tok.bars || {}).find(b => b && typeof b.max === 'number' && b.max > 0)
      const barPct = firstBar && firstBar.max ? Math.max(0, Math.min(1, Number(firstBar.value ?? 0) / firstBar.max)) : null
      return {
        id: tok.canonical_id,
        x: pos.x,
        y: pos.y,
        w,
        h,
        cx: w / 2,
        cy: h / 2,
        r,
        rotation: Number(tok.rotation || 0),
        alpha: tok.alpha !== undefined ? Number(tok.alpha) : 1,
        portrait: tokenPortraits[tok.canonical_id] || '',
        barPct,
        name,
        short,
        initials: name.slice(0, 2).toUpperCase(),
        fontSize,
        plateW,
        plateH,
        rim,
        fill,
      }
    })
}

export function boardWallsOf(scene: TacticalSceneProjection | null): BoardWall[] {
  return Object.values(scene?.placeables?.walls || {}).map((w) => {
    const ep = w.endpoints
    const x0 = ep ? ep.x0 : (w.coords?.[0] || 0)
    const y0 = ep ? ep.y0 : (w.coords?.[1] || 0)
    const x1 = ep ? ep.x1 : (w.coords?.[2] || 0)
    const y1 = ep ? ep.y1 : (w.coords?.[3] || 0)
    return {
      id: w.canonical_id,
      x0,
      y0,
      x1,
      y1,
      mx: (x0 + x1) / 2,
      my: (y0 + y1) / 2,
      door: Number(w.door || 0),
      doorState: Number(w.door_state ?? w.ds ?? 0),
    }
  })
}

export function boardLightsOf(scene: TacticalSceneProjection | null, cellSize: number): BoardLight[] {
  return Object.values(scene?.placeables?.lights || {})
    .filter(l => !l.hidden)
    .map((l) => {
      const dim = typeof l.radius === 'number' ? l.radius : Number(l.radius?.dim || 0)
      const bright = typeof l.radius === 'number' ? l.radius * 0.55 : Number(l.radius?.bright || 0)
      const pxPerUnit = scene?.grid?.distance ? cellSize / scene.grid.distance : 1
      return {
        id: l.canonical_id,
        x: l.position?.x || 0,
        y: l.position?.y || 0,
        dimR: Math.max(20, dim * pxPerUnit),
        brightR: Math.max(0, bright * pxPerUnit),
        color: l.color || '#f6c471',
      }
    })
}

export function darknessOpacityOf(scene: TacticalSceneProjection | null): number {
  const env = scene?.environment
  if (!env || env.global_illumination) return 0
  return Math.max(0, Math.min(0.78, Number(env.darkness || 0) * 0.78))
}

export function rulerTextOf(
  ruler: BoardRuler | null,
  scene: TacticalSceneProjection | null,
  cellSize: number,
): string {
  if (!ruler) return ''
  const distPx = Math.hypot(ruler.x1 - ruler.x0, ruler.y1 - ruler.y0)
  if (distPx < 6) return ''
  const cells = distPx / cellSize
  const d = scene?.grid?.distance ? cells * scene.grid.distance : cells
  const u = scene?.grid?.units || 'sq'
  return `${d >= 10 ? Math.round(d) : d.toFixed(1)} ${u}`
}

export function hoverCoordOf(
  pt: { x: number; y: number },
  scene: TacticalSceneProjection | null,
  cellSize: number,
): string {
  const ox = scene?.dimensions.offset_x || 0
  const oy = scene?.dimensions.offset_y || 0
  const c = Math.floor((pt.x - ox) / cellSize)
  const r = Math.floor((pt.y - oy) / cellSize)
  return c >= 0 && r >= 0 ? `${colLetter(c)}${r + 1}` : ''
}

export function snapTokenPosition(
  raw: { x: number; y: number },
  scene: TacticalSceneProjection | null,
  cellSize: number,
): { x: number; y: number } {
  const ox = scene?.dimensions.offset_x || 0
  const oy = scene?.dimensions.offset_y || 0
  return {
    x: ox + Math.round((raw.x - ox) / cellSize) * cellSize,
    y: oy + Math.round((raw.y - oy) / cellSize) * cellSize,
  }
}

export function fitViewOf(
  rect: BoardRect,
  viewportWidth: number,
  viewportHeight: number,
): { zoom: number; cx: number; cy: number } {
  return {
    zoom: Math.max(0.15, Math.min(3, Math.min(viewportWidth / (rect.width * 1.06), viewportHeight / (rect.height * 1.06)))),
    cx: rect.x + rect.width / 2,
    cy: rect.y + rect.height / 2,
  }
}
