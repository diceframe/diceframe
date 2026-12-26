import { computed, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { CheckResult, GameDetail, LogEntry, PlayerSeat, StorySequence } from '@/api/types'
import { i18n } from '@/lib/i18n'
import PlayChronicle from '../PlayChronicle.vue'
import { usePlayGameLoader } from '../usePlayGameLoader'
import { mergePendingRoundActions } from '../usePlayChronicleMotion'
import type { OptimisticPlayAction } from '../usePlayActions'

function makeDetail(overrides: Partial<GameDetail> = {}): GameDetail {
  return {
    game_key: 'demo|g1|bot',
    run_id: 'run-1',
    world_name: 'Bell Harbor',
    scene: 'Old Pier',
    state: 'active_action',
    round_number: 5,
    players: [],
    multiplayer: { submitted_actions: [] },
    round_check_results: [],
    manual_rolls: [],
    ...overrides,
  } as GameDetail
}

const PLAYERS: PlayerSeat[] = [
  { user_id: 'u1', character_name: '艾琳' } as PlayerSeat,
  { user_id: 'u2', character_name: '鲍勃' } as PlayerSeat,
]

describe('PlayChronicle turn-settlement order and anti-flicker', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('keeps strict vertical order with zero duplicate actions, phantom thinking card, or late trailing stream card across settlement', async () => {
    const checkR5: CheckResult = {
      check_id: 'chk-r5',
      actor_uid: 'u1',
      actor_name: '艾琳',
      label: '调查古钟',
      dice: '1d20',
      roll: 16,
      total: 18,
      dc: 12,
      verdict_code: 'success',
    }
    const baseLog: LogEntry[] = [
      {
        round: 4,
        actions: [{ user_id: 'u1', character_name: '艾琳', text: '走近渡口' }],
        gm_response: '渡口笼罩在灰雾里。',
      },
    ]

    const wrapper = mount(PlayChronicle, {
      props: {
        gameKey: 'demo|g1|bot',
        game: makeDetail({
          state: 'active_judgment',
          round_number: 5,
          multiplayer: {
            submitted_actions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
          },
          round_check_results: [checkR5],
        }),
        log: baseLog,
        players: PLAYERS,
        actorId: 'u1',
        gmTitle: 'DM',
        busy: true,
        optimisticAction: { user_id: 'u1', character_name: '艾琳', text: '我调查古钟', round_number: 5 },
        submittedActions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
        liveNarration: '钟声低沉地回荡，渡口恢复寂静。',
        liveStory: null,
      },
      global: { plugins: [createPinia(), i18n] },
    })

    // Step 1 (Streaming): R4 -> Player Action -> Check Card -> Live GM Stream (monotonic order!)
    const streamingHtml = wrapper.html()
    const iR4 = streamingHtml.indexOf('渡口笼罩在灰雾里。')
    const iAction = streamingHtml.indexOf('我调查古钟')
    const iCheck = streamingHtml.indexOf('调查古钟')
    const iLive = streamingHtml.indexOf('钟声低沉地回荡')
    expect(iR4).toBeGreaterThan(-1)
    expect(iAction).toBeGreaterThan(iR4)
    expect(iCheck).toBeGreaterThan(iAction)
    expect(iLive).toBeGreaterThan(iCheck)

    // Step 2 (Worst-case torn settlement):
    // log commits R5, liveNarration clears, BUT `game` still lags at round 5 with old
    // submitted_actions & round_check_results, optimisticAction wasn't cleared yet,
    // AND `busy` (POST /action HTTP) is STILL true!
    const committedLog: LogEntry[] = [
      ...baseLog,
      {
        round: 5,
        actions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
        check_results: [checkR5],
        gm_response: '钟声低沉地回荡，渡口恢复寂静。',
      },
    ]
    await wrapper.setProps({
      game: makeDetail({
        state: 'active_action',
        round_number: 5, // stale round_number still lagging!
        multiplayer: {
          submitted_actions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
        },
        round_check_results: [checkR5],
      }),
      log: committedLog,
      busy: true, // POST /action still finishing!
      optimisticAction: { user_id: 'u1', character_name: '艾琳', text: '我调查古钟', round_number: 5 },
      submittedActions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
      liveNarration: '',
    })
    await nextTick()

    const settledText = wrapper.text()
    // Player action must appear ONCE (inside R5, NEVER duplicated below R5 GM narration!)
    expect(settledText.split('我调查古钟').length - 1).toBe(1)
    // Phantom "GM · thinking" skeleton card must NOT pop up below the committed round!
    expect(wrapper.find('[data-testid="gm-thinking-card"]').exists()).toBe(false)
    // Cards settled from live stream omit re-entrance blink animation
    const round5Section = wrapper.get('section[data-round="5"]')
    expect(round5Section.findAll('.df-chronicle-enter')).toHaveLength(0)

    // Step 3 (Late trailing SSE/P2P delta arriving right after commit while idle):
    // must NOT resurrect a duplicate live stream card below R5!
    await wrapper.setProps({
      game: makeDetail({ state: 'active_action', round_number: 6 }),
      busy: false,
      optimisticAction: null,
      submittedActions: [],
      liveNarration: '渡口恢复寂静。',
    })
    await nextTick()
    expect(wrapper.text().split('渡口恢复寂静。').length - 1).toBe(1)

    // Step 4 (Player submits the EXACT SAME text in Round 6):
    // must render normally because opt.round_number (6) > lastLogRound (5)!
    await wrapper.setProps({
      liveNarration: '',
      optimisticAction: { user_id: 'u1', character_name: '艾琳', text: '我调查古钟', round_number: 6 },
    })
    await nextTick()
    expect(wrapper.text().split('我调查古钟').length - 1).toBe(2)

    wrapper.unmount()
  })

  it('suppresses late trailing dialogue story_update matching the just-committed round', async () => {
    const storyR5: StorySequence = {
      version: 1,
      segments: [
        { id: 'seg-1', kind: 'dialogue', speaker_id: 'npc-1', speaker_name: '守钟人', text: '潮水已经退去。' },
      ],
    }
    const wrapper = mount(PlayChronicle, {
      props: {
        gameKey: 'demo|story|bot',
        game: makeDetail({ state: 'active_action', round_number: 6 }),
        log: [{ round: 5, gm_response: '守钟人：潮水已经退去。', story: storyR5 }],
        players: PLAYERS,
        gmTitle: 'DM',
        busy: false,
        liveStory: storyR5,
      },
      global: { plugins: [createPinia(), i18n] },
    })
    await nextTick()
    expect(wrapper.text().split('潮水已经退去。').length - 1).toBe(1)
    wrapper.unmount()
  })

  it('never drops historical manual rolls from rounds older than the 20-round window to the bottom of the chronicle', () => {
    const longLog: LogEntry[] = Array.from({ length: 25 }, (_, i) => ({
      round: i + 1,
      gm_response: `第 ${i + 1} 轮剧情`,
    }))
    const wrapper = mount(PlayChronicle, {
      props: {
        gameKey: 'demo|long|bot',
        game: makeDetail({ round_number: 26 }),
        log: longLog,
        players: PLAYERS,
        gmTitle: 'DM',
        manualRolls: [
          { id: 'roll-old', round_number: 1, label: '远古检定', formula: '1d20', results: { u1: { total: 14 } } },
          { id: 'roll-active', round_number: 26, label: '当前自由骰', formula: '1d20', results: { u1: { total: 19 } } },
        ],
      },
      global: { plugins: [createPinia(), i18n] },
    })

    const cards = wrapper.findAll('[data-testid="manual-roll-timeline-card"]')
    expect(cards).toHaveLength(1)
    expect(cards[0]!.text()).toContain('当前自由骰')
    expect(wrapper.text()).not.toContain('远古检定')
    wrapper.unmount()
  })

  it('mergePendingRoundActions handles optimistic round_number and lagging serverList accurately', () => {
    const log: LogEntry[] = [
      { round: 5, actions: [{ user_id: 'u1', text: '继续前进' }], gm_response: '前方出现岔路。' },
    ]
    // Lagging detail (activeRound=5 <= lastLogRound=5): stale serverList & opt both suppressed
    expect(
      mergePendingRoundActions(
        [{ user_id: 'u1', text: '继续前进' }],
        { user_id: 'u1', text: '继续前进', round_number: 5 },
        log,
        5,
        () => ['继续前进'],
      ),
    ).toEqual([])

    // Synced detail (activeRound=6), stale Round 5 opt: suppressed even though activeRound incremented!
    expect(
      mergePendingRoundActions(
        [],
        { user_id: 'u1', text: '继续前进', round_number: 5 },
        log,
        6,
        () => ['继续前进'],
      ),
    ).toEqual([])

    // Synced detail (activeRound=6), genuine repeated Round 6 opt: PRESERVED!
    expect(
      mergePendingRoundActions(
        [],
        { user_id: 'u1', text: '继续前进', round_number: 6 },
        log,
        6,
        () => ['继续前进'],
      ),
    ).toHaveLength(1)
  })
})

describe('usePlayGameLoader atomic detail/log reconciliation', () => {
  function createDeferred<T>() {
    let resolve!: (val: T) => void
    const promise = new Promise<T>((r) => { resolve = r })
    return { promise, resolve }
  }

  function buildLoader(overrides: {
    detail?: (gk: string) => Promise<GameDetail>
    log?: (gk: string) => Promise<{ log?: LogEntry[]; check_reveals?: Record<string, unknown>; dice_reveal_mode?: 'auto' | 'click' }>
    characters?: (gk: string) => Promise<{ players?: PlayerSeat[]; npcs?: Array<Record<string, unknown>> }>
  }) {
    const game = ref<GameDetail | null>(makeDetail({
      state: 'active_judgment',
      round_number: 5,
      multiplayer: { submitted_actions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }] },
      round_check_results: [{ check_id: 'chk-5', roll: 16 }],
    }))
    const gameLog = ref<LogEntry[]>([{ round: 4, gm_response: 'R4' }])
    const optimisticAction = ref<OptimisticPlayAction | null>({
      user_id: 'u1',
      character_name: '艾琳',
      text: '我调查古钟',
      round_number: 5,
    })
    const clearLiveNarration = vi.fn()
    const snapshots: Array<{ round: number; logLen: number }> = []

    const loader = usePlayGameLoader({
      gameKey: computed(() => 'demo|g1|bot'),
      viewerQuery: computed(() => ({})),
      routeQuery: computed(() => ({})),
      game,
      rulesList: ref([]),
      players: ref([...PLAYERS]),
      activeUserId: ref('u1'),
      npcs: ref([]),
      ruleAttrs: ref([]),
      gameLog,
      checkReveals: ref({}),
      logDiceRevealMode: ref(''),
      privateMessages: ref([]),
      sceneBackdropUrl: ref(''),
      roundImages: ref({}),
      adventureChoice: ref(null),
      loading: ref(false),
      loadError: ref(''),
      submitting: ref(true),
      optimisticAction,
      isPreview: ref(false),
      delegate: ref(false),
      activeTab: ref('character'),
      sidebarOpen: ref(true),
      mobileDrawerOpen: ref(false),
      tableTalkVersion: ref(0),
      unreadTableTalk: ref(0),
      roomPasswordMode: ref('verify'),
      roomPasswordOpen: ref(false),
      clearLiveNarration,
      loadGameplay: async () => {},
      notifyError: vi.fn(),
      api: {
        detail: overrides.detail || (async () => makeDetail({ round_number: 6, state: 'active_action' })),
        characters: overrides.characters || (async () => ({ players: [...PLAYERS], npcs: [] })),
        log: overrides.log || (async () => ({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] })),
        privateLog: async () => ({ messages: [] }),
        playerContext: async () => ({ preview: false }),
        rules: async () => ({ rules: [] }),
        claimGm: async () => ({ ok: true }),
        adventure: async () => ({}),
      },
    })
    return { game, gameLog, optimisticAction, clearLiveNarration, loader, snapshots }
  }

  it('holds narrow detail-only update until paired log catch-up finishes so active cards never vanish ahead of log', async () => {
    const logDeferred = createDeferred<{ log: LogEntry[] }>()
    const logSpy = vi.fn(() => logDeferred.promise)
    const { game, gameLog, optimisticAction, clearLiveNarration, loader } = buildLoader({
      detail: async () => makeDetail({
        round_number: 6,
        state: 'active_action',
        multiplayer: { submitted_actions: [] },
        round_check_results: [],
      }),
      log: logSpy,
    })

    // Trigger narrow ['detail'] refresh (e.g. SSE `public_actions` / `state` arriving right at commit)
    const pending = loader.loadGame(['detail'])
    await Promise.resolve()
    await Promise.resolve()

    // While paired log catch-up is in flight, `game` MUST still hold Round 5 so live cards stay intact!
    expect(logSpy).toHaveBeenCalledTimes(1)
    expect(game.value?.round_number).toBe(5)
    expect(gameLog.value).toHaveLength(1)

    // Once log catch-up resolves, BOTH `game` (R6) and `gameLog` ([R4, R5]) commit atomically!
    logDeferred.resolve({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] })
    await pending

    expect(game.value?.round_number).toBe(6)
    expect(gameLog.value).toHaveLength(2)
    expect(clearLiveNarration).toHaveBeenCalledTimes(1)
    expect(optimisticAction.value).toBeNull()
  })

  it('does not tear an in-flight paired (detail + log) response when a concurrent narrow detail refresh starts', async () => {
    const detailA = createDeferred<GameDetail>()
    const logA = createDeferred<{ log: LogEntry[] }>()
    const detailB = createDeferred<GameDetail>()
    let detailCall = 0
    const { game, gameLog, loader } = buildLoader({
      detail: () => {
        detailCall += 1
        return detailCall === 1 ? detailA.promise : detailB.promise
      },
      log: () => logA.promise,
    })

    // Call A: paired ['detail', 'players', 'log'] (e.g. from usePlayActions after POST /action)
    const callA = loader.loadGame(['detail', 'players', 'log'])
    // Call B: concurrent narrow ['detail'] (e.g. SSE `public_actions`) starts before Call A finishes
    const callB = loader.loadGame(['detail'])

    // Call A finishes FIRST with Round 6 + Round 5 committed log!
    detailA.resolve(makeDetail({ round_number: 6, state: 'active_action' }))
    logA.resolve({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] })
    await callA

    // BOTH detail AND log from Call A MUST apply together (previously detailA was dropped while logA applied!)
    expect(game.value?.round_number).toBe(6)
    expect(gameLog.value).toHaveLength(2)

    // Call B finishes later with an even newer snapshot and applies cleanly
    detailB.resolve(makeDetail({ round_number: 6, state: 'active_action', scene: 'Harbor Gate' }))
    await callB
    expect(game.value?.scene).toBe('Harbor Gate')
  })

  it('recovers cleanly when a single Promise.all straddles finish_judgment (detail ahead of log, or log ahead of detail)', async () => {
    // Case 1: detail returns R6 while first log call still returned [R4]
    let logCalls = 0
    const c1 = buildLoader({
      detail: async () => makeDetail({ round_number: 6, state: 'active_action' }),
      log: async () => {
        logCalls += 1
        return logCalls === 1
          ? { log: [{ round: 4, gm_response: 'R4' }] }
          : { log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] }
      },
    })
    await c1.loader.loadGame(['detail', 'players', 'log'])
    expect(logCalls).toBe(2)
    expect(c1.game.value?.round_number).toBe(6)
    expect(c1.gameLog.value).toHaveLength(2)

    // Case 2: detail returns stale R5 while log already returned [R4, R5] -> triggers single catch-up detail
    let detailCalls = 0
    const c2 = buildLoader({
      detail: async () => {
        detailCalls += 1
        return detailCalls === 1
          ? makeDetail({ round_number: 5, state: 'active_judgment' })
          : makeDetail({ round_number: 6, state: 'active_action' })
      },
      log: async () => ({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] }),
    })
    await c2.loader.loadGame(['detail', 'players', 'log'])
    await Promise.resolve()
    await Promise.resolve()
    expect(detailCalls).toBe(2)
    expect(c2.game.value?.round_number).toBe(6)
    expect(c2.gameLog.value).toHaveLength(2)
  })
})
