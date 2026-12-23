import { nextTick, onBeforeUnmount, watch, type Ref } from 'vue'

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'textarea:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

// Module-level stack of active overlays (bottom → top). When several overlays are open
// (e.g. ContextualGuide over a modal/drawer), only the topmost one consumes Escape / Tab.
const activeOverlayStack: symbol[] = []

export interface OverlayA11yOptions {
  /** Whether the overlay is currently visible. */
  active: Readonly<Ref<boolean>>
  /** Dialog container that receives initial focus. */
  container: Ref<HTMLElement | null>
  /** Called on Escape (when closeOnEsc is enabled). */
  onClose?: () => void
  /** Close on Escape key (default true). */
  closeOnEsc?: boolean
  /** Keep Tab focus cycling inside the container (default false). */
  trapFocus?: boolean
  /** Optional selector for the initial focus target inside the container. */
  initialFocus?: string
  /** Optional focus-return override; defaults to the previously focused element. */
  returnFocus?: () => HTMLElement | null
}

function focusableWithin(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter((el) => {
    if (el.hasAttribute('disabled')) return false
    return el.tabIndex >= 0
  })
}

/**
 * Lightweight dialog/drawer overlay behaviour for hand-rolled fixed layers:
 * Escape close, initial focus into the overlay, and focus restoration on close.
 * Prefer DfModal / Reka for new overlays; this keeps existing layers safe meanwhile.
 */
export function useOverlayA11y(options: OverlayA11yOptions) {
  let previousFocus: HTMLElement | null = null
  let bound = false
  let token: symbol | null = null
  const closeOnEsc = options.closeOnEsc !== false
  const trapFocus = options.trapFocus === true

  function isTopmost(): boolean {
    return token !== null && activeOverlayStack[activeOverlayStack.length - 1] === token
  }

  function onKeydown(event: KeyboardEvent) {
    if (!options.active.value) return
    if (event.isComposing || event.keyCode === 229) return
    if (!isTopmost()) return
    if (event.key === 'Escape' && closeOnEsc && options.onClose) {
      event.preventDefault()
      event.stopPropagation()
      event.stopImmediatePropagation()
      options.onClose()
      return
    }
    if (event.key !== 'Tab' || !trapFocus) return
    const root = options.container.value
    if (!root) return
    const items = focusableWithin(root)
    if (!items.length) {
      event.preventDefault()
      root.focus()
      return
    }
    const first = items[0]!
    const last = items[items.length - 1]!
    const activeEl = typeof document !== 'undefined' ? document.activeElement : null
    const inside = Boolean(activeEl && root.contains(activeEl))
    if (event.shiftKey) {
      if (!inside || activeEl === first) {
        event.preventDefault()
        last.focus()
      }
    } else if (!inside || activeEl === last) {
      event.preventDefault()
      first.focus()
    }
  }

  function activate() {
    if (typeof document === 'undefined') return
    if (token === null) {
      token = Symbol('overlay')
      previousFocus = (document.activeElement as HTMLElement | null) || null
    }
    if (!activeOverlayStack.includes(token)) activeOverlayStack.push(token)
    if (!bound) {
      document.addEventListener('keydown', onKeydown, true)
      bound = true
    }
    void nextTick(() => {
      if (!options.active.value) return
      const root = options.container.value
      if (!root) return
      const target = options.initialFocus ? root.querySelector<HTMLElement>(options.initialFocus) : null
      ;(target || root).focus?.()
    })
  }

  function deactivate() {
    if (bound) {
      document.removeEventListener('keydown', onKeydown, true)
      bound = false
    }
    if (token !== null) {
      const idx = activeOverlayStack.indexOf(token)
      if (idx !== -1) activeOverlayStack.splice(idx, 1)
    }
    const wasActive = token !== null || previousFocus !== null
    if (!wasActive) return
    const restore = options.returnFocus ? options.returnFocus() : previousFocus
    previousFocus = null
    token = null
    if (restore && typeof document !== 'undefined' && document.contains(restore)) {
      restore.focus?.()
    }
  }

  watch(options.active, (isActive) => {
    if (isActive) activate()
    else deactivate()
  }, { immediate: true })

  // Unmounting while active behaves like deactivate: drop from the stack and restore focus.
  onBeforeUnmount(() => {
    deactivate()
    previousFocus = null
    token = null
  })
}
