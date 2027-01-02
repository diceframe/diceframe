import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import {
  extractActiveChapter,
  extractAdventureEnding,
  extractPendingAdventureChoice,
} from '@/pages/play/playAdventureHelpers'

const mockPush = vi.fn()
const mockRouteQuery: Record<string, string> = { game: 'gal-demo-1' }

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: mockRouteQuery }),
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
}))

const mockSubmitAction = vi.fn().mockResolvedValue({ ok: true })
const mockRollback = vi.fn().mockResolvedValue({ ok: true })
const mockSubmitIntent = vi.fn().mockResolvedValue({ ok: true })
const mockDetail = vi.fn()
const mockCharacters = vi.fn()
const mockLog = vi.fn()
const mockPrivateLog = vi.fn()
const mockPlayerContext = vi.fn()
const mockRules = vi.fn()
const mockClaimGm = vi.fn()
const mockAdventure = vi.fn()
const mockGameImages = vi.fn()

vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    gamesApi: {
      ...actual.gamesApi,
      detail: (...args: unknown[]) => mockDetail(...args),
      characters: (...args: unknown[]) => mockCharacters(...args),
      log: (...args: unknown[]) => mockLog(...args),
      privateLog: (...args: unknown[]) => mockPrivateLog(...args),
      playerContext: (...args: unknown[]) => mockPlayerContext(...args),
      submitAction: (...args: unknown[]) => mockSubmitAction(...args),
      rollback: (...args: unknown[]) => mockRollback(...args),
      speech: vi.fn(),
    },
    catalogApi: {
      ...actual.catalogApi,
      rules: (...args: unknown[]) => mockRules(...args),
    },
    stageAssetsApi: {
      getState: vi.fn().mockResolvedValue({ ok: true, policy: 'manual', scene_bg_cache: {}, imagegen_available: false }),
      setPolicy: vi.fn().mockResolvedValue({ ok: true, policy: 'manual' }),
      ensureNpcPortrait: vi.fn().mockResolvedValue({ ok: true, status: 'cached', npc_id: 'npc1' }),
      ensureSceneBg: vi.fn().mockResolvedValue({ ok: true, status: 'cached', scene_key: 's1' }),
    },
  }
})

vi.mock('@/features/rulesets/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/rulesets/api')>()
  return {
    ...actual,
    rulesetsApi: {
      ...actual.rulesetsApi,
      submitIntent: (...args: unknown[]) => mockSubmitIntent(...args),
    },
    playDeepApi: {
      ...actual.playDeepApi,
      claimGm: (...args: unknown[]) => mockClaimGm(...args),
      adventure: (...args: unknown[]) => mockAdventure(...args),
      gameImages: (...args: unknown[]) => mockGameImages(...args),
    },
  }
})

vi.mock('@/composables', async (importOriginal) => {
  const { ref } = await import('vue')
  const actual = await importOriginal<typeof import('@/composables')>()
  return {
    ...actual,
    useGameAudio: () => ({
      speakingKey: ref(''),
      autoSpeak: ref(false),
      toggleAutoSpeak: vi.fn(),
      speak: vi.fn(),
      stopAudio: vi.fn(),
    }),
    useGameStream: () => ({
      liveNarration: ref(''),
      liveStory: ref(null),
      streamResetReason: ref(''),
      clearLiveNarration: vi.fn(),
      connectStream: vi.fn(),
      closeStream: vi.fn(),
      reconnectNow: vi.fn(),
      disconnected: ref(false),
      accessClosed: ref(false),
    }),
  }
})

vi.mock('@/features/vn-stage', async (importOriginal) => {
  const { defineComponent, h } = await import('vue')
  const actual = await importOriginal<typeof import('@/features/vn-stage')>()
  return {
    ...actual,
    VnStageView: defineComponent({
      name: 'VnStageView',
      props: ['gameKey', 'segments', 'round', 'backgroundUrl'],
      emits: ['tailReached', 'beatChange', 'toggleVoice', 'replayVoice', 'exitStage', 'update:ambientPreset'],
      setup(props, { slots }) {
        return () => h('div', { 'data-testid': 'vn-stage-view-stub', 'data-game-key': props.gameKey }, [
          slots['top-bar']?.(),
          slots.hud?.(),
          slots['center-overlay']?.(),
          slots.curtain?.(),
          slots.ending?.(),
          slots.composer?.(),
        ])
      },
    }),
    VnBacklogDrawer: defineComponent({
      name: 'VnBacklogDrawer',
      props: ['open', 'entries'],
      emits: ['update:open', 'replay'],
      setup: (props) => () => props.open ? h('div', { 'data-testid': 'vn-backlog-stub' }) : null,
    }),
  }
})

vi.mock('@/features/social-phone/SocialPhoneDrawer.vue', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    __esModule: true,
    __isTeleport: false,
    default: defineComponent({
      name: 'SocialPhoneDrawer',
      props: {
        open: { type: Boolean, default: false },
        gameKey: { type: String, default: '' },
        actorUid: { type: String, default: '' },
      },
      emits: ['update:open', 'close', 'unread-change', 'speak', 'open-stage', 'meet-character', 'refresh-game'],
      setup(props, { emit }) {
        return () => props.open
          ? h('div', { 'data-testid': 'social-phone-drawer-stub' }, [
            h('button', {
              type: 'button',
              'data-testid': 'stub-meet-btn',
              onClick: () => emit('meet-character', {
                npcKey: 'sakura',
                npcName: 'Sakura',
                location: 'Rooftop',
                title: 'Lunch',
              }),
            }, 'Meet'),
          ])
          : null
      },
    }),
  }
})

vi.mock('@/pages/play/PlayNpcPortraitBridge.vue', async () => {
  const { defineComponent } = await import('vue')
  return {
    default: defineComponent({
      name: 'PlayNpcPortraitBridge',
      props: ['open', 'gameKey', 'npcs'],
      emits: ['update:open', 'saved'],
      setup: () => () => null,
    }),
  }
})

import GalPlayPage from '../GalPlayPage.vue'
import GalChoiceOverlay from '../GalChoiceOverlay.vue'
import GalEndingOverlay from '../GalEndingOverlay.vue'

function seedDefaultMocks(overrides: {
  detail?: Record<string, unknown>
  adventure?: Record<string, unknown>
  log?: Record<string, unknown>
} = {}) {
  mockDetail.mockResolvedValue({
    game_key: 'gal-demo-1',
    world_name: 'Spring Academy',
    play_mode: 'gal',
    ui_view: 'gal',
    solo_mode: true,
    phone_unread: 2,
    round_number: 2,
    state: 'playing',
    viewer: { kind: 'gm', uid: 'u1' },
    bonds: [{ name: 'Sakura', subject: 'sakura', tier: 'friendly', score: 35, last_delta: 5 }],
    ...(overrides.detail || {}),
  })
  mockCharacters.mockResolvedValue({
    players: [{ user_id: 'u1', character_name: 'Protagonist' }],
    npcs: [{ id: 'sakura', name: 'Sakura' }],
  })
  mockLog.mockResolvedValue(overrides.log || {
    log: [{
      round: 2,
      story: {
        version: 1,
        segments: [
          { id: 's1', kind: 'dialogue', speaker_id: 'sakura', speaker_name: 'Sakura', text: 'Wait for me!' },
        ],
      },
    }],
    total: 1,
  })
  mockPrivateLog.mockResolvedValue({ messages: [] })
  mockPlayerContext.mockResolvedValue({ preview: false, delegate: false, user_id: 'u1' })
  mockRules.mockResolvedValue({ rules: [] })
  mockClaimGm.mockResolvedValue({ ok: true })
  mockGameImages.mockResolvedValue({ images: [] })
  mockAdventure.mockResolvedValue(overrides.adventure || {
    ok: true,
    adventure: {
      projection: {
        chapters: [{ id: 'ch1', name: 'Chapter 1: Sakura' }],
        nodes: [
          {
            id: 'n1',
            name: 'School Gate',
            chapter_id: 'ch1',
            choice_mode: 'exclusive',
            transitions: [
              { to: 'n2', choice_id: 'c_walk', choice_label: 'Walk together', available: true, lock_hints: [] },
              {
                to: 'n3',
                choice_id: 'c_confess',
                choice_label: 'Confess now',
                available: false,
                lock_hints: [{ type: 'affection.score', subject: 'Sakura', required: 80, current: 35 }],
              },
            ],
          },
        ],
        progress: {
          active_nodes: ['n1'],
        },
      },
    },
  })
}

describe('GAL play helpers', () => {
  it('extracts choice lock_hints, active chapter, and ending metadata', () => {
    const raw = {
      adventure: {
        projection: {
          chapters: [{ id: 'c1', name: 'Prologue' }],
          nodes: [
            {
              id: 'node-1',
              name: 'Courtyard',
              chapter_id: 'c1',
              transitions: [
                {
                  choice_id: 'open',
                  choice_label: 'Greet',
                  available: true,
                  lock_hints: [],
                },
                {
                  choice_id: 'locked',
                  choice_label: 'Secret Route',
                  available: false,
                  lock_hints: [{ type: 'affection.score', subject: 'Sakura', required: 60, current: 20 }],
                },
              ],
            },
            {
              id: 'end-true',
              name: 'True Ending',
              description: 'Under the falling petals.',
            },
          ],
          progress: {
            active_nodes: ['node-1'],
            ended: true,
            ending_node_id: 'end-true',
          },
        },
      },
    }

    const choice = extractPendingAdventureChoice(raw)
    expect(choice?.options[1]).toEqual({
      choice_id: 'locked',
      choice_label: 'Secret Route',
      available: false,
      lock_hints: [{ type: 'affection.score', subject: 'Sakura', required: 60, current: 20 }],
    })
    expect(extractActiveChapter(raw)).toEqual({
      chapterId: 'c1',
      chapterName: 'Prologue',
      nodeId: 'node-1',
      nodeName: 'Courtyard',
    })
    expect(extractAdventureEnding(raw)).toEqual({
      ended: true,
      endingNodeId: 'end-true',
      endingName: 'True Ending',
      endingDescription: 'Under the falling petals.',
    })
  })
})

describe('GalPlayPage', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'en'
    vi.clearAllMocks()
    seedDefaultMocks()
  })

  it('renders VnStageView by default with chapter name, unread badge, and affection HUD', async () => {
    const wrapper = mount(GalPlayPage, {
      global: { plugins: [i18n] },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="vn-stage-view-stub"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Chapter 1: Sakura')
    expect(wrapper.find('[data-testid="gal-phone-unread-badge"]').text()).toBe('2')
    expect(wrapper.find('[data-testid="gal-affection-trigger"]').exists()).toBe(true)
  })

  it('disables affection-locked choice and submits unlocked choice', async () => {
    const wrapper = mount(GalChoiceOverlay, {
      props: {
        gameKey: 'gal-demo-1',
        isGm: true,
        choice: {
          nodeId: 'n1',
          nodeName: 'School Gate',
          options: [
            { choice_id: 'c_walk', choice_label: 'Walk together', available: true, lock_hints: [] },
            {
              choice_id: 'c_confess',
              choice_label: 'Confess now',
              available: false,
              lock_hints: [{ type: 'affection.score', subject: 'Sakura', required: 80, current: 35 }],
            },
          ],
        },
      },
      global: { plugins: [i18n] },
    })

    const lockedBtn = wrapper.find('[data-testid="gal-choice-btn-c_confess"]')
    expect((lockedBtn.element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.find('[data-testid="gal-choice-lock-c_confess"]').exists()).toBe(true)

    await wrapper.find('[data-testid="gal-choice-btn-c_walk"]').trigger('click')
    await flushPromises()
    expect(mockSubmitIntent).toHaveBeenCalledWith('gal-demo-1', {
      type: 'adventure.node.complete',
      node_id: 'n1',
      choice_id: 'c_walk',
    })
  })

  it('renders ending overlay and locks composer instead of submitting when ended', async () => {
    seedDefaultMocks({
      adventure: {
        ok: true,
        adventure: {
          projection: {
            chapters: [{ id: 'ch1', name: 'Finale' }],
            nodes: [{ id: 'end-1', name: 'Golden Sunset', description: 'Memories kept forever.', type: 'ending' }],
            progress: {
              active_nodes: [],
              ended: true,
              ending_node_id: 'end-1',
            },
          },
        },
      },
    })

    const wrapper = mount(GalPlayPage, {
      global: { plugins: [i18n] },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="gal-ending-overlay"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Golden Sunset')
    expect(wrapper.text()).toContain('Memories kept forever.')
    expect(wrapper.find('[data-testid="gal-composer-input"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="gal-ending-locked-notice"]').exists()).toBe(true)
    expect(mockSubmitAction).not.toHaveBeenCalled()

    const endingOverlay = wrapper.findComponent(GalEndingOverlay)
    expect(endingOverlay.exists()).toBe(true)
  })

  it('opens social phone drawer and submits meet-character action prompt', async () => {
    seedDefaultMocks({
      adventure: {
        ok: true,
        adventure: {
          projection: {
            chapters: [{ id: 'ch1', name: 'Chapter 1' }],
            nodes: [{ id: 'n1', name: 'Classroom', chapter_id: 'ch1', transitions: [] }],
            progress: { active_nodes: ['n1'] },
          },
        },
      },
    })

    const wrapper = mount(GalPlayPage, {
      global: { plugins: [i18n] },
    })
    await flushPromises()

    await wrapper.find('[data-testid="gal-open-phone-btn"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="social-phone-drawer-stub"]').exists()).toBe(true)
    await wrapper.find('[data-testid="stub-meet-btn"]').trigger('click')
    await flushPromises()

    expect(mockSubmitAction).toHaveBeenCalledTimes(1)
    const sentPayload = mockSubmitAction.mock.calls[0]?.[1] as { action?: string }
    expect(sentPayload?.action).toBeTruthy()
  })

  it('renders quick actions as floating center-overlay strips and submits on click', async () => {
    seedDefaultMocks({
      detail: {
        quick_actions: ['Smile at Sakura', 'Wave hello', 'Ask about lunch', 'Stay quiet'],
      },
      adventure: {
        ok: true,
        adventure: {
          projection: {
            chapters: [{ id: 'ch1', name: 'Chapter 1' }],
            nodes: [{ id: 'n1', name: 'Courtyard', chapter_id: 'ch1', transitions: [] }],
            progress: { active_nodes: ['n1'] },
          },
        },
      },
    })

    const wrapper = mount(GalPlayPage, {
      global: { plugins: [i18n] },
    })
    await flushPromises()

    const quickGroup = wrapper.find('[data-testid="gal-quick-actions"]')
    expect(quickGroup.exists()).toBe(true)
    const buttons = quickGroup.findAll('button')
    expect(buttons).toHaveLength(4)
    expect(wrapper.find('[data-testid="gal-open-scene-image-btn"]').exists()).toBe(true)

    await buttons[0]!.trigger('click')
    await flushPromises()
    expect(mockSubmitAction).toHaveBeenCalledTimes(1)
    const sentPayload = mockSubmitAction.mock.calls[0]?.[1] as { text?: string }
    expect(sentPayload?.text).toBe('Smile at Sakura')
  })
})
