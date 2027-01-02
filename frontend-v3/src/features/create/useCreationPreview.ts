import { computed, onScopeDispose, ref, watch, type Ref } from 'vue'
import { ApiError } from '@/api/apiError'
import { api } from '@/api/client'

export const MODULE_SELECTION_SCHEMA_VERSION = 1

export type PreviewSupportStatus = 'unknown' | 'supported' | 'unsupported'

export interface PreviewModuleEntry {
  id: string
  reason: string
  required_by?: string[]
  version?: string
}

export interface PreviewBlockerEntry {
  code: string
  package_id?: string
  detail?: string
}

export interface GameCreationPreviewRequest {
  rule_id: string
  language?: string
  world_id?: string
  adventure_id?: string
  adventure_source_kind?: string
  adventure_source_id?: string
  module_selection: {
    schema_version: number
    requested: string[]
  }
}

export interface GameCreationPreviewResponse {
  ok: boolean
  resolved_runtime?: { id: string; version: number }
  ordered_modules?: PreviewModuleEntry[]
  blockers?: PreviewBlockerEntry[]
  warnings?: string[]
  adventure?: { id: string; source_kind: string; source_id: string } | null
  selection_revision?: string
  viewer_scope?: 'gm' | 'player'
  can_continue?: boolean
  error_code?: string
  error?: string
}

export type PreviewFetcher = (
  payload: GameCreationPreviewRequest,
  options?: { signal?: AbortSignal },
) => Promise<GameCreationPreviewResponse>

export interface UseCreationPreviewOptions {
  ruleId: Readonly<Ref<string>>
  worldId: Readonly<Ref<string>>
  adventureId: Readonly<Ref<string>>
  adventureSourceKind?: Readonly<Ref<string>>
  adventureSourceId?: Readonly<Ref<string>>
  requestedModules: Readonly<Ref<string[]>>
  language?: Readonly<Ref<string>>
  /** Explicit creation stays disabled by default until E02 opens create writes. */
  explicitCreateEnabled?: boolean
  fetcher?: PreviewFetcher
}

function isLegacyUnsupportedStatus(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 404 || error.status === 405 || error.status === 501)
}

function normalizedModules(raw: string[] | undefined): string[] {
  return [...new Set((raw || []).map(item => String(item || '').trim()).filter(Boolean))].sort()
}

export function useCreationPreview(options: UseCreationPreviewOptions) {
  const fetcher: PreviewFetcher = options.fetcher
    || ((payload, opts) => api<GameCreationPreviewResponse>('/games/creation-preview', {
      method: 'POST',
      body: JSON.stringify(payload),
      ...(opts?.signal ? { signal: opts.signal } : {}),
    }))
  const explicitCreateEnabled = Boolean(options.explicitCreateEnabled)

  const supportStatus = ref<PreviewSupportStatus>('unknown')
  const loading = ref(false)
  const preview = ref<GameCreationPreviewResponse | null>(null)
  const previewSignature = ref('')
  const confirmedRevision = ref('')
  const errorMessage = ref('')

  let requestSeq = 0
  let activeController: AbortController | null = null

  const currentSignature = computed(() => JSON.stringify([
    String(options.ruleId.value || '').trim(),
    String(options.worldId.value || '').trim(),
    String(options.adventureId.value || '').trim(),
    String(options.adventureSourceKind?.value || '').trim(),
    String(options.adventureSourceId?.value || '').trim(),
    normalizedModules(options.requestedModules.value),
    String(options.language?.value || '').trim(),
  ]))

  const canConfirm = computed(() => Boolean(
    supportStatus.value === 'supported'
    && preview.value?.ok
    && preview.value.can_continue === true
    && !(preview.value.blockers || []).length
    && preview.value.selection_revision
    && previewSignature.value === currentSignature.value,
  ))

  const isConfirmed = computed(() => Boolean(
    confirmedRevision.value
    && preview.value?.selection_revision === confirmedRevision.value
    && previewSignature.value === currentSignature.value,
  ))

  const needsReconfirm = computed(() => Boolean(
    supportStatus.value === 'supported'
    && preview.value !== null
    && (previewSignature.value !== currentSignature.value || !isConfirmed.value),
  ))

  function abortInFlight() {
    if (activeController) {
      activeController.abort()
      activeController = null
    }
  }

  function clearPreviewState() {
    abortInFlight()
    preview.value = null
    previewSignature.value = ''
    confirmedRevision.value = ''
    errorMessage.value = ''
  }

  // Changing any selection input immediately invalidates any prior confirmation
  // and aborts any stale in-flight preview request.
  watch(currentSignature, (nextSig) => {
    if (previewSignature.value && previewSignature.value !== nextSig) {
      confirmedRevision.value = ''
      abortInFlight()
    }
  })

  async function runPreview(): Promise<GameCreationPreviewResponse | null> {
    if (supportStatus.value === 'unsupported') return null
    const rule = String(options.ruleId.value || '').trim()
    if (!rule) return null

    abortInFlight()
    const seq = ++requestSeq
    const sig = currentSignature.value
    const controller = new AbortController()
    activeController = controller
    loading.value = true
    errorMessage.value = ''

    const payload: GameCreationPreviewRequest = {
      rule_id: rule,
      language: String(options.language?.value || '').trim(),
      world_id: String(options.worldId.value || '').trim(),
      adventure_id: String(options.adventureId.value || '').trim(),
      adventure_source_kind: String(options.adventureSourceKind?.value || '').trim(),
      adventure_source_id: String(options.adventureSourceId?.value || '').trim(),
      module_selection: {
        schema_version: MODULE_SELECTION_SCHEMA_VERSION,
        requested: normalizedModules(options.requestedModules.value),
      },
    }

    try {
      const response = await fetcher(payload, { signal: controller.signal })
      if (seq !== requestSeq || controller.signal.aborted || sig !== currentSignature.value) {
        return null
      }
      if (!response || response.ok === false) {
        preview.value = null
        previewSignature.value = ''
        confirmedRevision.value = ''
        errorMessage.value = String(response?.error || response?.error_code || 'preview_failed')
        return null
      }
      supportStatus.value = 'supported'
      preview.value = response
      previewSignature.value = sig
      if (confirmedRevision.value !== response.selection_revision) {
        confirmedRevision.value = ''
      }
      return response
    } catch (err: unknown) {
      if (seq !== requestSeq || controller.signal.aborted) {
        return null
      }
      if (isLegacyUnsupportedStatus(err)) {
        supportStatus.value = 'unsupported'
        clearPreviewState()
        return null
      }
      errorMessage.value = err instanceof Error ? err.message : String(err)
      return null
    } finally {
      if (seq === requestSeq) {
        loading.value = false
        if (activeController === controller) activeController = null
      }
    }
  }

  function confirmPreview(): boolean {
    if (!canConfirm.value || !preview.value?.selection_revision) return false
    confirmedRevision.value = preview.value.selection_revision
    return true
  }

  /**
   * Negotiated create payload fields. Always returns `{}` on legacy servers,
   * before confirmation, or while `explicitCreateEnabled` is `false`.
   */
  function selectionPayloadForCreate(): Record<string, unknown> {
    if (!explicitCreateEnabled || supportStatus.value !== 'supported' || !isConfirmed.value) {
      return {}
    }
    return {
      module_selection: {
        schema_version: MODULE_SELECTION_SCHEMA_VERSION,
        requested: normalizedModules(options.requestedModules.value),
      },
      selection_revision: confirmedRevision.value,
    }
  }

  onScopeDispose(() => {
    abortInFlight()
  })

  return {
    supportStatus,
    loading,
    preview,
    confirmedRevision,
    errorMessage,
    canConfirm,
    isConfirmed,
    needsReconfirm,
    runPreview,
    confirmPreview,
    clearPreviewState,
    selectionPayloadForCreate,
  }
}
