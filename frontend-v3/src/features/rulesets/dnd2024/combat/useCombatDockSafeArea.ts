import { nextTick, onBeforeUnmount, watch, type Ref } from 'vue'

/** CSS custom property carrying the occupied bottom safe area in px. */
export const COMBAT_DOCK_SAFE_BOTTOM_VAR = '--combat-dock-safe-bottom'

export interface CombatDockSafeAreaOptions {
  /** Whether the measured layout is mounted (e.g. fullscreen stage). */
  active: () => boolean
  /** Element whose height defines the floating dock. */
  dock: Ref<HTMLElement | null>
  /** Element that receives the CSS custom property. */
  target: Ref<HTMLElement | null>
  /** Gap between the dock and the viewport bottom, in px (default 12). */
  gap?: number
  /** Custom property name; defaults to {@link COMBAT_DOCK_SAFE_BOTTOM_VAR}. */
  property?: string
}

/**
 * Measures the floating combat dock and writes the occupied bottom safe area
 * (`dock height + gap`) to a CSS custom property on the stage root. Consumers
 * (theater roster padding, fullscreen grid viewport) reserve exactly that
 * much bottom space.
 */
export function useCombatDockSafeArea(options: CombatDockSafeAreaOptions) {
  const {
    active,
    dock,
    target,
    gap = 12,
    property = COMBAT_DOCK_SAFE_BOTTOM_VAR,
  } = options
  let observer: ResizeObserver | null = null
  let generation = 0

  function disconnectObserver(): void {
    if (!observer) return
    observer.disconnect()
    observer = null
  }

  function syncSafeArea(): void {
    const height = dock.value?.getBoundingClientRect().height || 0
    // Before layout (hidden/transitioning) keep the CSS fallback instead of
    // writing a bogus minimal safe area.
    if (height <= 0) return
    target.value?.style.setProperty(property, `${Math.ceil(height) + gap}px`)
  }

  async function attach(mine: number): Promise<void> {
    disconnectObserver()
    await nextTick()
    if (mine !== generation || !active()) return
    const element = dock.value
    if (!element) return
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => syncSafeArea())
      observer.observe(element)
    }
    syncSafeArea()
  }

  watch(active, open => {
    // Generation token invalidates any in-flight attach from a rapid toggle,
    // so true -> false -> true never leaves an undisconnected observer.
    const mine = ++generation
    disconnectObserver()
    if (!open) return
    void attach(mine)
  }, { immediate: true })

  onBeforeUnmount(() => {
    generation += 1
    disconnectObserver()
  })

  return { syncSafeArea, disconnectObserver }
}
