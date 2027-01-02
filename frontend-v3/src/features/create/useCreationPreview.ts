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

export interface StaleDiffEntry {
  id?: string
  change: string
  expected_version?: string
  actual_version?: string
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
  explicit_create_enabled?: boolean
  error_code?: string
  error?: string
}

export interface BuilderContextResponse {
  ok: boolean
  context_id?: string
  selection_revision?: string
  error_code?: string
  error?: string
}

export type PreviewFetcher = (
  payload: GameCreationPreviewRequest,
  options?: { signal?: AbortSignal },
) => Promise<GameCreationPreviewResponse>

export type BuilderContextFetcher = (
  ruleId: string,
  payload: GameCreationPreviewRequest,
  options?: { signal?: AbortSignal },
) => Promise<BuilderContextResponse>

export interface UseCreationPreviewOptions {
  ruleId: Readonly<Ref<string>>
  worldId: Readonly<Ref<string>>
  adventureId: Readonly<Ref<string>>
  adventureSourceKind?: Readonly<Ref<string>>
  adventureSourceId?: Readonly<Ref<string>>
  requestedModules: Readonly<Ref<string[]>>
  language?: Readonly<Ref<string>>
  /** Client gate: must also agree with server ``explicit_create_enabled``. */
  explicitCreateEnabled?: boolean
  fetcher?: PreviewFetcher
  builderContextFetcher?: BuilderContextFetcher
}

const KEEP_DRAFT_CODES = new Set([
  'MODULE_SELECTION_STALE',
  'MODULE_SELECTION_BLOCKED',
  'MODULE_SELECTION_REFERENCE_OUTSIDE_SCOPE',
])

export const BUILDER_CONTEXT_STALE_CODES = new Set([
  'context_stale',
  'context_not_found',
  'context_expired',
  'context_owner_mismatch',
])

export function isBuilderContextStaleError(error: unknown): boolean {
  return error instanceof ApiError && Boolean(error.code && BUILDER_CONTEXT_STALE_CODES.has(error.code))
}

export function builderContextErrorPayload(error: unknown): Record<string, unknown> {
  if (!(error instanceof ApiError)) return {}
  return {
    ...(error.data || {}),
    ...(error.code ? { error_code: error.code } : {}),
    error: error.message,
  }
}

function canonicalizeValue(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonicalizeValue)
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    const out: Record<string, unknown> = {}
    for (const key of Object.keys(record).sort()) {
      if (key === 'creation_request_id') continue
      const child = record[key]
      if (child !== undefined) out[key] = canonicalizeValue(child)
    }
    return out
  }
  return value
}

export function stablePayloadFingerprint(payload: Record<string, unknown>): string {
  return JSON.stringify(canonicalizeValue(payload))
}

function isLegacyUnsupportedStatus(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 404 || error.status === 405 || error.status === 501)
}

function normalizedModules(raw: string[] | undefined): string[] {
  return [...new Set((raw || []).map(item => String(item || '').trim()).filter(Boolean))].sort()
}

function makeRequestId(): string {
  const random = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID().replace(/-/g, '')
    : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`
  return `creq_${random}`
}

export function useCreationPreview(options: UseCreationPreviewOptions) {
  const fetcher: PreviewFetcher = options.fetcher
    || ((payload, opts) => api<GameCreationPreviewResponse>('/games/creation-preview', {
      method: 'POST',
      body: JSON.stringify(payload),
      ...(opts?.signal ? { signal: opts.signal } : {}),
    }))
  const contextFetcher: BuilderContextFetcher = options.builderContextFetcher
    || ((ruleId, payload, opts) => api<BuilderContextResponse>(`/rules/${encodeURIComponent(ruleId)}/builder-context`, {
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
  const creationRequestId = ref('')
  const creationRequestFingerprint = ref('')
  const builderContextId = ref('')
  const staleDiffs = ref<StaleDiffEntry[]>([])
  const errorMessage = ref('')

  let requestSeq = 0
  let activeController: AbortController | null = null
  let contextSeq = 0
  let contextSignature = ''

  const currentSignature = computed(() => JSON.stringify([
    String(options.ruleId.value || '').trim(),
    String(options.worldId.value || '').trim(),
    String(options.adventureId.value || '').trim(),
    String(options.adventureSourceKind?.value || '').trim(),
    String(options.adventureSourceId?.value || '').trim(),
    normalizedModules(options.requestedModules.value),
    String(options.language?.value || '').trim(),
  ]))

  const serverExplicitCreateEnabled = computed(() => preview.value?.explicit_create_enabled === true)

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

  function clearBuilderContext() {
    contextSeq += 1
    contextSignature = ''
    builderContextId.value = ''
  }

  function rotateCreationRequestId() {
    creationRequestId.value = ''
    creationRequestFingerprint.value = ''
  }

  function clearPreviewState() {
    abortInFlight()
    clearBuilderContext()
    preview.value = null
    previewSignature.value = ''
    confirmedRevision.value = ''
    rotateCreationRequestId()
    staleDiffs.value = []
    errorMessage.value = ''
  }

  function buildRequestPayload(rule: string): GameCreationPreviewRequest {
    return {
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
  }

  watch(currentSignature, (nextSig) => {
    if (previewSignature.value && previewSignature.value !== nextSig) {
      confirmedRevision.value = ''
      rotateCreationRequestId()
      clearBuilderContext()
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

    try {
      const response = await fetcher(buildRequestPayload(rule), { signal: controller.signal })
      if (seq !== requestSeq || controller.signal.aborted || sig !== currentSignature.value) {
        return null
      }
      if (!response || response.ok === false) {
        preview.value = null
        previewSignature.value = ''
        confirmedRevision.value = ''
        rotateCreationRequestId()
        clearBuilderContext()
        errorMessage.value = String(response?.error || response?.error_code || 'preview_failed')
        return null
      }
      supportStatus.value = 'supported'
      preview.value = response
      previewSignature.value = sig
      staleDiffs.value = []
      if (confirmedRevision.value !== response.selection_revision) {
        confirmedRevision.value = ''
        rotateCreationRequestId()
        clearBuilderContext()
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
    if (confirmedRevision.value !== preview.value.selection_revision) {
      rotateCreationRequestId()
      clearBuilderContext()
    }
    confirmedRevision.value = preview.value.selection_revision
    staleDiffs.value = []
    return true
  }

  async function openBuilderContext(force = false): Promise<string> {
    if (!explicitCreateEnabled || !serverExplicitCreateEnabled.value || !isConfirmed.value) return ''
    const rule = String(options.ruleId.value || '').trim()
    if (!rule) return ''
    const sig = currentSignature.value
    if (!force && builderContextId.value && contextSignature === sig) {
      return builderContextId.value
    }
    const seq = ++contextSeq
    try {
      const res = await contextFetcher(rule, buildRequestPayload(rule))
      if (seq !== contextSeq || sig !== currentSignature.value || !res?.ok || !res.context_id) {
        return ''
      }
      contextSignature = sig
      builderContextId.value = String(res.context_id)
      return builderContextId.value
    } catch {
      return ''
    }
  }

  function handleBuilderContextFailure(raw: Record<string, unknown> | null | undefined): boolean {
    if (!raw || typeof raw !== 'object') return false
    const code = String(raw.error_code || raw.code || '')
    if (!raw.keep_draft && !BUILDER_CONTEXT_STALE_CODES.has(code)) return false
    confirmedRevision.value = ''
    rotateCreationRequestId()
    clearBuilderContext()
    staleDiffs.value = Array.isArray(raw.diffs) ? (raw.diffs as StaleDiffEntry[]) : []
    errorMessage.value = String(raw.error || code)
    return true
  }

  function handleCreateFailure(raw: Record<string, unknown> | null | undefined): boolean {
    if (!raw || typeof raw !== 'object') return false
    const code = String(raw.error_code || raw.code || '')
    if (code === 'MODULE_SELECTION_REQUEST_CONFLICT') {
      rotateCreationRequestId()
      if (!raw.keep_draft) {
        errorMessage.value = String(raw.error || code)
        return true
      }
    }
    if (!raw.keep_draft && !KEEP_DRAFT_CODES.has(code)) return false
    confirmedRevision.value = ''
    rotateCreationRequestId()
    clearBuilderContext()
    staleDiffs.value = Array.isArray(raw.diffs) ? (raw.diffs as StaleDiffEntry[]) : []
    errorMessage.value = String(raw.error || code)
    return true
  }

  function resetAfterSuccess() {
    rotateCreationRequestId()
    confirmedRevision.value = ''
    staleDiffs.value = []
    clearBuilderContext()
  }

  /**
   * Negotiated create payload fields. Emits fields ONLY when the client flag,
   * server ``explicit_create_enabled``, and user confirmation all agree.
   * Reuses ``creation_request_id`` only while the complete submission
   * fingerprint (excluding the request id itself) is unchanged.
   */
  function selectionPayloadForCreate(submitFingerprint?: string): Record<string, unknown> {
    if (
      !explicitCreateEnabled
      || !serverExplicitCreateEnabled.value
      || supportStatus.value !== 'supported'
      || !isConfirmed.value
    ) {
      return {}
    }
    const fp = String(submitFingerprint || currentSignature.value)
    if (!creationRequestId.value || creationRequestFingerprint.value !== fp) {
      creationRequestId.value = makeRequestId()
      creationRequestFingerprint.value = fp
    }
    return {
      module_selection: {
        schema_version: MODULE_SELECTION_SCHEMA_VERSION,
        requested: normalizedModules(options.requestedModules.value),
      },
      selection_revision: confirmedRevision.value,
      creation_request_id: creationRequestId.value,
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
    creationRequestId,
    builderContextId,
    staleDiffs,
    errorMessage,
    serverExplicitCreateEnabled,
    canConfirm,
    isConfirmed,
    needsReconfirm,
    runPreview,
    confirmPreview,
    openBuilderContext,
    handleBuilderContextFailure,
    handleCreateFailure,
    rotateCreationRequestId,
    resetAfterSuccess,
    clearBuilderContext,
    clearPreviewState,
    selectionPayloadForCreate,
  }
}

export type CreationPreviewController = ReturnType<typeof useCreationPreview>
