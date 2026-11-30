import { flushPromises, mount } from '@vue/test-utils'
import type { Mock } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import type { GameDetail } from '../src/api/types'
import { gameState } from './helpers/playViewGame'

const GAME_KEY = 'web|combat|bot'
const ADVENTURE_PATH = `/games/${encodeURIComponent(GAME_KEY)}/adventure`

const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  submitRulesetIntent: vi.fn(),
  toastError: vi.fn(),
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
vi.mock('../src/api/rulesets', () => ({
  fetchRulesetAvailableActions: vi.fn(async () => ({})),
  submitRulesetIntent: mocks.submitRulesetIntent,
}))
vi.mock('../src/api/sceneImages', () => ({
  fileToBase64: vi.fn(),
  resolveGameSceneImageUrl: vi.fn(async () => ''),
  revokeSceneImageUrl: vi.fn(),
  sceneImageStyle: () => ({}),
}))
vi.mock('../src/api/generatedImages', () => ({ generateCurrentRoundImage: vi.fn() }))
vi.mock('../src/composables/useToast', () => ({
  useToast: () => ({ success: vi.fn(), error: mocks.toastError, info: vi.fn(), warning: vi.fn() }),
}))
vi.mock('../src/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn() }) }))
vi.mock('../src/stores/useSettingsStore', () => ({
  useSettingsStore: () => ({
    config: { public_base_url: '', imagegen_manual_scene: false, imagegen_auto_storyboard: false },
    loading: false,
    load: vi.fn(async () => undefined),
  }),
}))

import PlayView from '../src/features/play/PlayView.vue'

const STUBS = {
  Teleport: true, GameSidebar: true, KpQuestionDialog: true, MapBackgroundSettingsModal: true,
  RulesetPlayHost: true, DirectorProposalCard: true, GameTimeline: true, EconomyProposalCard: true,
  TableTalkFeed: true, GmToolbar: true, MultiplayerPanel: true, HealthPanel: true,
  ManualRollsPanel: true, MapWorkspace: true, SceneGalleryModal: true, CurrentRoundImageModal: true,
  PlayHelpCenter: true, InviteQrModal: true, GmChargeComposer: true, PortraitPicker: true,
  AdventureSceneImagePicker: true, RulesetCharacterCenterHost: true,
}

const RUNNING_GAME = {
  game_key: GAME_KEY,
  state: 'active_action',
  gm_uid: 'gm',
} as unknown as GameDetail

/** The engine deferred a completion proposal: several routes are open, a person must pick. */
function adventureResponse(pending: boolean) {
  return {
    ok: true,
    adventure: {
      binding: { adventure_id: 'test:adventure', version: '1.0.0' },
      available: true,
      format: 'diceframe:adventure-graph-v2',
      projection: {
        chapters: [{ id: 'chapter', name: '第一章' }],
        nodes: [
          {
            id: 'gate', type: 'decision', chapter_id: 'chapter', name: '岔路口', choice_mode: 'exclusive',
            transitions: [
              { to: 'bridge', choice_id: 'bridge_route', choice_label: '过桥' },
              { to: 'tunnel', choice_id: 'tunnel_route', choice_label: '走隧道' },
            ],
          },
          { id: 'bridge', type: 'scene', chapter_id: 'chapter', name: '桥上', transitions: [] },
        ],
        objectives: [],
        milestones: [],
        progress: {
          active_nodes: pending ? ['gate'] : ['bridge'],
          completion_suggestions: pending
            ? [{ proposal_id: 'proposal-1', node_id: 'gate', reason: '队伍甩掉了追兵。', evidence_rounds: [3] }]
            : [],
        },
      },
    },
  }
}

async function mountPlayView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'overview', component: { template: '<div />' } },
      { path: '/join', name: 'join', component: { template: '<div />' } },
      { path: '/characters', name: 'characters', component: { template: '<div />' } },
      { path: '/play', name: 'play', component: PlayView },
    ],
  })
  await router.push({ name: 'play', query: { game: GAME_KEY, user: 'gm' } })
  await router.isReady()
  const wrapper = mount(PlayView, { global: { plugins: [i18n, router], stubs: STUBS } })
  await flushPromises()
  return wrapper
}

function serveAdventure() {
  let pending = true
  ;(mocks.api as unknown as Mock).mockReset().mockImplementation(async (path: string) => {
    if (path === ADVENTURE_PATH) return adventureResponse(pending)
    if (path === `/games/${encodeURIComponent(GAME_KEY)}`) return gameState.detail.value
    return {}
  })
  mocks.submitRulesetIntent.mockReset().mockImplementation(async () => {
    pending = false
    return { ok: true }
  })
}

describe('PlayView adventure route choice', () => {
  beforeEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
    gameState.detail.value = RUNNING_GAME
    gameState.userId.value = 'gm'
    gameState.currentGame.value = GAME_KEY
  })

  afterEach(() => {
    localStorage.clear()
    document.body.innerHTML = ''
  })

  it('offers the owed route inside the story and completes the node with the chosen branch', async () => {
    gameState.isGm.value = true
    serveAdventure()
    const wrapper = await mountPlayView()

    const card = wrapper.get('[data-testid="adventure-choice-card"]')
    expect(card.text()).toContain('剧情到了岔路口')
    expect(card.text()).toContain('确认队伍选择: 过桥')
    // One prompt for one decision: the floating notice stays out of the way.
    expect(document.body.querySelector('[data-testid="adventure-suggestion-toast"]')).toBeNull()

    await wrapper.get('[data-testid="adventure-choice-card-gate-tunnel_route"]').trigger('click')
    await flushPromises()

    expect(mocks.submitRulesetIntent).toHaveBeenCalledWith(GAME_KEY, {
      type: 'adventure.node.complete', node_id: 'gate', choice_id: 'tunnel_route',
    })
    expect(wrapper.find('[data-testid="adventure-choice-card"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps a refusal next to the branches instead of dropping it', async () => {
    gameState.isGm.value = true
    serveAdventure()
    mocks.submitRulesetIntent.mockRejectedValue(new Error('selected choice conditions are not satisfied'))
    const wrapper = await mountPlayView()

    await wrapper.get('[data-testid="adventure-choice-card-gate-tunnel_route"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[data-testid="adventure-choice-card"] [role="alert"]').text())
      .toBe('selected choice conditions are not satisfied')
    wrapper.unmount()
  })

  it('never offers the route to a player seat', async () => {
    gameState.isGm.value = false
    serveAdventure()
    const wrapper = await mountPlayView()

    expect(wrapper.find('[data-testid="adventure-choice-card"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
