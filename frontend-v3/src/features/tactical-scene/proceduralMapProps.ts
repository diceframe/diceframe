import type { ProceduralThemePalette } from './proceduralMapSpec'

export function drawOrganicBlob(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  rx: number,
  ry: number,
  rng: () => number,
  points = 10,
  wobble = 0.24,
): void {
  const verts: Array<{ x: number; y: number }> = []
  for (let i = 0; i < points; i++) {
    const a = (i / points) * Math.PI * 2
    const k = 1 + (rng() - 0.5) * 2 * wobble
    verts.push({ x: cx + Math.cos(a) * rx * k, y: cy + Math.sin(a) * ry * k })
  }
  ctx.beginPath()
  const last = verts[verts.length - 1]
  const first = verts[0]
  ctx.moveTo((last.x + first.x) / 2, (last.y + first.y) / 2)
  for (let i = 0; i < verts.length; i++) {
    const curr = verts[i]
    const next = verts[(i + 1) % verts.length]
    ctx.quadraticCurveTo(curr.x, curr.y, (curr.x + next.x) / 2, (curr.y + next.y) / 2)
  }
  ctx.closePath()
}

export function paintSpeckleNoise(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  palette: ProceduralThemePalette,
  rng: () => number,
): void {
  const count = Math.min(2600, Math.round((w * h) / 220))
  for (let i = 0; i < count; i++) {
    const x = rng() * w
    const y = rng() * h
    const r = 0.6 + rng() * 1.9
    ctx.fillStyle = rng() < 0.45 ? palette.speckLight : palette.speckDark
    ctx.beginPath()
    ctx.arc(x, y, r, 0, Math.PI * 2)
    ctx.fill()
  }
}

export function paintWindingPath(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  cellPx: number,
  color: string,
  rng: () => number,
): void {
  const horizontal = rng() < 0.72
  const steps = 6
  const pts: Array<{ x: number; y: number }> = []
  for (let i = 0; i <= steps; i++) {
    const t = i / steps
    if (horizontal) {
      pts.push({
        x: -cellPx * 0.4 + t * (w + cellPx * 0.8),
        y: h * (0.28 + rng() * 0.44),
      })
    } else {
      pts.push({
        x: w * (0.28 + rng() * 0.44),
        y: -cellPx * 0.4 + t * (h + cellPx * 0.8),
      })
    }
  }

  const trace = () => {
    ctx.beginPath()
    ctx.moveTo(pts[0].x, pts[0].y)
    for (let i = 1; i < pts.length - 1; i++) {
      const mx = (pts[i].x + pts[i + 1].x) / 2
      const my = (pts[i].y + pts[i + 1].y) / 2
      ctx.quadraticCurveTo(pts[i].x, pts[i].y, mx, my)
    }
    const end = pts[pts.length - 1]
    ctx.lineTo(end.x, end.y)
  }

  ctx.save()
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  ctx.strokeStyle = 'rgba(42, 30, 18, 0.18)'
  ctx.lineWidth = cellPx * 1.55
  trace()
  ctx.stroke()

  ctx.strokeStyle = color
  ctx.globalAlpha = 0.56
  ctx.lineWidth = cellPx * 1.25
  trace()
  ctx.stroke()

  ctx.globalAlpha = 0.28
  ctx.strokeStyle = 'rgba(255, 244, 222, 0.35)'
  ctx.lineWidth = cellPx * 0.55
  trace()
  ctx.stroke()
  ctx.restore()
}

export function paintStoneFlagstones(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  cellPx: number,
  rng: () => number,
): void {
  const tileH = Math.max(12, cellPx * 0.5)
  const tileW = Math.max(18, cellPx * 0.75)
  const rows = Math.ceil(h / tileH) + 1
  for (let r = 0; r < rows; r++) {
    const offset = r % 2 === 1 ? -tileW * 0.5 : 0
    const y = r * tileH
    const cols = Math.ceil((w + tileW) / tileW) + 1
    for (let c = 0; c < cols; c++) {
      const x = offset + c * tileW
      const shade = Math.round((rng() - 0.5) * 20)
      const red = Math.max(60, Math.min(180, 122 + shade))
      const grn = Math.max(54, Math.min(170, 110 + shade))
      const blu = Math.max(46, Math.min(155, 93 + shade))
      ctx.fillStyle = `rgb(${red}, ${grn}, ${blu})`
      ctx.fillRect(x + 1, y + 1, tileW - 2, tileH - 2)
      ctx.fillStyle = 'rgba(255, 244, 222, 0.08)'
      ctx.fillRect(x + 2, y + 2, tileW - 4, 2)
      ctx.strokeStyle = 'rgba(28, 22, 16, 0.34)'
      ctx.lineWidth = 1
      ctx.strokeRect(x + 0.5, y + 0.5, tileW - 1, tileH - 1)

      if (rng() < 0.11) {
        ctx.strokeStyle = 'rgba(26, 20, 14, 0.28)'
        ctx.beginPath()
        const sx = x + tileW * (0.2 + rng() * 0.6)
        const sy = y + tileH * (0.2 + rng() * 0.6)
        ctx.moveTo(sx, sy)
        ctx.lineTo(sx + (rng() - 0.5) * tileW * 0.5, sy + (rng() - 0.5) * tileH * 0.5)
        ctx.stroke()
      }
    }
  }
}

export function paintGrassTuft(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  size: number,
  palette: ProceduralThemePalette,
  rng: () => number,
): void {
  const blades = 3 + Math.floor(rng() * 3)
  ctx.save()
  ctx.lineCap = 'round'
  ctx.lineWidth = Math.max(1, size * 0.13)
  for (let i = 0; i < blades; i++) {
    const spread = ((i / Math.max(1, blades - 1)) - 0.5) * 1.4
    const len = size * (0.65 + rng() * 0.55)
    ctx.strokeStyle = rng() < 0.5 ? palette.grassA : palette.grassB
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.quadraticCurveTo(x + spread * len * 0.6, y - len * 0.6, x + spread * len, y - len * 0.85)
    ctx.stroke()
  }
  ctx.restore()
}

export function paintBoulder(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  radius: number,
  palette: ProceduralThemePalette,
  rng: () => number,
): void {
  ctx.save()
  ctx.fillStyle = 'rgba(14, 12, 10, 0.36)'
  ctx.beginPath()
  ctx.ellipse(cx + radius * 0.2, cy + radius * 0.28, radius * 1.05, radius * 0.78, 0.18, 0, Math.PI * 2)
  ctx.fill()

  drawOrganicBlob(ctx, cx, cy, radius, radius * 0.84, rng, 8, 0.22)
  const grad = ctx.createRadialGradient(
    cx - radius * 0.3,
    cy - radius * 0.3,
    radius * 0.15,
    cx,
    cy,
    radius * 1.05,
  )
  grad.addColorStop(0, palette.stoneA)
  grad.addColorStop(1, palette.stoneB)
  ctx.fillStyle = grad
  ctx.fill()
  ctx.strokeStyle = 'rgba(20, 16, 12, 0.62)'
  ctx.lineWidth = Math.max(1, radius * 0.12)
  ctx.stroke()

  ctx.fillStyle = 'rgba(255, 246, 224, 0.22)'
  ctx.beginPath()
  ctx.ellipse(cx - radius * 0.24, cy - radius * 0.24, radius * 0.42, radius * 0.24, -0.5, 0, Math.PI * 2)
  ctx.fill()
  ctx.restore()
}

export function paintTreeCanopy(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  radius: number,
  rng: () => number,
): void {
  ctx.save()
  ctx.fillStyle = 'rgba(14, 20, 10, 0.38)'
  ctx.beginPath()
  ctx.ellipse(cx + radius * 0.24, cy + radius * 0.3, radius * 1.04, radius * 0.9, 0.15, 0, Math.PI * 2)
  ctx.fill()

  drawOrganicBlob(ctx, cx, cy, radius, radius * 0.96, rng, 11, 0.22)
  ctx.fillStyle = '#25381e'
  ctx.fill()
  ctx.strokeStyle = 'rgba(12, 18, 9, 0.55)'
  ctx.lineWidth = 1.6
  ctx.stroke()

  const clusters = 4 + Math.floor(rng() * 3)
  for (let i = 0; i < clusters; i++) {
    const a = rng() * Math.PI * 2
    const d = radius * (0.18 + rng() * 0.34)
    drawOrganicBlob(ctx, cx + Math.cos(a) * d, cy + Math.sin(a) * d, radius * 0.46, radius * 0.42, rng, 7, 0.2)
    ctx.fillStyle = rng() < 0.5 ? '#3a592b' : '#4a6b33'
    ctx.fill()
  }

  for (let i = 0; i < 3; i++) {
    const hx = cx - radius * (0.15 + rng() * 0.28)
    const hy = cy - radius * (0.15 + rng() * 0.26)
    drawOrganicBlob(ctx, hx, hy, radius * 0.28, radius * 0.24, rng, 6, 0.18)
    ctx.fillStyle = 'rgba(136, 168, 86, 0.58)'
    ctx.fill()
  }
  ctx.restore()
}
