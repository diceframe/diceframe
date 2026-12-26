import { computed, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import type { GameDetail, LogEntry, PlayerSeat } from '@/api/types'
import { usePlayGameLoader } from '../usePlayGameLoader'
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

describe('usePlayGameLoader atomic detail/log reconciliation', () => {
  function createDeferred<T>() {
    let resolve!: (val: T) => void
    let reject!: (err: unknown) => void
    const promise = new Promise<T>((res, rej) => {
      resolve = res
      reject = rej
    })
    return { promise, resolve, reject }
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
    const players = ref<PlayerSeat[]>([...PLAYERS])
    const gameLog = ref<LogEntry[]>([{ round: 4, gm_response: 'R4' }])
    const optimisticAction = ref<OptimisticPlayAction | null>({
      user_id: 'u1',
      character_name: '艾琳',
      text: '我调查古钟',
      round_number: 5,
    })
    const clearLiveNarration = vi.fn()
    const notifyError = vi.fn()
    const loadError = ref('')

    const loader = usePlayGameLoader({
      gameKey: computed(() => 'demo|g1|bot'),
      viewerQuery: computed(() => ({})),
      routeQuery: computed(() => ({})),
      game,
      rulesList: ref([]),
      players,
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
      loadError,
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
      notifyError,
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
    return { game, players, gameLog, optimisticAction, clearLiveNarration, notifyError, loadError, loader }
  }

  it('holds narrow detail-only update until paired log catch-up finishes and commits atomically', async () => {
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

    const pending = loader.loadGame(['detail'])
    await Promise.resolve()
    await Promise.resolve()

    expect(logSpy).toHaveBeenCalledTimes(1)
    expect(game.value?.round_number).toBe(5)
    expect(gameLog.value).toHaveLength(1)

    logDeferred.resolve({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] })
    await pending

    expect(game.value?.round_number).toBe(6)
    expect(gameLog.value).toHaveLength(2)
    expect(clearLiveNarration).toHaveBeenCalledTimes(1)
    expect(optimisticAction.value).toBeNull()
  })

  it('fails closed and surfaces error when paired log catch-up fails (P1-4a)', async () => {
    const { game, gameLog, clearLiveNarration, notifyError, loader } = buildLoader({
      detail: async () => makeDetail({ round_number: 6, state: 'active_action' }),
      log: async () => { throw new Error('log_network_boom') },
    })

    await loader.loadGame(['detail'])

    // Must NOT commit torn R6 detail when R5 log failed to load
    expect(game.value?.round_number).toBe(5)
    expect(gameLog.value).toHaveLength(1)
    expect(clearLiveNarration).not.toHaveBeenCalled()
    expect(notifyError).toHaveBeenCalledWith('log_network_boom')
  })

  it('still applies players from an earlier paired load even if a newer narrow detail completes during catch-up (P1-4b)', async () => {
    const catchupLog = createDeferred<{ log: LogEntry[] }>()
    let detailCalls = 0
    let logCalls = 0
    const updatedPlayers: PlayerSeat[] = [
      { user_id: 'u1', character_name: '艾琳', character_sheet: { hp: 7 } } as unknown as PlayerSeat,
    ]
    const { game, players, loader } = buildLoader({
      detail: async () => {
        detailCalls += 1
        return makeDetail({ round_number: 6, state: 'active_action', scene: detailCalls === 1 ? 'First' : 'Second' })
      },
      characters: async () => ({ players: updatedPlayers, npcs: [] }),
      log: () => {
        logCalls += 1
        if (logCalls === 1) return Promise.resolve({ log: [{ round: 4, gm_response: 'R4' }] })
        if (logCalls === 2) return catchupLog.promise
        return Promise.resolve({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] })
      },
    })

    const callA = loader.loadGame(['detail', 'players', 'log'])
    await Promise.resolve()
    await Promise.resolve()

    // While callA waits on catchupLog, a newer narrow ['detail'] completes first!
    await loader.loadGame(['detail'])
    expect(game.value?.scene).toBe('Second')

    // Now callA resumes: its stale detail is skipped, but its fresh `players` MUST apply!
    catchupLog.resolve({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] })
    await callA
    expect(game.value?.scene).toBe('Second')
    expect((players.value[0]?.character_sheet as { hp?: number } | undefined)?.hp).toBe(7)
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

    const callA = loader.loadGame(['detail', 'players', 'log'])
    const callB = loader.loadGame(['detail'])

    detailA.resolve(makeDetail({ round_number: 6, state: 'active_action' }))
    logA.resolve({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] })
    await callA

    expect(game.value?.round_number).toBe(6)
    expect(gameLog.value).toHaveLength(2)

    detailB.resolve(makeDetail({ round_number: 6, state: 'active_action', scene: 'Harbor Gate' }))
    await callB
    expect(game.value?.scene).toBe('Harbor Gate')
  })

  it('awaits paired detail catch-up when log lands ahead of detail before resolving loadGame (P2-2)', async () => {
    const detailCatchup = createDeferred<GameDetail>()
    let detailCalls = 0
    const { game, gameLog, loader } = buildLoader({
      detail: () => {
        detailCalls += 1
        return detailCalls === 1
          ? Promise.resolve(makeDetail({ round_number: 5, state: 'active_judgment' }))
          : detailCatchup.promise
      },
      log: async () => ({ log: [{ round: 4, gm_response: 'R4' }, { round: 5, gm_response: 'R5' }] }),
    })

    let settled = false
    const pending = loader.loadGame(['detail', 'players', 'log']).then(() => { settled = true })
    await Promise.resolve()
    await Promise.resolve()
    await Promise.resolve()

    // loadGame MUST NOT resolve while the paired detail catch-up is still pending!
    expect(detailCalls).toBe(2)
    expect(settled).toBe(false)

    detailCatchup.resolve(makeDetail({ round_number: 6, state: 'active_action' }))
    await pending
    expect(settled).toBe(true)
    expect(game.value?.round_number).toBe(6)
    expect(gameLog.value).toHaveLength(2)
  })

  it('invalidates older in-flight narrow detail when a full load fails and clears game (P2-5)', async () => {
    const narrowDetail = createDeferred<GameDetail>()
    let detailCalls = 0
    const { game, loadError, loader } = buildLoader({
      detail: () => {
        detailCalls += 1
        if (detailCalls === 1) return narrowDetail.promise
        return Promise.reject(new Error('room_gone'))
      },
    })

    const narrow = loader.loadGame(['detail'])
    await loader.loadGame()
    expect(game.value).toBeNull()
    expect(loadError.value).toBe('room_gone')

    // Late resolution of the older narrow detail MUST NOT overwrite the error state!
    narrowDetail.resolve(makeDetail({ round_number: 5, state: 'active_action' }))
    await narrow
    expect(game.value).toBeNull()
    expect(loadError.value).toBe('room_gone')
  })
})
