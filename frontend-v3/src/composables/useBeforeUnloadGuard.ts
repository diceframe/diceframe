import { onBeforeUnmount, onMounted, type Ref } from 'vue'

/**
 * Registers a window `beforeunload` confirmation prompt whenever `enabled` is true,
 * and ensures the listener is removed when the component unmounts.
 */
export function useBeforeUnloadGuard(enabled: Readonly<Ref<boolean>>) {
  function onBeforeUnload(event: BeforeUnloadEvent) {
    if (!enabled.value) return
    event.preventDefault()
    event.returnValue = ''
  }

  onMounted(() => {
    window.addEventListener('beforeunload', onBeforeUnload)
  })

  onBeforeUnmount(() => {
    window.removeEventListener('beforeunload', onBeforeUnload)
  })
}
