import { effectScope, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { ApiError, parseErrorData } from '@/api/apiError'
import { withBuilderContextId } from '@/features/rulesets/builderHelper'
import {
  stablePayloadFingerprint,
  useCreationPreview,
  type GameCreationPreviewRequest,
  type GameCreationPreviewResponse,
} from '../useCreationPreview'

function okResponse(overrides: Partial<GameCreationPreviewResponse> = {}): GameCreationPreviewResponse {
  return {
    ok: true,
    resolved_runtime: { id: 'core:dnd2024', version: 1 },
    ordered_modules: [
      { id: 'pack-base', reason: 'dependency', required_by: ['pack-adv'], version: '1.0.0' },
      { id: 'pack-adv', reason: 'requested', version: '1.2.0' },
    ],
    blockers: [],
    warnings: [],
    adventure: { id: 'harbor', source_kind: 'plugin', source_id: 'pack-adv' },
    selection_revision: 'sha256:rev-1',
    viewer_scope: 'gm',
    can_continue: true,
    ...overrides,
  }
}

describe('useCreationPreview (E01)', () => {
  it.each([404, 405, 501])('degrades gracefully on legacy server HTTP %s and never emits new create fields', async (status) => {
    const fetcher = vi.fn(async () => {
      throw new ApiError('not found', status)
    })
    const ruleId = ref('dnd2024')
    const worldId = ref('w1')
    const adventureId = ref('harbor')
    const adventureSourceKind = ref('plugin')
    const adventureSourceId = ref('pack-adv')
    const requested = ref(['pack-adv'])

    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId,
      worldId,
      adventureId,
      adventureSourceKind,
      adventureSourceId,
      requestedModules: requested,
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher,
    }))!

    const res = await preview.runPreview()
    expect(res).toBeNull()
    expect(preview.supportStatus.value).toBe('unsupported')
    expect(preview.preview.value).toBeNull()
    expect(preview.selectionPayloadForCreate()).toEqual({})
    // Subsequent runPreview calls skip the network once unsupported is latched.
    await preview.runPreview()
    expect(fetcher).toHaveBeenCalledTimes(1)
    scope.stop()
  })

  it('aborts prior request and discards late-arriving response on rapid rule/adventure switch', async () => {
    const resolvers: Array<{
      resolve: (v: GameCreationPreviewResponse) => void
      signal?: AbortSignal
    }> = []
    const fetcher = vi.fn((_req: GameCreationPreviewRequest, opts?: { signal?: AbortSignal }) => {
      return new Promise<GameCreationPreviewResponse>((resolve) => {
        resolvers.push({ resolve, signal: opts?.signal })
      })
    })
    const ruleId = ref('dnd2024')
    const worldId = ref('w1')
    const adventureId = ref('adv-old')
    const draftNote = ref('my-existing-character-draft')

    const scope = effectScope()
    const state = scope.run(() => useCreationPreview({
      ruleId,
      worldId,
      adventureId,
      requestedModules: ref([]),
      language: ref('en'),
      fetcher,
    }))!

    const first = state.runPreview()
    adventureId.value = 'adv-new'
    const second = state.runPreview()

    expect(resolvers[0].signal?.aborted).toBe(true)
    expect(resolvers[1].signal?.aborted).toBe(false)

    // Newer response arrives first.
    resolvers[1].resolve(okResponse({
      adventure: { id: 'adv-new', source_kind: 'builtin', source_id: '' },
      selection_revision: 'sha256:rev-new',
    }))
    await second
    expect(state.preview.value?.selection_revision).toBe('sha256:rev-new')

    // Stale response arrives late — MUST be discarded without touching preview or draft.
    resolvers[0].resolve(okResponse({
      adventure: { id: 'adv-old', source_kind: 'builtin', source_id: '' },
      selection_revision: 'sha256:rev-old',
    }))
    await first
    expect(state.preview.value?.selection_revision).toBe('sha256:rev-new')
    expect(state.preview.value?.adventure?.id).toBe('adv-new')
    expect(draftNote.value).toBe('my-existing-character-draft')
    scope.stop()
  })

  it('tracks reasons, blockers, confirmation staleness, and keeps explicit create gated by default', async () => {
    let nextResp = okResponse()
    const fetcher = vi.fn(async () => nextResp)
    const ruleId = ref('dnd2024')
    const worldId = ref('w1')
    const adventureId = ref('harbor')
    const requested = ref(['pack-adv'])

    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId,
      worldId,
      adventureId,
      requestedModules: requested,
      language: ref('en'),
      fetcher,
    }))!

    await preview.runPreview()
    expect(preview.supportStatus.value).toBe('supported')
    expect(preview.preview.value?.ordered_modules?.[0].required_by).toEqual(['pack-adv'])
    expect(preview.confirmPreview()).toBe(true)
    expect(preview.confirmedRevision.value).toBe('sha256:rev-1')
    // Default explicitCreateEnabled is false: UI preview does NOT enable formal explicit creation!
    expect(preview.selectionPayloadForCreate()).toEqual({})

    // Going back and changing rule invalidates confirmed revision and marks stale.
    ruleId.value = 'coc7'
    await Promise.resolve()
    expect(preview.confirmedRevision.value).toBe('')
    expect(preview.needsReconfirm.value).toBe(true)

    // Blocked preview cannot be confirmed.
    nextResp = okResponse({
      can_continue: false,
      blockers: [{ code: 'missing_dependency', package_id: 'pack-x', detail: 'missing pack-x' }],
      selection_revision: 'sha256:rev-blocked',
    })
    await preview.runPreview()
    expect(preview.confirmPreview()).toBe(false)
    expect(preview.confirmedRevision.value).toBe('')
    scope.stop()
  })

  it('emits negotiated module_selection, selection_revision and stable creation_request_id only when server enables it and user confirms', async () => {
    const fetcher = vi.fn(async () => okResponse({
      selection_revision: 'sha256:rev-ok',
      explicit_create_enabled: true,
    }))
    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId: ref('dnd2024'),
      worldId: ref('w1'),
      adventureId: ref('harbor'),
      requestedModules: ref(['pack-adv']),
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher,
    }))!

    await preview.runPreview()
    expect(preview.selectionPayloadForCreate()).toEqual({})
    expect(preview.confirmPreview()).toBe(true)
    const firstPayload = preview.selectionPayloadForCreate()
    expect(firstPayload.module_selection).toEqual({ schema_version: 1, requested: ['pack-adv'] })
    expect(firstPayload.selection_revision).toBe('sha256:rev-ok')
    expect(typeof firstPayload.creation_request_id).toBe('string')
    expect(String(firstPayload.creation_request_id).length).toBeGreaterThan(8)
    // Retrying the same confirmed submit reuses the exact idempotent creation_request_id.
    expect(preview.selectionPayloadForCreate().creation_request_id).toBe(firstPayload.creation_request_id)
    scope.stop()
  })

  it('respects server explicit_create_enabled=false and keeps draft on stale 409 failure', async () => {
    const partyDraft = ref([{ id: 'seat-1', character_name: 'Aria' }])
    const ruleId = ref('dnd2024')
    const fetcher = vi.fn(async () => okResponse({
      selection_revision: 'sha256:rev-1',
      explicit_create_enabled: false,
    }))
    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId,
      worldId: ref('w1'),
      adventureId: ref('harbor'),
      requestedModules: ref(['pack-adv']),
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher,
    }))!

    await preview.runPreview()
    expect(preview.confirmPreview()).toBe(true)
    // Server has DICEFRAME_MODULE_SELECTION_CREATE OFF -> never emit explicit fields.
    expect(preview.serverExplicitCreateEnabled.value).toBe(false)
    expect(preview.selectionPayloadForCreate()).toEqual({})

    // Simulate a stale/revoked create response with keep_draft=true.
    const handled = preview.handleCreateFailure({
      error_code: 'MODULE_SELECTION_STALE',
      keep_draft: true,
      requires_reconfirmation: true,
      diffs: [{ id: 'pack-adv', change: 'not_enabled' }],
    })
    expect(handled).toBe(true)
    expect(preview.confirmedRevision.value).toBe('')
    expect(preview.staleDiffs.value).toEqual([{ id: 'pack-adv', change: 'not_enabled' }])
    expect(partyDraft.value[0].character_name).toBe('Aria')
    scope.stop()
  })

  it('opens and clears builder context on input change when confirmed', async () => {
    const ruleId = ref('dnd2024')
    const contextFetcher = vi.fn(async () => ({
      ok: true,
      context_id: 'bctx_12345',
      selection_revision: 'sha256:rev-ctx',
    }))
    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId,
      worldId: ref('w1'),
      adventureId: ref('harbor'),
      requestedModules: ref(['pack-adv']),
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher: vi.fn(async () => okResponse({
        selection_revision: 'sha256:rev-ctx',
        explicit_create_enabled: true,
      })),
      builderContextFetcher: contextFetcher,
    }))!

    await preview.runPreview()
    expect(preview.confirmPreview()).toBe(true)
    const ctxId = await preview.openBuilderContext()
    expect(ctxId).toBe('bctx_12345')
    expect(preview.builderContextId.value).toBe('bctx_12345')

    // Going back and changing rule clears both confirmation and builder context.
    ruleId.value = 'coc7'
    await Promise.resolve()
    expect(preview.builderContextId.value).toBe('')
    expect(preview.confirmedRevision.value).toBe('')
    scope.stop()
  })

  it('preserves structured payload on ApiError and keeps staleDiffs across transient runPreview failures (P0-1)', async () => {
    const err = parseErrorData(409, {
      error_code: 'MODULE_SELECTION_STALE',
      error: 'stale selection',
      keep_draft: true,
      requires_reconfirmation: true,
      diffs: [{ id: 'pack-adv', change: 'version_changed' }],
      selection_revision: 'sha256:rev-new',
    })
    expect(err.code).toBe('MODULE_SELECTION_STALE')
    expect(err.data?.keep_draft).toBe(true)
    expect(err.data?.diffs).toEqual([{ id: 'pack-adv', change: 'version_changed' }])

    let shouldFailNetwork = false
    const fetcher = vi.fn(async () => {
      if (shouldFailNetwork) throw new Error('network glitch')
      return okResponse({ selection_revision: 'sha256:rev-1', explicit_create_enabled: true })
    })
    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId: ref('dnd2024'),
      worldId: ref('w1'),
      adventureId: ref('harbor'),
      requestedModules: ref([]),
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher,
    }))!

    await preview.runPreview()
    expect(preview.confirmPreview()).toBe(true)
    expect(preview.handleCreateFailure({
      ...(err.data || {}),
      error_code: err.code,
      error: err.message,
    })).toBe(true)
    expect(preview.staleDiffs.value).toEqual([{ id: 'pack-adv', change: 'version_changed' }])

    // Transient network error during re-preview must NOT wipe staleDiffs.
    shouldFailNetwork = true
    expect(await preview.runPreview()).toBeNull()
    expect(preview.staleDiffs.value).toEqual([{ id: 'pack-adv', change: 'version_changed' }])

    // Once preview succeeds again, staleDiffs clears cleanly.
    shouldFailNetwork = false
    expect(await preview.runPreview()).not.toBeNull()
    expect(preview.staleDiffs.value).toEqual([])
    scope.stop()
  })

  it('keeps openBuilderContext idempotent, handles context stale, and formats context_id safely (P0-2)', async () => {
    expect(withBuilderContextId({ name: 'A' }, '')).toEqual({ name: 'A' })
    expect(withBuilderContextId({ name: 'A' }, 'bctx_9')).toEqual({ name: 'A', context_id: 'bctx_9' })

    const contextFetcher = vi.fn(async () => ({
      ok: true,
      context_id: 'bctx_once',
      selection_revision: 'sha256:rev-ctx',
    }))
    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId: ref('dnd2024'),
      worldId: ref('w1'),
      adventureId: ref(''),
      requestedModules: ref(['pack-adv']),
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher: vi.fn(async () => okResponse({
        selection_revision: 'sha256:rev-ctx',
        explicit_create_enabled: true,
      })),
      builderContextFetcher: contextFetcher,
    }))!

    await preview.runPreview()
    expect(preview.confirmPreview()).toBe(true)
    expect(await preview.openBuilderContext()).toBe('bctx_once')
    expect(await preview.openBuilderContext()).toBe('bctx_once')
    expect(contextFetcher).toHaveBeenCalledTimes(1)

    expect(preview.handleBuilderContextFailure({
      error_code: 'context_stale',
      keep_draft: true,
      diffs: [{ id: 'pack-adv', change: 'digest_changed' }],
      error: 'stale context',
    })).toBe(true)
    expect(preview.builderContextId.value).toBe('')
    expect(preview.confirmedRevision.value).toBe('')
    expect(preview.staleDiffs.value).toEqual([{ id: 'pack-adv', change: 'digest_changed' }])
    scope.stop()
  })

  it('reuses creation_request_id only for identical submit fingerprint and rotates on change or conflict (P1-4)', async () => {
    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId: ref('dnd2024'),
      worldId: ref('w1'),
      adventureId: ref(''),
      requestedModules: ref(['pack-adv']),
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher: vi.fn(async () => okResponse({
        selection_revision: 'sha256:rev-fp',
        explicit_create_enabled: true,
      })),
    }))!

    await preview.runPreview()
    expect(preview.confirmPreview()).toBe(true)

    const fpA = stablePayloadFingerprint({ game_name: 'Room A', difficulty: 'standard', creation_request_id: 'ignored-1' })
    const fpASame = stablePayloadFingerprint({ difficulty: 'standard', game_name: 'Room A', creation_request_id: 'ignored-2' })
    const fpB = stablePayloadFingerprint({ game_name: 'Room B', difficulty: 'standard' })
    expect(fpA).toBe(fpASame)
    expect(fpA).not.toBe(fpB)

    const id1 = preview.selectionPayloadForCreate(fpA).creation_request_id
    const id2 = preview.selectionPayloadForCreate(fpASame).creation_request_id
    const id3 = preview.selectionPayloadForCreate(fpB).creation_request_id
    expect(id2).toBe(id1)
    expect(id3).not.toBe(id1)

    // Conflict rotates creation_request_id while preserving user confirmation.
    expect(preview.handleCreateFailure({
      error_code: 'MODULE_SELECTION_REQUEST_CONFLICT',
      error: 'conflict',
    })).toBe(true)
    const id4 = preview.selectionPayloadForCreate(fpB).creation_request_id
    expect(id4).not.toBe(id3)
    expect(preview.confirmedRevision.value).toBe('sha256:rev-fp')
    scope.stop()
  })
})
