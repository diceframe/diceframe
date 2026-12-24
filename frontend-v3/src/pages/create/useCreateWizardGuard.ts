import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'
import { useUnsavedGuard, type UseUnsavedGuardReturn } from '@/composables'
import { clearCreateWizardDraft } from '@/features/create/createDraftStorage'

export interface CreateWizardDraftField {
  read: () => unknown
  write: (value: unknown) => void
}

export interface CreateWizardDraftGuard {
  isDirty: ComputedRef<boolean>
  guard: UseUnsavedGuardReturn
  /** Capture the restored/defaulted wizard state as the clean baseline. */
  captureBaseline: () => void
  /** Allow navigation after a successful launch without prompting. */
  allowLeave: () => void
  /**
   * Run a programmatic auto-fill step. Untouched fields absorb the new value
   * into the clean baseline; fields the user already edited keep their value
   * (and stay dirty) instead of being overwritten or swallowed.
   */
  autoFill: <T>(apply: () => T) => T
}

function fieldJson(value: unknown): string {
  return JSON.stringify(value) ?? 'null'
}

/**
 * Unsaved-edit protection for the create wizard.
 * The wizard auto-saves its draft locally; this guard prompts before route/browser
 * exit once the user has changed the restored/defaulted state.
 */
export function useCreateWizardDraftGuard(
  snapshot: () => string,
  ready: Readonly<Ref<boolean>>,
  fields?: CreateWizardDraftField[],
): CreateWizardDraftGuard {
  const baseline = ref('')
  const bypass = ref(false)
  const fieldBaseline = ref<string[]>(fields ? fields.map(field => fieldJson(field.read())) : [])
  let hasFieldBaseline = Boolean(fields)
  const baselineFromFields = () => (fields ? `[${fieldBaseline.value.join(',')}]` : baseline.value)
  const isDirty = computed(() => {
    if (bypass.value) return false
    const current = snapshot()
    if (fields) {
      return hasFieldBaseline && current !== baselineFromFields()
    }
    return baseline.value !== '' && current !== baseline.value
  })
  const guard = useUnsavedGuard({
    isDirty,
    bypass,
    discard: () => { clearCreateWizardDraft() },
    beforeUnload: true,
    routeLeave: true,
  })

  function captureBaseline() {
    if (fields) {
      fieldBaseline.value = fields.map(field => fieldJson(field.read()))
      hasFieldBaseline = true
      return
    }
    if (!ready.value) return
    baseline.value = snapshot()
  }

  function finishAutoFill(
    beforeValues: unknown[],
    beforeJson: string[],
    baselineBefore: string[],
  ) {
    if (!fields) {
      baseline.value = snapshot()
      return
    }
    fields.forEach((field, index) => {
      const afterValue = field.read()
      const afterJson = fieldJson(afterValue)
      if (afterJson === beforeJson[index]) return
      const wasClean = !hasFieldBaseline || beforeJson[index] === baselineBefore[index]
      if (wasClean) {
        fieldBaseline.value[index] = afterJson
      } else {
        field.write(beforeValues[index])
      }
    })
    hasFieldBaseline = true
  }

  function autoFill<T>(apply: () => T): T {
    const beforeValues = fields ? fields.map(field => field.read()) : []
    const beforeJson = fields ? beforeValues.map(fieldJson) : []
    const baselineBefore = fields ? [...fieldBaseline.value] : []
    const result = apply()
    if (result && typeof (result as { then?: unknown }).then === 'function') {
      return (result as unknown as Promise<unknown>).then((value) => {
        finishAutoFill(beforeValues, beforeJson, baselineBefore)
        return value
      }, (error) => {
        finishAutoFill(beforeValues, beforeJson, baselineBefore)
        throw error
      }) as T
    }
    finishAutoFill(beforeValues, beforeJson, baselineBefore)
    return result
  }

  if (!fields) {
    watch(ready, (isReady) => {
      if (isReady) captureBaseline()
    }, { immediate: true })
  }

  return {
    isDirty,
    guard,
    captureBaseline,
    allowLeave: () => { bypass.value = true },
    autoFill,
  }
}
