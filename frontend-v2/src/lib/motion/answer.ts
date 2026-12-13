/**
 * Global delegated tactile physics ("everything answers the hand").
 * Uses the Web Animations API on independent `translate` and `scale`
 * properties so it never conflicts with component-owned `transform` or CSS
 * transitions, and requires zero changes to individual components.
 */

const INTERACTIVE =
  'button, [role="button"], a[href], summary, [role="tab"], [role="menuitem"], [role="switch"], [data-motion]'
const SKIP =
  '.df-motion-magnet, .df-motion-card, [data-no-motion], [data-no-motion] *, .n-base-selection, .n-slider-handle'
const ACTIVATED = '[aria-pressed="true"], [aria-checked="true"], [aria-selected="true"]'

const SPRING = 'cubic-bezier(0.34, 1.56, 0.64, 1)'
const SNAP = 'cubic-bezier(0.3, 0, 0.5, 1)'

interface HeldAnimations {
  lift?: Animation
  press?: Animation
}

const held = new WeakMap<HTMLElement, HeldAnimations>()
let installed = false

function lowEffects(): boolean {
  return document.documentElement.dataset.effects === 'low'
}

function findCandidate(target: EventTarget | null): HTMLElement | null {
  if (!(target instanceof Element)) return null
  const el = target.closest(INTERACTIVE)
  if (!(el instanceof HTMLElement)) return null
  if (el.matches(SKIP) || el.matches(':disabled, [aria-disabled="true"]')) return null
  return el
}

function isPropertyFree(el: HTMLElement, property: 'translate' | 'scale'): boolean {
  const style = getComputedStyle(el)
  if (style.display === 'inline' || style.display === 'contents') return false
  const value = style.getPropertyValue(property).trim()
  return value === 'none' || value === ''
}

function pressDepth(el: HTMLElement): number {
  const size = Math.max(el.offsetWidth, el.offsetHeight)
  if (size > 520) return 0.992
  if (size > 260) return 0.98
  return 0.955
}

export function installAnswering(): void {
  if (installed || typeof window === 'undefined' || typeof document === 'undefined') return
  if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  if (typeof Element === 'undefined' || typeof Element.prototype.animate !== 'function') return
  installed = true

  const fineHover = typeof window.matchMedia === 'function'
    ? window.matchMedia('(hover: hover) and (pointer: fine)')
    : null
  let lifted: HTMLElement | null = null
  let pressed: HTMLElement | null = null

  const settleLift = (el: HTMLElement) => {
    const state = held.get(el)
    if (!state?.lift) return
    state.lift.cancel()
    state.lift = undefined
    if (el.isConnected) {
      el.animate([{ translate: '0 -1.5px' }, { translate: '0 0' }], { duration: 280, easing: SPRING })
    }
  }

  document.addEventListener(
    'pointerover',
    (event) => {
      if (!fineHover?.matches || lowEffects()) return
      const el = findCandidate(event.target)
      if (el === lifted) return
      if (lifted) settleLift(lifted)
      lifted = null
      if (!el || !isPropertyFree(el, 'translate')) return
      lifted = el
      const state = held.get(el) ?? {}
      state.lift = el.animate([{ translate: '0 0' }, { translate: '0 -1.5px' }], {
        duration: 165,
        easing: SNAP,
        fill: 'forwards',
      })
      held.set(el, state)
    },
    { passive: true },
  )

  document.addEventListener('pointerleave', () => {
    if (lifted) settleLift(lifted)
    lifted = null
  })

  const releasePress = () => {
    const el = pressed
    pressed = null
    if (!el) return
    const state = held.get(el)
    const sunk = pressDepth(el)
    state?.press?.cancel()
    if (state) state.press = undefined
    if (el.isConnected) {
      el.animate([{ scale: String(sunk) }, { scale: '1.02' }, { scale: '1' }], {
        duration: 340,
        easing: SPRING,
      })
    }
  }

  window.addEventListener(
    'pointerdown',
    (event) => {
      if (event.button !== 0 || lowEffects()) return
      const el = findCandidate(event.target)
      if (!el || !isPropertyFree(el, 'scale')) return
      pressed = el
      const state = held.get(el) ?? {}
      state.press?.cancel()
      state.press = el.animate([{ scale: '1' }, { scale: String(pressDepth(el)) }], {
        duration: 105,
        easing: SNAP,
        fill: 'forwards',
      })
      held.set(el, state)
    },
    { passive: true },
  )

  window.addEventListener('pointerup', releasePress, { passive: true })
  window.addEventListener('pointercancel', releasePress, { passive: true })

  document.addEventListener(
    'click',
    (event) => {
      if (lowEffects()) return
      const el = findCandidate(event.target)
      if (!el) return
      window.requestAnimationFrame(() => {
        window.requestAnimationFrame(() => {
          if (!el.isConnected || !el.matches(ACTIVATED) || !isPropertyFree(el, 'scale')) return
          el.animate([{ scale: '0.94' }, { scale: '1.04' }, { scale: '1' }], {
            duration: 260,
            easing: SPRING,
          })
        })
      })
    },
    { passive: true },
  )
}
