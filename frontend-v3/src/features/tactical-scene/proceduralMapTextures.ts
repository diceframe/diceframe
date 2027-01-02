import { drawOrganicBlob, paintGrassTuft } from './proceduralMapProps'
import type {
  CellCoord,
  ProceduralMapTheme,
  ProceduralThemePalette,
  ProceduralWallSegment,
} from './proceduralMapSpec'

export function paintWaterCells(
  ctx: CanvasRenderingContext2D,
  cells: ReadonlyArray<CellCoord>,
  cellPx: number,
  palette: ProceduralThemePalette,
  theme: ProceduralMapTheme,
  rng: () => number,
): void {
  if (!cells.length) return
  ctx.save()

  ctx.fillStyle = palette.waterRim
  for (const [col, row] of cells) {
    drawOrganicBlob(ctx, (col + 0.5) * cellPx, (row + 0.5) * cellPx, cellPx * 0.72, cellPx * 0.7, rng, 10, 0.18)
    ctx.fill()
  }

  ctx.fillStyle = palette.waterShallow
  for (const [col, row] of cells) {
    drawOrganicBlob(ctx, (col + 0.5) * cellPx, (row + 0.5) * cellPx, cellPx * 0.61, cellPx * 0.59, rng, 10, 0.16)
    ctx.fill()
  }

  ctx.fillStyle = palette.waterDeep
  ctx.globalAlpha = 0.72
  for (const [col, row] of cells) {
    drawOrganicBlob(ctx, (col + 0.5) * cellPx, (row + 0.5) * cellPx, cellPx * 0.48, cellPx * 0.46, rng, 9, 0.15)
    ctx.fill()
  }
  ctx.globalAlpha = 1

  ctx.strokeStyle = palette.waterFoam
  ctx.lineCap = 'round'
  for (const [col, row] of cells) {
    const cx = (col + 0.5) * cellPx
    const cy = (row + 0.5) * cellPx
    ctx.lineWidth = Math.max(1, cellPx * 0.035)
    for (let i = 0; i < 2; i++) {
      const rx = cx + (rng() - 0.5) * cellPx * 0.5
      const ry = cy + (rng() - 0.5) * cellPx * 0.46
      const len = cellPx * (0.22 + rng() * 0.24)
      ctx.beginPath()
      ctx.moveTo(rx - len / 2, ry)
      ctx.quadraticCurveTo(rx, ry + (rng() - 0.5) * 3.5, rx + len / 2, ry)
      ctx.stroke()
    }
    if (theme === 'swamp' && rng() < 0.48) {
      const lx = cx + (rng() - 0.5) * cellPx * 0.4
      const ly = cy + (rng() - 0.5) * cellPx * 0.4
      const lr = cellPx * (0.09 + rng() * 0.07)
      ctx.fillStyle = rng() < 0.5 ? '#4c6d39' : '#617f42'
      ctx.beginPath()
      ctx.arc(lx, ly, lr, 0.35, Math.PI * 2 - 0.35)
      ctx.lineTo(lx, ly)
      ctx.closePath()
      ctx.fill()
    }
  }
  ctx.restore()
}

export function paintDifficultCells(
  ctx: CanvasRenderingContext2D,
  cells: ReadonlyArray<CellCoord>,
  cellPx: number,
  palette: ProceduralThemePalette,
  theme: ProceduralMapTheme,
  rng: () => number,
): void {
  if (!cells.length) return
  ctx.save()
  for (const [col, row] of cells) {
    const cx = (col + 0.5) * cellPx
    const cy = (row + 0.5) * cellPx

    if (theme === 'riverside') {
      drawOrganicBlob(ctx, cx, cy, cellPx * 0.62, cellPx * 0.56, rng, 10, 0.16)
      ctx.fillStyle = palette.waterShallow
      ctx.globalAlpha = 0.78
      ctx.fill()
      ctx.globalAlpha = 1
      ctx.strokeStyle = palette.waterFoam
      ctx.lineWidth = 1.6
      ctx.beginPath()
      ctx.arc(cx, cy, cellPx * 0.32, Math.PI * 0.15, Math.PI * 0.85)
      ctx.stroke()
      for (let i = 0; i < 3; i++) {
        const sx = cx + (rng() - 0.5) * cellPx * 0.48
        const sy = cy + (rng() - 0.5) * cellPx * 0.46
        ctx.fillStyle = '#9a9386'
        ctx.beginPath()
        ctx.ellipse(sx, sy, cellPx * (0.12 + rng() * 0.06), cellPx * (0.09 + rng() * 0.05), rng() * Math.PI, 0, Math.PI * 2)
        ctx.fill()
        ctx.strokeStyle = 'rgba(28, 26, 22, 0.45)'
        ctx.lineWidth = 1
        ctx.stroke()
      }
      continue
    }

    drawOrganicBlob(ctx, cx, cy, cellPx * 0.48, cellPx * 0.44, rng, 9, 0.2)
    ctx.fillStyle = theme === 'swamp' ? 'rgba(32, 30, 18, 0.45)' : 'rgba(42, 32, 22, 0.24)'
    ctx.fill()

    if (theme === 'forest') {
      ctx.strokeStyle = '#2d3b1e'
      ctx.lineWidth = 1.6
      for (let i = 0; i < 4; i++) {
        const a = rng() * Math.PI * 2
        ctx.beginPath()
        ctx.moveTo(cx + Math.cos(a) * cellPx * 0.36, cy + Math.sin(a) * cellPx * 0.36)
        ctx.quadraticCurveTo(
          cx + (rng() - 0.5) * cellPx * 0.28,
          cy + (rng() - 0.5) * cellPx * 0.28,
          cx - Math.cos(a) * cellPx * 0.34,
          cy - Math.sin(a) * cellPx * 0.34,
        )
        ctx.stroke()
      }
      paintGrassTuft(ctx, cx, cy + cellPx * 0.12, cellPx * 0.28, palette, rng)
    } else if (theme === 'cave') {
      for (let i = 0; i < 5; i++) {
        const rx = cx + (rng() - 0.5) * cellPx * 0.52
        const ry = cy + (rng() - 0.5) * cellPx * 0.5
        ctx.fillStyle = i % 2 === 0 ? palette.stoneA : palette.stoneB
        ctx.beginPath()
        ctx.ellipse(rx, ry, cellPx * (0.07 + rng() * 0.06), cellPx * (0.05 + rng() * 0.05), rng() * Math.PI, 0, Math.PI * 2)
        ctx.fill()
      }
    } else {
      paintGrassTuft(ctx, cx - cellPx * 0.14, cy + cellPx * 0.08, cellPx * 0.26, palette, rng)
      paintGrassTuft(ctx, cx + cellPx * 0.15, cy - cellPx * 0.04, cellPx * 0.22, palette, rng)
      for (let i = 0; i < 3; i++) {
        ctx.fillStyle = palette.stoneB
        ctx.beginPath()
        ctx.arc(cx + (rng() - 0.5) * cellPx * 0.5, cy + (rng() - 0.5) * cellPx * 0.45, cellPx * 0.045, 0, Math.PI * 2)
        ctx.fill()
      }
    }
  }
  ctx.restore()
}

export function paintWallSegment(
  ctx: CanvasRenderingContext2D,
  seg: ProceduralWallSegment,
  scaleX: number,
  scaleY: number,
  cellPx: number,
  palette: ProceduralThemePalette,
): void {
  const x0 = seg.x0 * scaleX
  const y0 = seg.y0 * scaleY
  const x1 = seg.x1 * scaleX
  const y1 = seg.y1 * scaleY
  const dx = x1 - x0
  const dy = y1 - y0
  const len = Math.hypot(dx, dy)
  if (len < 1) return

  ctx.save()
  ctx.lineCap = 'round'

  if (seg.kind === 'door') {
    const nx = -dy / len
    const ny = dx / len
    ctx.fillStyle = palette.wallTop
    for (const [px, py] of [[x0, y0], [x1, y1]] as const) {
      ctx.beginPath()
      ctx.arc(px, py, Math.max(3, cellPx * 0.1), 0, Math.PI * 2)
      ctx.fill()
    }
    ctx.strokeStyle = 'rgba(18, 12, 8, 0.72)'
    ctx.lineWidth = Math.max(7, cellPx * 0.2)
    ctx.beginPath()
    ctx.moveTo(x0, y0)
    ctx.lineTo(x1, y1)
    ctx.stroke()

    ctx.strokeStyle = '#926036'
    ctx.lineWidth = Math.max(4, cellPx * 0.13)
    ctx.stroke()

    ctx.strokeStyle = '#2d2825'
    ctx.lineWidth = 2
    for (const t of [0.25, 0.75]) {
      const mx = x0 + dx * t
      const my = y0 + dy * t
      ctx.beginPath()
      ctx.moveTo(mx - nx * 4, my - ny * 4)
      ctx.lineTo(mx + nx * 4, my + ny * 4)
      ctx.stroke()
    }
    ctx.restore()
    return
  }

  if (seg.kind === 'low') {
    ctx.strokeStyle = 'rgba(20, 14, 10, 0.32)'
    ctx.lineWidth = Math.max(5, cellPx * 0.14)
    ctx.beginPath()
    ctx.moveTo(x0 + 2, y0 + 3)
    ctx.lineTo(x1 + 2, y1 + 3)
    ctx.stroke()

    ctx.strokeStyle = '#5c4129'
    ctx.lineWidth = Math.max(4, cellPx * 0.11)
    ctx.beginPath()
    ctx.moveTo(x0, y0)
    ctx.lineTo(x1, y1)
    ctx.stroke()

    ctx.strokeStyle = '#8d6844'
    ctx.lineWidth = Math.max(2, cellPx * 0.055)
    ctx.stroke()

    const posts = Math.max(2, Math.round(len / (cellPx * 0.5)) + 1)
    ctx.fillStyle = '#47301c'
    for (let i = 0; i < posts; i++) {
      const t = i / (posts - 1)
      ctx.beginPath()
      ctx.arc(x0 + dx * t, y0 + dy * t, Math.max(2.6, cellPx * 0.075), 0, Math.PI * 2)
      ctx.fill()
    }
    ctx.restore()
    return
  }

  ctx.strokeStyle = 'rgba(10, 8, 6, 0.42)'
  ctx.lineWidth = Math.max(10, cellPx * 0.28)
  ctx.beginPath()
  ctx.moveTo(x0 + 2.5, y0 + 3)
  ctx.lineTo(x1 + 2.5, y1 + 3)
  ctx.stroke()

  ctx.strokeStyle = palette.wallOuter
  ctx.lineWidth = Math.max(8, cellPx * 0.22)
  ctx.beginPath()
  ctx.moveTo(x0, y0)
  ctx.lineTo(x1, y1)
  ctx.stroke()

  ctx.strokeStyle = palette.wallFill
  ctx.lineWidth = Math.max(5.5, cellPx * 0.16)
  ctx.stroke()

  ctx.strokeStyle = palette.wallTop
  ctx.lineWidth = Math.max(2.2, cellPx * 0.075)
  ctx.stroke()
  ctx.restore()
}

export function paintBrazier(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  cellPx: number,
): void {
  const r = Math.max(6, cellPx * 0.18)
  ctx.save()
  const bounce = ctx.createRadialGradient(x, y, r * 0.4, x, y, cellPx * 1.45)
  bounce.addColorStop(0, 'rgba(255, 168, 72, 0.34)')
  bounce.addColorStop(0.5, 'rgba(255, 130, 48, 0.11)')
  bounce.addColorStop(1, 'rgba(255, 120, 40, 0)')
  ctx.fillStyle = bounce
  ctx.beginPath()
  ctx.arc(x, y, cellPx * 1.45, 0, Math.PI * 2)
  ctx.fill()

  ctx.fillStyle = 'rgba(12, 8, 6, 0.46)'
  ctx.beginPath()
  ctx.ellipse(x + 2, y + 2.5, r * 1.1, r * 0.95, 0, 0, Math.PI * 2)
  ctx.fill()

  ctx.fillStyle = '#2d2824'
  ctx.beginPath()
  ctx.arc(x, y, r, 0, Math.PI * 2)
  ctx.fill()
  ctx.strokeStyle = '#5c5247'
  ctx.lineWidth = 1.6
  ctx.stroke()

  ctx.fillStyle = '#3b2416'
  ctx.beginPath()
  ctx.arc(x, y, r * 0.72, 0, Math.PI * 2)
  ctx.fill()

  const ember = ctx.createRadialGradient(x, y, 0.5, x, y, r * 0.65)
  ember.addColorStop(0, '#fff1b8')
  ember.addColorStop(0.45, '#ff9838')
  ember.addColorStop(1, '#a63314')
  ctx.fillStyle = ember
  ctx.beginPath()
  ctx.arc(x, y, r * 0.62, 0, Math.PI * 2)
  ctx.fill()
  ctx.restore()
}
