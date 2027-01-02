import { coverRuns } from './splatCover'
import { mulberry32, type ProceduralMapSpec } from './proceduralMapSpec'
import type { SkinPack } from './splatAssets'
import { makeMasks, solidCells, surface } from './splatMasks'

export function paintSplat(canvas: HTMLCanvasElement, s: ProceduralMapSpec, pack: SkinPack) {
  if (s.cols * s.rows > 16384 || Math.max(s.cols, s.rows) > 512) throw new RangeError()
  const cell = Math.min(96, Math.floor(2048 / Math.max(s.cols, s.rows)))
  const w = canvas.width = cell * s.cols
  const h = canvas.height = cell * s.rows
  const ctx = canvas.getContext('2d')!
  const layer = surface(w, h)
  const { skin, art } = pack
  const { bind } = skin
  const random = mulberry32(s.seed)
  const pick = (ids: string[]) => ids[Math.floor(random() * ids.length)]
  const px = (x: number) => (x - s.offsetX) * cell / s.gridSize
  const py = (y: number) => (y - s.offsetY) * cell / s.gridSize
  const masks = makeMasks(s)
  const solid = solidCells(s)

  function texture(name: string, span: number, mask?: HTMLCanvasElement, alpha = 1, rotate = false, tint?: string) {
    const pattern = layer.createPattern(art[name], 'repeat')!
    pattern.setTransform(new DOMMatrix().translate(random() * cell * 3, random() * cell * 3)
      .rotate(rotate ? 90 : 0).scale(span * cell / art[name].width))
    layer.fillStyle = pattern
    layer.fillRect(0, 0, w, h)
    if (tint) {
      layer.fillStyle = tint
      layer.fillRect(0, 0, w, h)
    }
    if (mask) {
      layer.globalCompositeOperation = 'destination-in'
      layer.drawImage(mask, 0, 0, w, h)
      layer.globalCompositeOperation = 'source-over'
    }
    ctx.globalAlpha = alpha
    ctx.drawImage(layer.canvas, 0, 0)
    ctx.globalAlpha = 1
  }

  // Positive shifts subtract a displaced copy from the top to expose the lit edge.
  function band(mask: HTMLCanvasElement, color: string, dx: number, dy: number, blur = 0, inner = false) {
    layer.clearRect(0, 0, w, h)
    layer.filter = blur ? 'blur(' + blur * cell + 'px)' : 'none'
    layer.drawImage(mask, dx * cell, dy * cell, w, h)
    layer.filter = 'none'
    if (inner) {
      // Invert the shifted alpha within the original silhouette.
      layer.globalCompositeOperation = 'source-out'
      layer.drawImage(mask, 0, 0, w, h)
    }
    layer.globalCompositeOperation = 'source-in'
    layer.fillStyle = color
    layer.fillRect(0, 0, w, h)
    layer.globalCompositeOperation = 'source-over'
    ctx.drawImage(layer.canvas, 0, 0)
  }

  function stamp(id: string, x: number, y: number, size: number, angle = 0, height = size, shadow = false) {
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(angle)
    if (shadow) {
      ctx.shadowColor = '#080605cd'
      ctx.shadowBlur = cell * 0.064
      ctx.shadowOffsetX = cell * 0.045
      ctx.shadowOffsetY = cell * 0.065
    }
    ctx.drawImage(art[id], -size / 2, -height / 2, size, height)
    ctx.restore()
  }

  // Sample the actual perturbed contour. The local normal gives the decal tangent.
  function fringe(mask: HTMLCanvasElement, ids: string[], density: number) {
    const mw = mask.width
    const data = mask.getContext('2d')!.getImageData(0, 0, mw, mask.height).data
    const alpha = (x: number, y: number) => data[(y * mw + x) * 4 + 3]
    const scale = w / mw
    for (let y = 2; y < mask.height - 2; y++) {
      for (let x = 2; x < mw - 2; x++) {
        if (alpha(x, y) < 128 || (alpha(x - 1, y) >= 128 && alpha(x, y - 1) >= 128
          && alpha(x + 1, y) >= 128 && alpha(x, y + 1) >= 128)) continue
        if (random() > density * scale / cell) continue
        const angle = Math.atan2(alpha(x + 2, y) - alpha(x - 2, y), alpha(x, y - 2) - alpha(x, y + 2))
        const id = pick(ids)
        ctx.globalAlpha = skin.decalAlpha
        stamp(id, x * scale, y * scale, cell * (0.48 + random() * 0.52), angle)
        ctx.globalAlpha = 1
      }
    }
  }

  texture(bind.floor, skin.floorSpan)
  texture(bind.floor, skin.floorSpan * 0.79, masks.patches(28), 0.68, true)
  texture(bind.floor, skin.floorSpan * 1.37, masks.patches(9), 0.85, true)
  texture(skin.patch, 2.42, masks.patches(39), skin.patchAlpha ?? 0.76)
  if (s.difficultCells.length) {
    const rough = masks.terrain(s.difficultCells, 10)
    texture(bind.rough, 1.72, rough, 0.93)
    fringe(rough, skin.fringe, 1.3)
  }
  if (s.deepWaterCells.length) {
    const water = masks.terrain(s.deepWaterCells, 11)
    if (skin.glow) {
      ctx.globalCompositeOperation = 'lighter'
      band(water, '#18ffe7ba', 0, 0, 0.32)
      ctx.globalCompositeOperation = 'source-over'
    } else {
      band(water, '#191811ed', 0, 0, 0.14)
    }
    texture(bind.water, 2.7, water, skin.waterAlpha)
    band(water, '#031a23dc', 0.05, 0.07, 0.14, true)
    band(water, skin.glow ? '#76fff6' : '#ccdaa5ae', 0, 0, 0.035, true)
    fringe(water, skin.shore, 1.7)
  }
  if (solid.length) {
    const wall = masks.terrain(solid, skin.blur)
    band(wall, '#090705ed', 0, 0, 0.19)
    band(wall, '#080605b8', 0.11, 0.18, 0.065)
    for (const [dx, dy] of [[0.028, 0], [-0.028, 0], [0, 0.028], [0, -0.028]]) {
      band(wall, '#12100e', dx, dy)
    }
    texture(bind.wall, 1.8, wall, 1, false, skin.wallTint)
    const variation = masks.patches(52)
    const variationCtx = variation.getContext('2d')!
    variationCtx.globalCompositeOperation = 'destination-in'
    variationCtx.drawImage(wall, 0, 0)
    texture(bind.wall, 2.55, variation, 0.85, true, skin.wallTint)
    band(wall, '#080809c4', -0.058, -0.085, 0.013, true)
    band(wall, skin.wallEdge + 'aa', 0.028, 0.037, 0.008, true)
    fringe(wall, skin.lip, 1.25)
  }

  const blocked = new Set<number>()
  const walls = new Set(solid.map(([x, y]) => x + y * s.cols))
  for (const [x, y] of [...s.difficultCells, ...s.deepWaterCells, ...solid]) blocked.add(x + y * s.cols)
  for (const l of s.lights) blocked.add(Math.floor(px(l.x) / cell) + Math.floor(py(l.y) / cell) * s.cols)
  for (const seg of coverRuns(s.walls, s.gridSize)) {
    if (seg.kind === 'solid') continue
    const dx = px(seg.x1) - px(seg.x0)
    const dy = py(seg.y1) - py(seg.y0)
    const count = Math.min(512, Math.max(1, Math.round(Math.hypot(dx, dy) / cell)))
    for (let i = 0; i < count; i++) {
      const x = px(seg.x0) + dx * (i + 0.5) / count
      const y = py(seg.y0) + dy * (i + 0.5) / count
      blocked.add(Math.floor(x / cell) + Math.floor(y / cell) * s.cols)
      stamp(bind[seg.kind], x, y, cell * 1.15, Math.atan2(dy, dx), cell * 0.72, true)
    }
  }
  for (let i = 0; i < s.rows * s.cols; i++) {
    if (blocked.has(i)) continue
    const x = (i % s.cols + 0.5) * cell
    const y = (Math.floor(i / s.cols) + 0.5) * cell
    const side = [-1, 1, -s.cols, s.cols].find(offset => walls.has(i + offset))
    if (side && random() < skin.wallDensity) {
      stamp(pick(skin.sets), x + (Math.abs(side) === 1 ? side * cell * 0.09 : 0),
        y + (Math.abs(side) > 1 ? Math.sign(side) * cell * 0.09 : 0),
        cell * (0.75 + random() * 0.32), (random() - 0.5) * 0.48, undefined, true)
    } else if (random() < skin.scatterDensity) {
      ctx.globalAlpha = skin.decalAlpha
      stamp(pick(skin.favour), x + (random() - 0.5) * cell * 0.6, y + (random() - 0.5) * cell * 0.6,
        cell * (0.35 + random() * 0.46), random() * 6.28)
      ctx.globalAlpha = 1
    }
  }
  for (const l of s.lights) {
    const x = px(l.x)
    const y = py(l.y)
    stamp(bind.light, x, y, cell * 0.72, 0, undefined, true)
    const radius = cell * 2.3
    const glow = ctx.createRadialGradient(x, y, 0, x, y, radius)
    glow.addColorStop(0, skin.lightColor + 'aa')
    glow.addColorStop(0.34, skin.lightColor + '44')
    glow.addColorStop(1, skin.lightColor + '00')
    ctx.globalCompositeOperation = 'lighter'
    ctx.fillStyle = glow
    ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2)
    ctx.globalCompositeOperation = 'source-over'
  }
  ctx.fillStyle = skin.grade
  ctx.fillRect(0, 0, w, h)
  if (s.night) {
    ctx.fillStyle = '#10235250'
    ctx.fillRect(0, 0, w, h)
  }
}
