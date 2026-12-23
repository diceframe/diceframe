import { computed, ref, type ComputedRef, type Ref } from 'vue'
import { useUnsavedGuard } from '@/composables'

export interface CardEditorDraftGuardOptions {
  /** Serialized snapshot of all editable draft fields. */
  snapshot: () => string
  /** Whether the editor modal currently has a draft loaded. */
  active: Readonly<Ref<boolean>>
}

export interface CardEditorDraftGuard {
  isDirty: ComputedRef<boolean>
  /** Record the current draft as the clean baseline (call after hydrating a card). */
  captureBaseline: () => void
  /**
   * Refresh the baseline after auto-fill defaults if the draft was pristine
   * when `previousSnapshot` was captured. Callers must verify that no user edit
   * happened while async defaults were in flight before calling.
   */
  syncBaselineIfPristine: (previousSnapshot: string) => void
  /** Confirm discarding dirty edits before closing the modal. */
  confirmClose: () => Promise<boolean>
}

/**
 * Baseline tracking + unsaved guard for the character card editor modal.
 * Keeps dirty detection stable across async rule-schema defaults.
 */
export function useCardEditorDraftGuard(options: CardEditorDraftGuardOptions): CardEditorDraftGuard {
  const baseline = ref('')

  const isDirty = computed(() => {
    if (!options.active.value || baseline.value === '') return false
    return options.snapshot() !== baseline.value
  })

  function captureBaseline() {
    baseline.value = options.snapshot()
  }

  function syncBaselineIfPristine(previousSnapshot: string) {
    if (baseline.value !== '' && baseline.value === previousSnapshot) {
      baseline.value = options.snapshot()
    }
  }

  const unsaved = useUnsavedGuard({
    isDirty,
    active: options.active,
    beforeUnload: true,
    routeLeave: true,
  })

  return {
    isDirty,
    captureBaseline,
    syncBaselineIfPristine,
    confirmClose: () => unsaved.confirmLeave({ reason: 'close' }),
  }
}
