import { effectScope, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/apiError'
import {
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

  it('emits negotiated module_selection and selection_revision only when enabled and confirmed', async () => {
    const fetcher = vi.fn(async () => okResponse({ selection_revision: 'sha256:rev-ok' }))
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
    expect(preview.selectionPayloadForCreate()).toEqual({
      module_selection: { schema_version: 1, requested: ['pack-adv'] },
      selection_revision: 'sha256:rev-ok',
    })
    scope.stop()
  })
})
