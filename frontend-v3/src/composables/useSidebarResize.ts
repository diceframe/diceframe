import { onBeforeUnmount, ref, type Ref } from 'vue'

export interface UseSidebarResizeOptions {
  initialWidth?: number
  minWidth?: number
  maxWidth?: number
  side: Ref<'left' | 'right'>
}

export function useSidebarResize(options: UseSidebarResizeOptions) {
  const minWidth = options.minWidth ?? 250
  const maxWidth = options.maxWidth ?? 460
  const width = ref(options.initialWidth ?? 316)

  let resizing = false
  let cleanup: (() => void) | null = null

  function stopResize() {
    cleanup?.()
    cleanup = null
  }

  function startResize(e: PointerEvent) {
    stopResize()
    resizing = true
    const startX = e.clientX
    const startW = width.value

    const onMove = (ev: PointerEvent) => {
      if (!resizing) return
      const delta = options.side.value === 'left' ? ev.clientX - startX : startX - ev.clientX
      width.value = Math.max(minWidth, Math.min(maxWidth, startW + delta))
    }

    const onUp = () => {
      resizing = false
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onUp)
      cleanup = null
    }

    cleanup = onUp
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onUp)
  }

  onBeforeUnmount(stopResize)

  return { width, startResize, stopResize }
}
