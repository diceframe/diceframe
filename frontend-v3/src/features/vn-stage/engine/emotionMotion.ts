import type { CanonicalEmotion } from './types'

export interface EmotionFxState {
  emotion: CanonicalEmotion
  elapsed: number
  duration: number
}

export interface EmotionFxOffset {
  x: number
  y: number
  rotation: number
  scaleMul: number
  active: boolean
}

export function createEmotionFx(emotion: CanonicalEmotion): EmotionFxState {
  switch (emotion) {
    case 'happy':
      return { emotion, elapsed: 0, duration: 0.45 }
    case 'angry':
      return { emotion, elapsed: 0, duration: 0.42 }
    case 'shy':
      return { emotion, elapsed: 0, duration: 0.6 }
    case 'surprised':
      return { emotion, elapsed: 0, duration: 0.34 }
    case 'sad':
      return { emotion, elapsed: 0, duration: 0.55 }
    case 'smug':
      return { emotion, elapsed: 0, duration: 0.45 }
    default:
      return { emotion, elapsed: 0, duration: 0 }
  }
}

export function sampleEmotionFx(fx: EmotionFxState | null): EmotionFxOffset {
  if (!fx || fx.duration <= 0 || fx.elapsed >= fx.duration) {
    return { x: 0, y: 0, rotation: 0, scaleMul: 1, active: false }
  }
  const t = Math.min(Math.max(fx.elapsed / fx.duration, 0), 1)
  const decay = 1 - t
  switch (fx.emotion) {
    case 'happy':
      return {
        x: 0,
        y: -Math.abs(Math.sin(t * Math.PI * 2)) * 14 * decay,
        rotation: 0,
        scaleMul: 1 + Math.sin(t * Math.PI) * 0.025,
        active: true,
      }
    case 'angry':
      return {
        x: Math.sin(t * Math.PI * 7) * 9 * decay,
        y: 0,
        rotation: Math.sin(t * Math.PI * 7) * 0.012 * decay,
        scaleMul: 1 + Math.sin(t * Math.PI) * 0.015,
        active: true,
      }
    case 'shy':
      return {
        x: Math.sin(t * Math.PI * 3) * 5 * decay,
        y: Math.sin(t * Math.PI) * 4,
        rotation: Math.sin(t * Math.PI * 3) * 0.026 * decay,
        scaleMul: 1 - Math.sin(t * Math.PI) * 0.012,
        active: true,
      }
    case 'surprised':
      return {
        x: 0,
        y: -Math.sin(t * Math.PI) * 24 * decay,
        rotation: 0,
        scaleMul: 1 + Math.sin(t * Math.PI) * 0.04,
        active: true,
      }
    case 'sad':
      return {
        x: 0,
        y: Math.sin(t * Math.PI) * 12,
        rotation: -0.01 * Math.sin(t * Math.PI),
        scaleMul: 1 - Math.sin(t * Math.PI) * 0.015,
        active: true,
      }
    case 'smug':
      return {
        x: 0,
        y: -Math.sin(t * Math.PI) * 6,
        rotation: Math.sin(t * Math.PI * 2) * 0.015 * decay,
        scaleMul: 1 + Math.sin(t * Math.PI) * 0.02,
        active: true,
      }
    default:
      return { x: 0, y: 0, rotation: 0, scaleMul: 1, active: false }
  }
}
