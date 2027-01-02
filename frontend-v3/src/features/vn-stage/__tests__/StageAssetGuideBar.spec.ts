import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import StageAssetGuideBar from '../components/StageAssetGuideBar.vue'
import { useStageAutoAssets } from '../composables/useStageAutoAssets'

const mockGetState = vi.fn()
const mockSetPolicy = vi.fn()
const mockEnsureNpcPortrait = vi.fn()
const mockEnsureSceneBg = vi.fn()

vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    stageAssetsApi: {
      getState: (...args: unknown[]) => mockGetState(...args),
      setPolicy: (...args: unknown[]) => mockSetPolicy(...args),
      ensureNpcPortrait: (...args: unknown[]) => mockEnsureNpcPortrait(...args),
      ensureSceneBg: (...args: unknown[]) => mockEnsureSceneBg(...args),
    },
  }
})

describe('StageAssetGuideBar', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'en'
    vi.clearAllMocks()
    window.sessionStorage.clear()
  })

  it('renders Mode A (imagegenAvailable=true) for gal mode and emits actions', async () => {
    const wrapper = mount(StageAssetGuideBar, {
      props: {
        mode: 'gal',
        imagegenAvailable: true,
        policy: 'manual',
        isGm: true,
        missingSceneBg: true,
        missingPortraitCount: 2,
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.find('[data-testid="stage-guide-generate-starter-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="stage-guide-upload-local-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="stage-guide-enable-auto-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="stage-guide-open-settings-btn"]').exists()).toBe(false)

    await wrapper.find('[data-testid="stage-guide-generate-starter-btn"]').trigger('click')
    await wrapper.find('[data-testid="stage-guide-upload-local-btn"]').trigger('click')
    await wrapper.find('[data-testid="stage-guide-enable-auto-btn"]').trigger('click')
    await wrapper.find('[data-testid="stage-guide-dismiss-btn"]').trigger('click')

    expect(wrapper.emitted('generate-starter')).toHaveLength(1)
    expect(wrapper.emitted('open-portraits')).toHaveLength(1)
    expect(wrapper.emitted('enable-auto')).toHaveLength(1)
    expect(wrapper.emitted('dismiss')).toHaveLength(1)
  })

  it('renders Mode A trpg actions with separate bg and portrait buttons', async () => {
    const wrapper = mount(StageAssetGuideBar, {
      props: {
        mode: 'trpg',
        imagegenAvailable: true,
        policy: 'auto_main',
        isGm: true,
        missingSceneBg: true,
        missingPortraitCount: 1,
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.find('[data-testid="stage-guide-generate-starter-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="stage-guide-generate-bg-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="stage-guide-generate-portrait-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="stage-guide-enable-auto-btn"]').exists()).toBe(false)

    await wrapper.find('[data-testid="stage-guide-generate-bg-btn"]').trigger('click')
    await wrapper.find('[data-testid="stage-guide-generate-portrait-btn"]').trigger('click')
    expect(wrapper.emitted('generate-scene-bg')).toHaveLength(1)
    expect(wrapper.emitted('generate-portraits')).toHaveLength(1)
  })

  it('renders Mode B (imagegenAvailable=false) with local upload, backdrop, and settings actions', async () => {
    const wrapper = mount(StageAssetGuideBar, {
      props: {
        mode: 'gal',
        imagegenAvailable: false,
        policy: 'manual',
        missingSceneBg: true,
        missingPortraitCount: 1,
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.text()).toContain(i18n.global.t('stageGuideNoApiTitle'))
    expect(wrapper.find('[data-testid="stage-guide-generate-starter-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="stage-guide-upload-local-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="stage-guide-upload-scene-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="stage-guide-open-settings-btn"]').exists()).toBe(true)

    await wrapper.find('[data-testid="stage-guide-upload-scene-btn"]').trigger('click')
    await wrapper.find('[data-testid="stage-guide-open-settings-btn"]').trigger('click')
    expect(wrapper.emitted('open-scene-image')).toHaveLength(1)
    expect(wrapper.emitted('open-settings')).toHaveLength(1)
  })
})

describe('useStageAutoAssets', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'en'
    vi.clearAllMocks()
    window.sessionStorage.clear()
  })

  function mountComposable(opts: {
    gameKey?: string
    npcs?: Array<Record<string, unknown>>
    hasCustomSceneBg?: boolean
    combatActive?: boolean
    activeSpeakerId?: string
    activeEmotion?: string
    onRefresh?: ReturnType<typeof vi.fn>
  } = {}) {
    const gameKey = ref(opts.gameKey ?? 'g1')
    const npcs = ref(opts.npcs ?? [])
    const hasCustomSceneBg = ref(opts.hasCustomSceneBg ?? false)
    const combatActive = ref(opts.combatActive ?? false)
    const activeSpeakerId = ref(opts.activeSpeakerId ?? '')
    const activeEmotion = ref(opts.activeEmotion ?? '')
    const onRefresh = opts.onRefresh ?? vi.fn()
    let api!: ReturnType<typeof useStageAutoAssets>

    const Host = defineComponent({
      setup() {
        api = useStageAutoAssets({
          gameKey,
          npcs,
          currentSceneName: ref('Lighthouse'),
          hasCustomSceneBg,
          combatActive,
          activeSpeakerId,
          activeEmotion,
          onRefresh: onRefresh as (scope?: Array<'detail' | 'players' | 'log'>) => unknown,
        })
        return () => h('div')
      },
    })

    const wrapper = mount(Host, { global: { plugins: [i18n] } })
    return { wrapper, api, gameKey, npcs, hasCustomSceneBg, combatActive, activeSpeakerId, activeEmotion, onRefresh }
  }

  it('persists dismissal in sessionStorage and falls back gracefully on 503/errors', async () => {
    mockGetState.mockRejectedValueOnce(new Error('503'))
    const { api } = mountComposable({ gameKey: 'game-503' })
    await flushPromises()

    expect(api.loaded.value).toBe(true)
    expect(api.policy.value).toBe('manual')
    expect(api.imagegenAvailable.value).toBe(false)
    expect(api.dismissed.value).toBe(false)

    api.dismissGuide()
    expect(api.dismissed.value).toBe(true)
    expect(window.sessionStorage.getItem('df_stage_guide_dismissed_game-503')).toBe('1')
  })

  it('generates starter pack for scene bg + up to 2 missing NPC portraits', async () => {
    mockGetState.mockResolvedValueOnce({
      ok: true,
      policy: 'manual',
      scene_bg_cache: {},
      imagegen_available: true,
    })
    mockEnsureSceneBg.mockResolvedValueOnce({ ok: true, status: 'generated', scene_key: 'lighthouse' })
    mockEnsureNpcPortrait.mockResolvedValue({ ok: true, status: 'generated', npc_id: 'n1' })

    const onRefresh = vi.fn()
    const { api } = mountComposable({
      npcs: [
        { id: 'n1', name: 'Alice' },
        { id: 'n2', name: 'Bob' },
        { id: 'n3', name: 'Cara' },
        { id: 'n4', name: 'Ready', standing_portrait: { kind: 'upload', asset_id: 'a1' } },
      ],
      hasCustomSceneBg: false,
      onRefresh,
    })
    await flushPromises()

    expect(api.missingPortraitNpcs.value.map(n => n.id)).toEqual(['n1', 'n2', 'n3'])
    await api.generateStarterPack()

    expect(mockEnsureSceneBg).toHaveBeenCalledTimes(1)
    expect(mockEnsureNpcPortrait).toHaveBeenCalledTimes(2)
    expect(mockEnsureNpcPortrait).toHaveBeenNthCalledWith(1, 'g1', { npc_id: 'n1', emotion: '', force_manual: true })
    expect(mockEnsureNpcPortrait).toHaveBeenNthCalledWith(2, 'g1', { npc_id: 'n2', emotion: '', force_manual: true })
    expect(onRefresh).toHaveBeenCalledWith(['detail', 'players'])
  })

  it('auto-triggers main portrait only once per npc, respects combatActive, and handles auto_full expressions', async () => {
    mockGetState.mockResolvedValueOnce({
      ok: true,
      policy: 'auto_full',
      scene_bg_cache: {},
      imagegen_available: true,
    })
    mockEnsureSceneBg.mockResolvedValue({ ok: true, status: 'cached', scene_key: 'lighthouse' })
    mockEnsureNpcPortrait.mockResolvedValue({ ok: true, status: 'skipped_unrevealed', npc_id: 'n1' })

    const { activeSpeakerId, activeEmotion, combatActive, npcs } = mountComposable({
      npcs: [
        { id: 'n1', name: 'Mystery' },
        { id: 'n2', name: 'Sakura', standing_portrait: { kind: 'upload', asset_id: 'base-sakura' } },
      ],
      combatActive: true,
    })
    await flushPromises()

    // Combat active blocks auto-trigger for both scene bg and portraits.
    activeSpeakerId.value = 'n1'
    await flushPromises()
    expect(mockEnsureSceneBg).not.toHaveBeenCalled()
    expect(mockEnsureNpcPortrait).not.toHaveBeenCalled()

    // Leaving combat triggers scene bg once and n1 main portrait once; re-entering doesn't loop.
    combatActive.value = false
    await flushPromises()
    expect(mockEnsureSceneBg).toHaveBeenCalledTimes(1)
    expect(mockEnsureNpcPortrait).toHaveBeenCalledTimes(1)
    expect(mockEnsureNpcPortrait).toHaveBeenLastCalledWith('g1', { npc_id: 'n1', emotion: '', force_manual: false })

    activeSpeakerId.value = ''
    await flushPromises()
    activeSpeakerId.value = 'n1'
    await flushPromises()
    expect(mockEnsureNpcPortrait).toHaveBeenCalledTimes(1)

    // For auto_full, NPC with main portrait triggers expression when non-neutral emotion missing.
    mockEnsureNpcPortrait.mockResolvedValueOnce({ ok: true, status: 'generated', npc_id: 'n2' })
    activeSpeakerId.value = 'n2'
    activeEmotion.value = 'happy'
    await flushPromises()
    expect(mockEnsureNpcPortrait).toHaveBeenCalledTimes(2)
    expect(mockEnsureNpcPortrait).toHaveBeenLastCalledWith('g1', { npc_id: 'n2', emotion: 'happy', force_manual: false })

    // Already-present expression does not trigger.
    npcs.value = [
      { id: 'n1', name: 'Mystery' },
      {
        id: 'n2',
        name: 'Sakura',
        standing_portrait: { kind: 'upload', asset_id: 'base-sakura' },
        standing_portrait_expressions: { shy: { kind: 'upload', asset_id: 'shy-1' } },
      },
    ]
    activeEmotion.value = 'shy'
    await flushPromises()
    expect(mockEnsureNpcPortrait).toHaveBeenCalledTimes(2)
  })
})
