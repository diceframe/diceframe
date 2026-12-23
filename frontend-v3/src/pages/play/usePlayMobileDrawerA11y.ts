import { computed, ref, type Ref } from 'vue'
import { useOverlayA11y } from '@/composables'

/**
 * Dialog semantics + Esc/focus handling for the Play mobile drawer.
 * Desktop keeps the static sidebar without dialog attrs or a focus trap.
 */
export function usePlayMobileDrawerA11y(
  open: Ref<boolean>,
  isMdUp: Readonly<Ref<boolean>>,
  label: () => string,
) {
  const drawerEl = ref<HTMLElement | null>(null)
  const isDialogOpen = computed(() => open.value && !isMdUp.value)
  useOverlayA11y({
    active: isDialogOpen,
    container: drawerEl,
    onClose: () => { open.value = false },
    trapFocus: true,
  })
  const dialogAttrs = computed(() => (
    isDialogOpen.value
      ? { role: 'dialog', 'aria-modal': true, 'aria-label': label(), tabindex: -1 }
      : {}
  ))
  return { drawerEl, isDialogOpen, dialogAttrs }
}
