/**
 * Delegated pointer physics for opted-in surfaces:
 * - `.df-motion-card`: size-clamped 3D tilt (`--rx`, `--ry`) + cursor sheen (`--mx`, `--my`, `--sheen`)
 * - `.df-motion-magnet`: subtle magnetic pull (`--mgx`, `--mgy`) + sheen
 * - `.df-motion-press`: pointer-origin ripple (`--rpx`, `--rpy`, `data-rippling`)
 *
 * Writes CSS custom properties directly inside requestAnimationFrame so pointer
 * motion never triggers Vue reactivity or component re-renders.
 */

const PHYSICS = '.df-motion-magnet, .df-motion-card'
const PRESSABLE = '.df-motion-magnet, .df-motion-press'

let installed = false

function lowEffects(): boolean {
  return document.documentElement.dataset.effects === 'low'
}

function rest(el: HTMLElement): void {
  el.style.setProperty('--rx', '0deg')
  el.style.setProperty('--ry', '0deg')
  el.style.setProperty('--mgx', '0px')
  el.style.setProperty('--mgy', '0px')
  el.style.setProperty('--sheen', '0')
}

export function installPointerMotion(): void {
  if (installed || typeof window === 'undefined' || typeof document === 'undefined') return
  if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  installed = true

  const fineHover = typeof window.matchMedia === 'function'
    ? window.matchMedia('(hover: hover) and (pointer: fine)')
    : null
  let current: HTMLElement | null = null
  let pending: PointerEvent | null = null
  let frame = 0

  const apply = () => {
    frame = 0
    const event = pending
    pending = null
    if (!event || !fineHover?.matches || lowEffects()) {
      if (current) rest(current)
      current = null
      return
    }
    const target = event.target instanceof Element ? event.target.closest<HTMLElement>(PHYSICS) : null
    if (current && current !== target) rest(current)
    current = target
    if (!target || target.matches(':disabled, [aria-disabled="true"]')) return
    const box = target.getBoundingClientRect()
    if (!box.width || !box.height) return

    const dx = Math.max(-0.5, Math.min(0.5, (event.clientX - box.left) / box.width - 0.5))
    const dy = Math.max(-0.5, Math.min(0.5, (event.clientY - box.top) / box.height - 0.5))
    target.style.setProperty('--mx', `${((dx + 0.5) * 100).toFixed(1)}%`)
    target.style.setProperty('--my', `${((dy + 0.5) * 100).toFixed(1)}%`)
    target.style.setProperty('--sheen', '1')

    if (target.classList.contains('df-motion-card')) {
      const tilt = Number(target.dataset.tilt) || Math.max(2.2, Math.min(6.5, 1300 / Math.max(box.width, box.height)))
      target.style.setProperty('--ry', `${(dx * tilt).toFixed(2)}deg`)
      target.style.setProperty('--rx', `${(-dy * tilt * 0.8).toFixed(2)}deg`)
    } else {
      target.style.setProperty('--mgx', `${(dx * 3.5).toFixed(2)}px`)
      target.style.setProperty('--mgy', `${(dy * 2.5).toFixed(2)}px`)
    }
  }

  window.addEventListener(
    'pointermove',
    (event) => {
      pending = event
      if (!frame) frame = window.requestAnimationFrame(apply)
    },
    { passive: true },
  )

  document.addEventListener('pointerleave', () => {
    if (current) rest(current)
    current = null
  })

  window.addEventListener(
    'pointerdown',
    (event) => {
      if (lowEffects()) return
      const el = event.target instanceof Element ? event.target.closest<HTMLElement>(PRESSABLE) : null
      if (!el || el.matches(':disabled, [aria-disabled="true"]')) return
      const box = el.getBoundingClientRect()
      el.style.setProperty('--rpx', `${(event.clientX - box.left).toFixed(0)}px`)
      el.style.setProperty('--rpy', `${(event.clientY - box.top).toFixed(0)}px`)
      el.removeAttribute('data-rippling')
      void el.offsetWidth
      el.setAttribute('data-rippling', '')
    },
    { passive: true },
  )
}
