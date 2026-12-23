import { onBeforeUnmount, onMounted } from 'vue'
import { useTownStore } from '../store'

export function useTownHudHotkeys(options: { onEscape: () => void }) {
  const store = useTownStore()

  function onHotkeys(e: KeyboardEvent) {
    const tag = (e.target as HTMLElement | null)?.tagName
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
    if (e.key === '1') {
      store.toggleAvatarMode()
    } else if (e.key === '2') {
      store.openDiceCheck()
    } else if (e.key === '3') {
      store.worldForgeOpen = !store.worldForgeOpen
    } else if (e.key === '4') {
      store.godDirectorOpen = !store.godDirectorOpen
    } else if (e.key === '5') {
      store.dfImportOpen = !store.dfImportOpen
    } else if (e.key === '6') {
      store.worldIntroOpen = !store.worldIntroOpen
    } else if (e.key.toLowerCase() === 'e' && store.avatarMode && store.nearbyInteractable) {
      e.preventDefault()
      const near = store.nearbyInteractable
      if (near.targetType === 'npc') {
        store.openDialogue(near.targetId)
      } else {
        store.openDiceCheck({ targetType: 'object', targetId: near.targetId, name: near.name })
      }
    } else if (e.key === 'Escape') {
      options.onEscape()
    }
  }

  onMounted(() => window.addEventListener('keydown', onHotkeys))
  onBeforeUnmount(() => window.removeEventListener('keydown', onHotkeys))
}
