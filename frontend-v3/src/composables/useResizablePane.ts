import { onBeforeUnmount, ref } from 'vue'

export interface UseResizablePaneOptions {
  storageKey: string
  defaultWidth: number
  minWidth: number
  maxWidth: number
}

/**
 * Pointer-driven right-side pane resizer with localStorage persistence and
 * automatic unmount listener cleanup.
 */
export function useResizablePane(opts: UseResizablePaneOptions) {
  function readStored(): number {
    try {
      const n = Number(localStorage.getItem(opts.storageKey))
      if (Number.isFinite(n) && n >= opts.minWidth && n <= opts.maxWidth) return Math.round(n)
    } catch { /* ignore */ }
    return opts.defaultWidth
  }

  const width = ref(readStored())
  const dragging = ref(false)
  let cleanup: (() => void) | null = null

  function startResize(e: PointerEvent) {
    e.preventDefault()
    cleanup?.()
    dragging.value = true
    const startX = e.clientX
    const startW = width.value
    const onMove = (ev: PointerEvent) => {
      width.value = Math.max(opts.minWidth, Math.min(opts.maxWidth, Math.round(startW - (ev.clientX - startX))))
    }
    const onUp = () => {
      dragging.value = false
      try { localStorage.setItem(opts.storageKey, String(width.value)) } catch { /* ignore */ }
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onUp)
      cleanup = null
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onUp)
    cleanup = onUp
  }

  onBeforeUnmount(() => {
    cleanup?.()
  })

  return { width, dragging, startResize }
}
