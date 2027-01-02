import type { CharacterPortrait } from '@/api/types'
import { resolveBuiltinPortrait } from '@/utils/portraits'
import type { DfCharacterCardPreview } from '../types'

export const SPRITE21_STYLE_HINT =
  'Authentic 32-bit HD-2D pixel art RPG character spritesheet in Octopath Traveler style, crisp dark ink outlines'

export function withSpriteCacheBust(url: string): string {
  if (
    (url.startsWith('/shared-assets/town-assets/worlds/') || url.startsWith('/v2-assets/town-assets/worlds/'))
    && !url.includes('?')
  ) {
    return `${url}?v=px3`
  }
  return url
}

export function drawSheetPreview(
  canvas: HTMLCanvasElement | null,
  img: CanvasImageSource | null,
  frameCol: number,
  shadowRadius: number,
) {
  if (!canvas) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.save()
  ctx.fillStyle = 'rgba(0, 0, 0, 0.24)'
  ctx.beginPath()
  ctx.ellipse(canvas.width / 2, canvas.height - 12, shadowRadius, Math.round(shadowRadius * 0.28), 0, 0, Math.PI * 2)
  ctx.fill()
  ctx.restore()
  if (!img) return
  ctx.imageSmoothingEnabled = false
  const drawH = canvas.height - 6
  const drawW = Math.round((drawH * 170) / 204)
  const dx = Math.round((canvas.width - drawW) / 2)
  ctx.drawImage(img, frameCol * 170, 1 * 204, 170, 204, dx, 2, drawW, drawH)
}

export function buildSprite21PromptText(targetLabel: string, extra: string): string {
  const extraClause = extra ? ` Additional appearance requirements: ${extra}.` : ''
  return `21-frame RPG character spritesheet strictly matching the exact 6x5 pose grid and facing directions in the reference image (Row 1: 6 walk-left frames; Row 2: 6 walk-down frames; Row 3: 6 walk-up frames; Row 4: 3 standing idle frames facing down, up, left; Row 5: completely empty). Character: ${targetLabel}.${extraClause} Keep identical head-to-body ratio (2.7 heads tall), consistent outfit colors and details across all 21 frames. Completely transparent background. Authentic 32-bit HD-2D pixel art RPG character spritesheet in Octopath Traveler / Triangle Strategy style, crisp 1-pixel dark ink outline, clean cel pixel shading, ZERO painterly blur, ZERO text, ZERO grid lines, ZERO floor shadows.`
}

export function filterDfCardsByQuery<T extends { name: string; roleTitle?: string; summary?: string }>(
  cards: T[],
  query: string,
): T[] {
  const q = query.trim().toLowerCase()
  if (!q) return cards
  return cards.filter((c) =>
    `${c.name} ${c.roleTitle || ''} ${c.summary || ''}`.toLowerCase().includes(q),
  )
}

export function resolveDfCardAvatarUrl(card: DfCharacterCardPreview, fallbackUrl: string): string {
  if (card.avatarUrl) return card.avatarUrl
  if (card.portrait?.kind === 'builtin' && card.portrait.id) {
    return resolveBuiltinPortrait(card.portrait as CharacterPortrait).image
  }
  return fallbackUrl
}
