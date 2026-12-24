import { computed, onScopeDispose, reactive, watch, type ComputedRef } from 'vue'

const activeOverlays = reactive<symbol[]>([])

/**
 * Stack open modal-tier portals in open order so a later dialog (e.g. an
 * unsaved-changes confirm) always renders above earlier modals regardless of
 * where its Teleport anchor sits in the DOM.
 */
export function useOverlayLayer(
  open: () => boolean,
  baseVar = '--z-modal',
): ComputedRef<Record<string, string> | undefined> {
  const token = Symbol('overlay-layer')
  watch(open, (isOpen) => {
    const index = activeOverlays.indexOf(token)
    if (isOpen && index === -1) activeOverlays.push(token)
    else if (!isOpen && index !== -1) activeOverlays.splice(index, 1)
  }, { immediate: true })
  onScopeDispose(() => {
    const index = activeOverlays.indexOf(token)
    if (index !== -1) activeOverlays.splice(index, 1)
  })
  return computed(() => {
    const index = activeOverlays.indexOf(token)
    if (index < 0) return undefined
    return { zIndex: `calc(var(${baseVar}) + ${index})` }
  })
}
