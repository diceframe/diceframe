import type { CanonicalEmotion, StageGraphicsLike } from './types'

export const BADGE_EMOTIONS = new Set<CanonicalEmotion>([
  'happy',
  'shy',
  'angry',
  'sad',
  'surprised',
  'smug',
])

export function drawEmotionBadgeGraphic(
  g: StageGraphicsLike,
  emotion: CanonicalEmotion,
  progress: number,
): void {
  g.clear()
  const fadeIn = Math.min(progress / 0.14, 1)
  const fadeOut = progress > 0.65 ? Math.max(0, 1 - (progress - 0.65) / 0.35) : 1
  const alpha = fadeIn * fadeOut
  if (alpha <= 0.01) return

  const pop = progress < 0.18 ? 0.6 + 0.55 * Math.sin((progress / 0.18) * (Math.PI / 2)) : 1
  const floatY = -progress * 14
  g.alpha = alpha

  switch (emotion) {
    case 'happy': {
      const drawStar = (cx: number, cy: number, r: number, color: number, a: number) => {
        const inner = r * 0.28
        g.moveTo(cx, cy - r)
          .lineTo(cx + inner, cy - inner)
          .lineTo(cx + r, cy)
          .lineTo(cx + inner, cy + inner)
          .lineTo(cx, cy + r)
          .lineTo(cx - inner, cy + inner)
          .lineTo(cx - r, cy)
          .lineTo(cx - inner, cy - inner)
          .lineTo(cx, cy - r)
          .fill({ color, alpha: a })
      }
      const pulse = 0.88 + 0.16 * Math.sin(progress * Math.PI * 4)
      drawStar(0, floatY, 13 * pop * pulse, 0xffd97d, 0.96)
      drawStar(18, floatY - 12, 7.5 * pop * (2 - pulse), 0xfff8e1, 0.9)
      break
    }
    case 'shy': {
      const spread = 1 + Math.sin(progress * Math.PI * 3) * 0.12
      g.ellipse(0, floatY * 0.3, 18 * pop * spread, 9 * pop * spread).fill({ color: 0xff8fa3, alpha: 0.42 })
      for (const ox of [-9, -1, 7]) {
        g.moveTo(ox, floatY * 0.3 - 4)
          .lineTo(ox - 4, floatY * 0.3 + 5)
          .stroke({ width: 2.2, color: 0xff6b8b, alpha: 0.82 })
      }
      break
    }
    case 'surprised': {
      const y = floatY * 0.65
      const s = pop
      g.roundRect(-3.2 * s, y - 22 * s, 6.4 * s, 21 * s, 3 * s).fill({ color: 0xfff3b0, alpha: 0.96 })
      g.circle(0, y + 6 * s, 3.8 * s).fill({ color: 0xffbe5c, alpha: 0.98 })
      g.moveTo(11, y - 18).lineTo(18, y - 24).stroke({ width: 2.2, color: 0xfff3b0, alpha: 0.8 })
      g.moveTo(-11, y - 18).lineTo(-18, y - 24).stroke({ width: 2.2, color: 0xfff3b0, alpha: 0.8 })
      break
    }
    case 'angry': {
      const pulse = 0.9 + 0.18 * Math.abs(Math.sin(progress * Math.PI * 3))
      const r = 10 * pop * pulse
      const gap = 3.2 * pulse
      const style = { width: 2.8, color: 0xff6b6b, alpha: 0.95 }
      g.moveTo(-r, -gap).lineTo(-gap, -gap).lineTo(-gap, -r).stroke(style)
      g.moveTo(r, -gap).lineTo(gap, -gap).lineTo(gap, -r).stroke(style)
      g.moveTo(-r, gap).lineTo(-gap, gap).lineTo(-gap, r).stroke(style)
      g.moveTo(r, gap).lineTo(gap, gap).lineTo(gap, r).stroke(style)
      break
    }
    case 'sad': {
      const dy = progress * 22
      g.moveTo(0, dy - 13)
        .lineTo(8, dy + 2)
        .lineTo(0, dy + 10)
        .lineTo(-8, dy + 2)
        .lineTo(0, dy - 13)
        .fill({ color: 0x8ecae6, alpha: 0.88 })
      g.circle(0, dy + 3, 7.2).fill({ color: 0x8ecae6, alpha: 0.9 })
      g.circle(-2.4, dy + 1.5, 2.2).fill({ color: 0xffffff, alpha: 0.72 })
      break
    }
    case 'smug': {
      const y = floatY * 0.45
      g.moveTo(-10, y - 4).lineTo(12, y - 10).stroke({ width: 2.6, color: 0xf4d35e, alpha: 0.92 })
      g.moveTo(-4, y + 6).lineTo(14, y + 2).stroke({ width: 2, color: 0xffffff, alpha: 0.78 })
      break
    }
    default:
      break
  }
}
