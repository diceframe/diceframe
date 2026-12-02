import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import type { GameDetail } from '../src/api/types'
import { gameState } from './helpers/playViewGame'

const GAME_KEY = 'web|combat|bot'

const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  board: { sceneId: null as { value: string } | null, scene: { value: null } as { value: unknown } },
}))

vi.mock('../src/composables/useGame', async () => {
  const helper = await import('./helpers/playViewGame')
  return { useGame: helper.useGame }
})
vi.mock('../src/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/client')>()
  return {
    ApiError: actual.ApiError,
    errorMessage: actual.errorMessage,
    api: mocks.api,
    apiBlob: vi.fn(),
    hasAccessToken: () => false,
    isNotFoundError: () => false,
    retryOnRateLimit: <T>(request: () => Promise<T>) => request(),
  }
})
vi.mock('../src/features/tactical-scene/useBoardProjection', () => ({
  useBoardProjection: (_gameKey: unknown, sceneId: { value: string }) => {
    mocks.board.sceneId = sceneId
    return { scene: mocks.board.scene, revision: { value: 1 }, loading: { value: false }, error: { value: '' }, retry: vi.fn() }
  },
}))
vi.mock('../src/api/rulesets', () => ({ fetchRulesetAvailableActions: vi.fn(async () => ({})) }))
vi.mock('../src/api/sceneImages', () => ({
  fileToBase64: vi.fn(),
  resolveGameSceneImageUrl: vi.fn(async () => ''),
  revokeSceneImageUrl: vi.fn(),
  sceneImageStyle: () => ({}),
}))
vi.mock('../src/api/generatedImages', () => ({ generateCurrentRoundImage: vi.fn(), fetchGeneratedImages: vi.fn(async () => []), useGeneratedImageAsMapBackground: vi.fn() }))
vi.mock('../src/composables/useToast', () => ({ useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }) }))
vi.mock('../src/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn() }) }))
vi.mock('../src/stores/useSettingsStore', () => ({
  useSettingsStore: () => ({ config: {}, loading: false, load: vi.fn(async () => undefined) }),
}))

import PlayView from '../src/features/play/PlayView.vue'

const SCENE = {
  schema_version: 1, kind: 'scene', canonical_id: 'scene_tavern', display_name: 'Red Tavern',
  navigation_name: 'Red Tavern', sort: 0, background: null, foreground: null, thumbnail: null,
  dimensions: { width: 800, height: 600, padding: 0.1, offset_x: 0, offset_y: 0 },
  grid: { type: 'square', size: 100 }, placeables: { tokens: {}, walls: [], lights: [], notes: [] },
}

const STUBS = {
  Teleport: true, GameSidebar: true, KpQuestionDialog: true, MapBackgroundSettingsModal: true,
  RulesetPlayHost: true, DirectorProposalCard: true, GameTimeline: true, EconomyProposalCard: true,
  TableTalkFeed: true, GmToolbar: true, MultiplayerPanel: true, HealthPanel: true,
  MapWorkspace: true, CurrentRoundImageModal: true, PlayHelpCenter: true, InviteQrModal: true,
  GmChargeComposer: true, PortraitPicker: true, AdventureSceneImagePicker: true,
  RulesetCharacterCenterHost: true, Board: true, MapGraph: true, SceneImageBlock: true,
  CharacterQuickStatus: true, AdventurePanel: true, CheckModePanel: true, PartyActions: true,
  RestNotifications: true, ResourceRecoveryPanel: true, RulesetPanels: true, CombatLiveBar: true,
}

async function mountPlayView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'overview', component: { template: '<div />' } },
      { path: '/join', name: 'join', component: { template: '<div />' } },
      { path: '/characters', name: 'characters', component: { template: '<div />' } },
      { path: '/tactical-scene', name: 'tactical-scene', component: { template: '<div />' } },
      { path: '/play', name: 'play', component: PlayView },
    ],
  })
  await router.push({ name: 'play', query: { game: GAME_KEY } })
  await router.isReady()
  const wrapper = mount(PlayView, { global: { plugins: [i18n, router], stubs: STUBS } })
  await flushPromises()
  return wrapper
}

describe('tactical board shares the play stage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.board.scene = { value: SCENE }
    gameState.detail.value = { game_key: GAME_KEY, state: 'active_action', round_number: 2, solo_mode: true } as GameDetail
    gameState.isGm.value = true
    mocks.api.mockImplementation(async (path: string) => {
      if (path.endsWith('/tactical-scenes')) return { ok: true, scenes: [SCENE], active_scene_ref: null, revision: 1 }
      if (path.endsWith('/characters')) return { players: [], rule_meta: {} }
      if (path.endsWith('/player-context')) return { preview: false }
      if (path.endsWith('/health')) return { events: [] }
      return {}
    })
  })

  it('opens a scene from the unified scene panel without leaving the play page', async () => {
    const wrapper = await mountPlayView()
    expect(wrapper.find('[data-testid="play-board-stage"]').exists()).toBe(false)
    await wrapper.get('[data-testid="play-scene-toggle"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="scene-tab-tactical"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="scene-panel-open-board"]').trigger('click')
    await flushPromises()
    expect(mocks.board.sceneId?.value).toBe('scene_tavern')
    expect(wrapper.find('[data-testid="play-board-stage"]').exists()).toBe(true)
    expect(wrapper.find('board-stub').exists()).toBe(true)
    expect(wrapper.find('game-timeline-stub').exists()).toBe(true)
    expect(wrapper.find('.composer').exists()).toBe(true)
    await wrapper.get('[data-testid="play-board-back"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="play-board-stage"]').exists()).toBe(false)
    expect(mocks.board.sceneId?.value).toBe('')
    wrapper.unmount()
  })
})