import { createPinia, setActivePinia } from 'pinia'
import { effectScope, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/apiError'
import { i18n } from '@/lib/i18n'
import { useCreationPreview, type GameCreationPreviewResponse } from '@/features/create/useCreationPreview'
import CreateStep1World from '../CreateStep1World.vue'
import { useCreateLaunch } from '../useCreateLaunch'
import type { CreateWizardState } from '../useCreateWizardState'

const mocks = vi.hoisted(() => ({
  createGame: vi.fn(),
  routerPush: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: mocks.routerPush }),
  RouterLink: { template: '<a><slot /></a>' },
}))

vi.mock('@/api/endpoints', () => ({
  gamesApi: {
    create: (...args: unknown[]) => mocks.createGame(...args),
    createFromSeed: vi.fn(),
    setSceneImage: vi.fn(),
  },
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({
    error: mocks.toastError,
    success: mocks.toastSuccess,
  }),
}))

function okPreview(overrides: Partial<GameCreationPreviewResponse> = {}): GameCreationPreviewResponse {
  return {
    ok: true,
    resolved_runtime: { id: 'core:dnd2024', version: 1 },
    ordered_modules: [{ id: 'pack-adv', reason: 'requested', version: '1.0.0' }],
    blockers: [],
    warnings: [],
    adventure: null,
    selection_revision: 'sha256:rev-launch',
    viewer_scope: 'gm',
    can_continue: true,
    explicit_create_enabled: true,
    ...overrides,
  }
}

function makeFakeState(preview: ReturnType<typeof useCreationPreview>): CreateWizardState {
  return {
    route: { query: {} },
    step: ref<1 | 2 | 3>(1),
    launchMode: ref<'template' | 'custom' | 'adventure' | 'seed'>('template'),
    canAdvanceStep1: ref(true),
    creating: ref(false),
    creatingFromSeed: ref(false),
    isGalRule: ref(false),
    isDicelessRule: ref(false),
    soloMode: ref(true),
    openRoom: ref(true),
    roomPassword: ref(''),
    selectedRuleId: ref('dnd2024'),
    gameLanguage: ref('en'),
    ruleBuilder: ref({ supported: false, quickPresets: [], genericChoices: null }),
    mapBackgroundFile: ref(null),
    mapBackgroundChoice: ref('auto'),
    mapBackgroundFileName: ref(''),
    activeWorldName: ref('Harbor Campaign'),
    activeWorldDesc: ref('A quiet port'),
    activeWorldId: ref('w1'),
    generatedWorldId: ref(''),
    selectedAdventure: ref(undefined),
    adventureReady: ref(true),
    adventureIssue: ref(''),
    lorebookPolicy: ref('blank'),
    excludedDefaultLorebookIds: ref([]),
    worldLorebooks: ref([]),
    selectedLorebookIds: ref([]),
    allLorebooks: ref([]),
    adventureBindingPayload: ref(null),
    moduleWorldApplies: ref(false),
    moduleWorldId: ref(''),
    recommendedWorldInstalled: ref(false),
    recommendedWorldId: ref(''),
    difficulty: ref<'easy' | 'standard' | 'hard'>('standard'),
    narrativePerspective: ref<'auto' | 'immersive' | 'third_person'>('auto'),
    storyMode: ref<'prose' | 'dialogue'>('prose'),
    supportsAdvancement: ref(false),
    advancementMode: ref<'milestone' | 'xp'>('milestone'),
    advancementAuthority: ref<'ai_gm' | 'gm'>('ai_gm'),
    gmStyleFollowWorld: ref(true),
    gmTone: ref(''),
    gmVerbosity: ref('normal'),
    gmPace: ref('normal'),
    gmCustomInstructions: ref(''),
    playerRollMode: ref('self'),
    party: ref([{ id: 'seat-1', character_name: 'Aria', race: 'Elf', class: 'Wizard', background: 'Sage', control: 'human' }]),
    coverBase64: ref(''),
    coverFileName: ref(''),
    coverPreview: ref(''),
    bindQqGroup: ref(false),
    launchSuccessModal: ref({ open: false, password: '', gameKey: '' }),
    creationPreview: preview,
  } as unknown as CreateWizardState
}

describe('E02 review regressions (useCreateLaunch + CreateStep1World)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'en'
    mocks.createGame.mockReset()
    mocks.routerPush.mockReset()
    mocks.toastError.mockReset()
    mocks.toastSuccess.mockReset()
  })

  it('handles HTTP 409 ApiError via handleCreateFailure, keeps draft, clears confirmation and rotates request id (P0-1 & P1-4)', async () => {
    const contextFetcher = vi.fn(async () => ({
      ok: true,
      context_id: 'bctx_step2',
      selection_revision: 'sha256:rev-launch',
    }))
    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId: ref('dnd2024'),
      worldId: ref('w1'),
      adventureId: ref(''),
      requestedModules: ref(['pack-adv']),
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher: vi.fn(async () => okPreview()),
      builderContextFetcher: contextFetcher,
    }))!

    await preview.runPreview()
    expect(preview.confirmPreview()).toBe(true)

    const state = makeFakeState(preview)
    const launch = scope.run(() => useCreateLaunch(state, {
      buildPlayersPayload: async () => [{ character_name: 'Aria', control: 'human' }],
      discoverRuleBuilderCached: async () => ({ supported: false, quickPresets: [], genericChoices: null }),
      allowLeave: vi.fn(),
    }))!

    // Advancing from Step 1 to Step 2 opens builder context eagerly.
    launch.goNextStep()
    await Promise.resolve()
    expect(state.step.value).toBe(2)
    expect(contextFetcher).toHaveBeenCalledTimes(1)
    expect(preview.builderContextId.value).toBe('bctx_step2')

    // First submit throws a 409 ApiError with structured diffs + keep_draft.
    mocks.createGame.mockRejectedValueOnce(new ApiError(
      'stale selection',
      409,
      'MODULE_SELECTION_STALE',
      undefined,
      {
        error_code: 'MODULE_SELECTION_STALE',
        keep_draft: true,
        requires_reconfirmation: true,
        diffs: [{ id: 'pack-adv', change: 'not_enabled' }],
      },
    ))
    await launch.createGame()
    expect(state.party.value[0].character_name).toBe('Aria')
    expect(preview.confirmedRevision.value).toBe('')
    expect(preview.creationRequestId.value).toBe('')
    expect(preview.builderContextId.value).toBe('')
    expect(preview.staleDiffs.value).toEqual([{ id: 'pack-adv', change: 'not_enabled' }])

    // Re-confirm, retry twice with same payload -> same id; change room name -> new id.
    await preview.runPreview()
    expect(preview.confirmPreview()).toBe(true)
    mocks.createGame.mockRejectedValueOnce(new Error('timeout'))
    mocks.createGame.mockRejectedValueOnce(new Error('timeout'))
    mocks.createGame.mockRejectedValueOnce(new Error('timeout'))

    await launch.createGame()
    const idFirst = mocks.createGame.mock.calls[1][0].creation_request_id
    await launch.createGame()
    const idRetry = mocks.createGame.mock.calls[2][0].creation_request_id
    state.activeWorldName.value = 'Renamed Harbor Campaign'
    await launch.createGame()
    const idRenamed = mocks.createGame.mock.calls[3][0].creation_request_id

    expect(idRetry).toBe(idFirst)
    expect(idRenamed).not.toBe(idFirst)
    scope.stop()
  })

  it('mounts CreatePreviewPanel on pure /create?module_id=... (template mode) without duplicating it in adventure mode (P1-3)', async () => {
    const scope = effectScope()
    const preview = scope.run(() => useCreationPreview({
      ruleId: ref('dnd2024'),
      worldId: ref('w1'),
      adventureId: ref(''),
      requestedModules: ref(['pack-extra']),
      language: ref('en'),
      explicitCreateEnabled: true,
      fetcher: vi.fn(async () => okPreview()),
    }))!

    const baseProps = {
      seedCode: '',
      creatingFromSeed: false,
      worlds: [],
      selectedWorldId: 'w1',
      rules: [],
      selectedRuleId: 'dnd2024',
      displayedLorebooks: [],
      selectedLorebookIds: [],
      excludedDefaultLorebookIds: [],
      lorebookPolicy: 'blank' as const,
      activeWorldName: 'Test',
      activeWorldDesc: '',
      aiSeed: '',
      craftingWorld: false,
      craftingRule: false,
      adventureCatalogue: [],
      adventureSelectedKey: '',
      adventureIssue: '' as const,
      adventureLoading: false,
      requestedModuleIds: ['pack-extra'],
      creationPreview: preview,
    }

    const templateWrapper = mount(CreateStep1World, {
      props: { ...baseProps, launchMode: 'template' },
      global: { plugins: [i18n], stubs: { CreateCatalogPickers: true, CreateAdventureSection: true } },
    })
    expect(templateWrapper.findAll('[data-testid="create-preview-panel"]')).toHaveLength(1)

    const adventureWrapper = mount(CreateStep1World, {
      props: { ...baseProps, launchMode: 'adventure' },
      global: { plugins: [i18n], stubs: { CreateCatalogPickers: true, CreateAdventureSection: { template: '<div data-testid="adv-stub" />' } } },
    })
    // In adventure mode CreateStep1World does NOT mount a second panel; CreateAdventureSection owns it.
    expect(adventureWrapper.findAll('[data-testid="create-preview-panel"]')).toHaveLength(0)

    const noModuleWrapper = mount(CreateStep1World, {
      props: { ...baseProps, launchMode: 'template', requestedModuleIds: [] },
      global: { plugins: [i18n], stubs: { CreateCatalogPickers: true, CreateAdventureSection: true } },
    })
    expect(noModuleWrapper.findAll('[data-testid="create-preview-panel"]')).toHaveLength(0)
    scope.stop()
  })
})
