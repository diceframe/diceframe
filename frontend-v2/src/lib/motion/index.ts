import { installAnswering } from './answer'
import { installPills, refreshAllPills } from './pill'
import { installPointerMotion } from './pointer'

export { refreshAllPills }

export function installMotionKit(): void {
  installAnswering()
  installPills()
  installPointerMotion()
}

/**
 * Play a subtle radial theme-arrival pulse on skin switch without blocking
 * interaction. Skipped under low effects or reduced motion.
 */
export function playThemeArrivalPulse(accentColor?: string): void {
  if (typeof window === 'undefined' || typeof document === 'undefined') return
  if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) return
  if (document.documentElement.dataset.effects === 'low') return
  if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

  const canvas = document.createElement('canvas')
  canvas.setAttribute('aria-hidden', 'true')
  canvas.style.cssText = 'position:fixed;inset:0;width:100vw;height:100vh;pointer-events:none;z-index:9998;'
  document.body.appendChild(canvas)

  const ctx = canvas.getContext('2d')
  if (!ctx) {
    canvas.remove()
    return
  }

  const dpr = Math.min(window.devicePixelRatio || 1, 1.5)
  canvas.width = Math.ceil(window.innerWidth * dpr)
  canvas.height = Math.ceil(window.innerHeight * dpr)
  ctx.scale(dpr, dpr)

  const color = accentColor
    || getComputedStyle(document.documentElement).getPropertyValue('--df-accent').trim()
    || '#c7a362'
  const cx = window.innerWidth * 0.84
  const cy = 60
  const maxR = Math.hypot(window.innerWidth, window.innerHeight)
  const duration = 640
  const start = performance.now()

  const tick = (now: number) => {
    const p = Math.min(1, (now - start) / duration)
    const eased = 1 - Math.pow(1 - p, 3)
    ctx.clearRect(0, 0, window.innerWidth, window.innerHeight)
    ctx.save()
    ctx.strokeStyle = color
    ctx.lineWidth = Math.max(1.2, (1 - p) * 16)
    ctx.globalAlpha = (1 - p) * 0.45
    ctx.beginPath()
    ctx.arc(cx, cy, eased * maxR, 0, Math.PI * 2)
    ctx.stroke()
    ctx.restore()
    if (p < 1) {
      window.requestAnimationFrame(tick)
    } else {
      canvas.remove()
    }
  }
  window.requestAnimationFrame(tick)
}
