// Pure display-only geometry & styling helpers for tactical boards.
// Never carries mechanics authority; all coordinates come from server projections.

export function columnLabel(index: number): string {
  if (index < 0) return String(index)
  let n = index
  let label = ''
  do {
    label = String.fromCharCode(65 + (n % 26)) + label
    n = Math.floor(n / 26) - 1
  } while (n >= 0)
  return label
}

/**
 * Builds an SVG path for a wedge (cone) centered at (cx, cy) with radius `r`,
 * facing `rotationDeg` (Foundry convention: 0 = down/+Y, clockwise) and
 * spanning `angleDeg` degrees.
 */
export function lightConePath(
  cx: number,
  cy: number,
  r: number,
  rotationDeg: number,
  angleDeg: number,
): string {
  const span = Math.min(359.5, Math.max(1, angleDeg))
  // Foundry light rotation 0 points down (+90° in standard SVG math where 0° is +X).
  const centerRad = ((rotationDeg + 90) * Math.PI) / 180
  const halfRad = ((span / 2) * Math.PI) / 180
  const startRad = centerRad - halfRad
  const endRad = centerRad + halfRad
  const x1 = cx + r * Math.cos(startRad)
  const y1 = cy + r * Math.sin(startRad)
  const x2 = cx + r * Math.cos(endRad)
  const y2 = cy + r * Math.sin(endRad)
  const largeArc = span > 180 ? 1 : 0
  return `M${cx} ${cy}L${x1.toFixed(2)} ${y1.toFixed(2)}A${r.toFixed(2)} ${r.toFixed(2)} 0 ${largeArc} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}Z`
}

/**
 * Builds a single SVG path drawing pointy-top hexagons covering `rect`, capped
 * so extreme scenes stay fast. Display-only — mechanics never read this path.
 */
export function hexGridPath(
  rect: { x: number; y: number; width: number; height: number },
  origin: { x: number; y: number },
  cellSize: number,
  maxCells = 1800,
): string {
  if (!(cellSize > 0) || !(rect.width > 0) || !(rect.height > 0)) return ''
  const colStep = cellSize
  const hexRadius = colStep / Math.sqrt(3)
  const rowStep = hexRadius * 1.5
  if (!(colStep > 0) || !(rowStep > 0)) return ''

  const minRow = Math.floor((rect.y - origin.y) / rowStep) - 1
  const maxRow = Math.ceil((rect.y + rect.height - origin.y) / rowStep) + 1
  const minCol = Math.floor((rect.x - origin.x) / colStep) - 1
  const maxCol = Math.ceil((rect.x + rect.width - origin.x) / colStep) + 1

  const totalRows = Math.max(1, maxRow - minRow + 1)
  const totalCols = Math.max(1, maxCol - minCol + 1)
  const stride = Math.max(1, Math.ceil(Math.sqrt((totalRows * totalCols) / maxCells)))

  const r = hexRadius * stride
  const dx = (colStep * stride) / 2
  const dy = r / 2

  const parts: string[] = []
  for (let row = minRow; row <= maxRow; row += stride) {
    const rowIndex = Math.round((row - minRow) / stride)
    const offsetX = (rowIndex & 1) ? dx : 0
    const cy = origin.y + row * rowStep
    for (let col = minCol; col <= maxCol; col += stride) {
      const cx = origin.x + col * colStep + offsetX
      if (cx + dx < rect.x || cx - dx > rect.x + rect.width) continue
      if (cy + r < rect.y || cy - r > rect.y + rect.height) continue
      parts.push(
        `M${cx.toFixed(1)} ${(cy - r).toFixed(1)}`
        + `L${(cx + dx).toFixed(1)} ${(cy - dy).toFixed(1)}`
        + `L${(cx + dx).toFixed(1)} ${(cy + dy).toFixed(1)}`
        + `L${cx.toFixed(1)} ${(cy + r).toFixed(1)}`
        + `L${(cx - dx).toFixed(1)} ${(cy + dy).toFixed(1)}`
        + `L${(cx - dx).toFixed(1)} ${(cy - dy).toFixed(1)}Z`,
      )
    }
  }
  return parts.join('')
}

export interface DispositionPalette {
  core: string
  rim: string
  glow: string
  badge: string
}

export function dispositionPalette(disposition: number): DispositionPalette {
  if (disposition === -1) {
    return {
      core: 'var(--df-danger-strong)',
      rim: '#f28b79',
      glow: 'rgba(225, 122, 105, 0.42)',
      badge: '#d95b4e',
    }
  }
  if (disposition === 1) {
    return {
      core: 'var(--df-interactive-strong)',
      rim: '#8fd4f5',
      glow: 'rgba(137, 203, 237, 0.42)',
      badge: '#4d9bc9',
    }
  }
  if (disposition === 0) {
    return {
      core: 'var(--df-warning)',
      rim: '#f0c473',
      glow: 'rgba(211, 155, 77, 0.4)',
      badge: '#c7923e',
    }
  }
  if (disposition === -2) {
    return {
      core: '#b07fd8',
      rim: '#d5b3f2',
      glow: 'rgba(176, 127, 216, 0.42)',
      badge: '#9562bf',
    }
  }
  return {
    core: 'var(--df-text-muted)',
    rim: '#b6c0bc',
    glow: 'rgba(146, 157, 152, 0.35)',
    badge: '#6c7773',
  }
}

export function tokenInitials(label: string): string {
  const clean = label.trim()
  if (!clean) return '?'
  const parts = clean.split(/[\s_-]+/).filter(Boolean)
  if (parts.length >= 2) {
    return `${parts[0]!.slice(0, 1)}${parts[1]!.slice(0, 1)}`.toUpperCase()
  }
  return clean.slice(0, 2).toUpperCase()
}

export function hpBarColor(ratio: number): string {
  if (ratio > 0.5) return '#66d18a'
  if (ratio > 0.25) return '#e5b357'
  return '#e66b5e'
}

// Colour values only; display names live in the locale copy
// (tacticalEditorCopy.lightPresetNames) so no locale is hardcoded here.
export const LIGHT_COLOR_PRESETS = [
  { key: 'torch', color: '#ffb357' },
  { key: 'campfire', color: '#ff7847' },
  { key: 'daylight', color: '#fff4d6' },
  { key: 'moonlight', color: '#8ab8ff' },
  { key: 'arcane', color: '#c48aff' },
  { key: 'venom', color: '#6ee09a' },
] as const
