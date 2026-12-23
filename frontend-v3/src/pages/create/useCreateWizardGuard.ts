import { computed, nextTick, ref, watch, type ComputedRef, type Ref } from 'vue'
import { useUnsavedGuard, type UseUnsavedGuardReturn } from '@/composables'
import { clearCreateWizardDraft } from '@/features/create/createDraftStorage'

export interface CreateWizardDraftGuard {
  isDirty: ComputedRef<boolean>
  guard: UseUnsavedGuardReturn
  /** Capture the restored/defaulted wizard state as the clean baseline. */
  captureBaseline: () => void
  /** Allow navigation after a successful launch without prompting. */
  allowLeave: () => void
}

/**
 * Unsaved-edit protection for the create wizard.
 * The wizard auto-saves its draft locally; this guard prompts before route/browser
 * exit once the user has changed the restored/defaulted state.
 */
export function useCreateWizardDraftGuard(
  snapshot: () => string,
  ready: Readonly<Ref<boolean>>,
): CreateWizardDraftGuard {
  const baseline = ref('')
  const bypass = ref(false)
  const isDirty = computed(() => !bypass.value && baseline.value !== '' && snapshot() !== baseline.value)
  const guard = useUnsavedGuard({
    isDirty,
    bypass,
    discard: () => { clearCreateWizardDraft() },
    beforeUnload: true,
    routeLeave: true,
  })

  function captureBaseline() {
    if (!ready.value) return
    baseline.value = snapshot()
  }

  watch(ready, (isReady) => {
    if (isReady) void nextTick(captureBaseline)
  }, { immediate: true })

  return {
    isDirty,
    guard,
    captureBaseline,
    allowLeave: () => { bypass.value = true },
  }
}
