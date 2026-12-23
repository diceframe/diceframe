import { computed, inject, type ComputedRef, type Ref } from 'vue'
import {
  onBeforeRouteLeave,
  onBeforeRouteUpdate,
  routerKey,
  type RouteLocationNormalized,
} from 'vue-router'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { useBeforeUnloadGuard } from './useBeforeUnloadGuard'

export type UnsavedGuardReason = 'route' | 'update' | 'beforeunload' | 'close' | 'custom'
export type UnsavedGuardChoice = 'save' | 'discard' | 'cancel'

export interface UnsavedGuardPrompt {
  title: string
  content: string
  saveText: string
  discardText: string
  cancelText: string
  canSave: boolean
  reason: UnsavedGuardReason
  detail?: string
}

export type UnsavedGuardConfirm = (prompt: UnsavedGuardPrompt) => Promise<UnsavedGuardChoice> | UnsavedGuardChoice

export interface UnsavedGuardOptions {
  /** Dirty state; prompts only while true (and `active` is true). */
  isDirty: Readonly<Ref<boolean>>
  /** Optional activation gate (e.g. modal is open). Defaults to true. */
  active?: Readonly<Ref<boolean>>
  /** Persistence callback. When provided, the prompt offers a Save action. */
  save?: () => Promise<boolean | void> | boolean | void
  /** Optional availability gate for Save (e.g. a running action would fail silently). */
  canSave?: () => boolean
  /** Called after the user confirms discarding pending edits. */
  discard?: () => void
  /** Temporarily suppress the guard (e.g. right after a successful create/launch). */
  bypass?: Readonly<Ref<boolean>>
  /** Guard browser unload (default true). */
  beforeUnload?: boolean
  /** Guard route leave (default true; only registered when a router is installed). */
  routeLeave?: boolean
  /** Guard in-place route updates (same record, e.g. project id param changes). */
  routeUpdate?: boolean | ((to: RouteLocationNormalized, from: RouteLocationNormalized) => boolean)
  title?: string | ((prompt: UnsavedGuardPrompt) => string)
  content?: string | ((prompt: UnsavedGuardPrompt) => string)
  saveText?: string | ((prompt: UnsavedGuardPrompt) => string)
  discardText?: string | ((prompt: UnsavedGuardPrompt) => string)
  cancelText?: string | ((prompt: UnsavedGuardPrompt) => string)
  /** Custom confirmation UI; defaults to the shared toast prompt. */
  confirm?: UnsavedGuardConfirm
}

export interface UnsavedGuardConfirmOverrides {
  reason?: UnsavedGuardReason
  detail?: string
  title?: string
  content?: string
  saveText?: string
  discardText?: string
  cancelText?: string
  /** Set false to hide the Save action for this specific prompt. */
  offerSave?: boolean
}

export interface UseUnsavedGuardReturn {
  isGuardActive: ComputedRef<boolean>
  /** Prompt (if dirty) and resolve save/discard/cancel semantics. */
  confirmLeave: (overrides?: UnsavedGuardConfirmOverrides) => Promise<boolean>
  /** Run the optional save handler; false when missing or unsuccessful. */
  saveChanges: () => Promise<boolean>
  /** Run the optional discard handler. */
  discardChanges: () => void
}

function resolveText(
  value: string | ((prompt: UnsavedGuardPrompt) => string) | undefined,
  prompt: UnsavedGuardPrompt,
  fallback: string,
): string {
  if (typeof value === 'function') return value(prompt)
  return value || fallback
}

/**
 * Shared unsaved-edit guard built on `useBeforeUnloadGuard`.
 * Adds Vue Router leave/update guards plus confirm / discard / save semantics.
 */
export function useUnsavedGuard(options: UnsavedGuardOptions): UseUnsavedGuardReturn {
  const { t } = useAppLocale()
  const toast = useToastStore()
  // `inject` with a default avoids Vue warnings when a component is mounted without a router.
  const router = inject(routerKey, null)

  const isGuardActive = computed(() => {
    if (!options.isDirty.value) return false
    if (options.active && !options.active.value) return false
    if (options.bypass && options.bypass.value) return false
    return true
  })

  // Reuse the existing beforeunload mechanism instead of adding another listener path.
  useBeforeUnloadGuard(computed(() => isGuardActive.value && options.beforeUnload !== false))

  function buildPrompt(overrides: UnsavedGuardConfirmOverrides = {}): UnsavedGuardPrompt {
    const saveAvailable = Boolean(options.save) && (options.canSave ? options.canSave() : true)
    const canSave = saveAvailable && overrides.offerSave !== false
    const prompt: UnsavedGuardPrompt = {
      title: '',
      content: '',
      saveText: '',
      discardText: '',
      cancelText: '',
      canSave,
      reason: overrides.reason || 'custom',
      detail: overrides.detail,
    }
    prompt.title = overrides.title || resolveText(options.title, prompt, t('unsavedChangesTitle'))
    prompt.content = overrides.content || resolveText(options.content, prompt, t('unsavedChangesBody'))
    prompt.saveText = overrides.saveText || resolveText(options.saveText, prompt, t('saveAction'))
    prompt.discardText = overrides.discardText || resolveText(
      options.discardText,
      prompt,
      canSave ? t('settingsDiscardChanges') : t('leaveWithoutSaving'),
    )
    prompt.cancelText = overrides.cancelText || resolveText(options.cancelText, prompt, t('settingsKeepEditing'))
    return prompt
  }

  async function defaultConfirm(prompt: UnsavedGuardPrompt): Promise<UnsavedGuardChoice> {
    if (prompt.canSave) {
      const choice = await toast.choose({
        title: prompt.title,
        content: prompt.content,
        confirmText: prompt.saveText,
        confirmVariant: 'primary',
        secondaryText: prompt.discardText,
        secondaryVariant: 'danger',
        cancelText: prompt.cancelText,
      })
      if (choice === 'confirm') return 'save'
      if (choice === 'secondary') return 'discard'
      return 'cancel'
    }
    const ok = await toast.confirm({
      title: prompt.title,
      content: prompt.content,
      confirmText: prompt.discardText,
      cancelText: prompt.cancelText,
      danger: true,
    })
    return ok ? 'discard' : 'cancel'
  }

  async function saveChanges(): Promise<boolean> {
    if (!options.save) return false
    try {
      const result = await options.save()
      return result !== false
    } catch {
      return false
    }
  }

  function discardChanges() {
    options.discard?.()
  }

  async function confirmLeave(overrides: UnsavedGuardConfirmOverrides = {}): Promise<boolean> {
    if (!isGuardActive.value) return true
    const prompt = buildPrompt(overrides)
    const choice = await (options.confirm ? options.confirm(prompt) : defaultConfirm(prompt))
    if (choice === 'cancel') return false
    if (choice === 'save') {
      if (!options.save) {
        discardChanges()
        return true
      }
      if (!prompt.canSave) return false
      return saveChanges()
    }
    discardChanges()
    return true
  }

  if (router && options.routeLeave !== false) {
    onBeforeRouteLeave(async () => {
      if (!isGuardActive.value) return true
      return confirmLeave({ reason: 'route' })
    })
  }

  if (router && options.routeUpdate) {
    onBeforeRouteUpdate(async (to, from) => {
      if (!isGuardActive.value) return true
      const matcher = options.routeUpdate
      if (typeof matcher === 'function' && !matcher(to, from)) return true
      return confirmLeave({ reason: 'update' })
    })
  }

  return { isGuardActive, confirmLeave, saveChanges, discardChanges }
}
