import { computed, defineComponent, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { GameDetail, Player } from '@/api/types'
import { usePlaySessionLifecycle } from '@/features/play/usePlaySessionLifecycle'
import { usePlaySeatActions } from '@/features/play/usePlaySeatActions'
import { usePlayTableActions } from '@/features/play/usePlayTableActions'
import { useGame } from '@/composables/useGame'

const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  apiBlob: vi.fn(),
  hasAccessToken: vi.fn(() => true),
  gameEventSource: vi.fn(),
  activePeerGameClient: vi.fn<() => { gameKey: string; subscribe: (cb: () => void) => () => void } | null>(() => null),
  route: { query: {} as Record<string, string>, name: 'play' },
}))

vi.mock('@/api/client', () => ({
  api: mocks.api,
  apiBlob: mocks.apiBlob,
  hasAccessToken: () => mocks.hasAccessToken(),
  isNotFoundError: (error: unknown) => Boolean((error as { status?: number })?.status === 404),
  isPlayerAccessClosedError: () => false,
  retryOnRateLimit: <T>(request: () => Promise<T>) => request(),
  gameEventSource: mocks.gameEventSource,
}))
vi.mock('@/peer/game/bridge', () => ({
  activePeerGameClient: () => mocks.activePeerGameClient(),
}))
vi.mock('@/api/generatedImages', () => ({
  generateCurrentRoundImage: vi.fn(),
}))
vi.mock('@/api/sceneImages', () => ({
  fileToBase64: vi.fn(),
  resolveGameSceneImageUrl: vi.fn(async () => ''),
  revokeSceneImageUrl: vi.fn(),
}))
vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => mocks.route,
  }
})

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

async function createPlayRouter() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/play', name: 'play', component: { template: '<div />' } },
      { path: '/join', name: 'join', component: { template: '<div />' } },
    ],
  })
  await router.push({ name: 'play', query: { game: 'room-a' } })
  await router.isReady()
  return router
}

describe('usePlaySessionLifecycle', () => {
  beforeEach(() => {
    mocks.api.mockReset()
    mocks.apiBlob.mockReset()
    mocks.hasAccessToken.mockReturnValue(true)
    mocks.gameEventSource.mockReset()
    mocks.activePeerGameClient.mockReturnValue(null)
    mocks.route.query = { game: 'room-a' }
    localStorage.clear()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('discards late loadPlayContext responses after switching rooms and aborts prior session signal', async () => {
    const router = await createPlayRouter()
    const currentGame = ref('room-a')
    const userId = ref('')
    const isGm = computed(() => true)
    const error = ref('')
    const reportError = vi.fn()

    const roomAChars = deferred<{ rule_meta: { rule_id: string }; rule_attrs: never[] }>()
    const roomBChars = deferred<{ rule_meta: { rule_id: string }; rule_attrs: never[] }>()
    let roomASignal: AbortSignal | undefined
    let roomBSignal: AbortSignal | undefined

    mocks.api.mockImplementation(async (path: string, init?: RequestInit) => {
      if (path === '/games/room-a/characters') {
        roomASignal = init?.signal ?? undefined
        return roomAChars.promise
      }
      if (path === '/games/room-b/characters') {
        roomBSignal = init?.signal ?? undefined
        return roomBChars.promise
      }
      if (path === '/games/room-a/health?include_resolved=true') return { events: [{ id: 'old-err', resolved: false }] }
      if (path === '/games/room-b/health?include_resolved=true') return { events: [{ id: 'new-ok', resolved: true }] }
      if (path === '/games/room-a/player-context') return { preview: true }
      if (path === '/games/room-b/player-context') return { preview: false }
      return {}
    })

    let session!: ReturnType<typeof usePlaySessionLifecycle>
    const wrapper = mount(defineComponent({
      setup() {
        session = usePlaySessionLifecycle({
          game: {
            currentGame,
            userId,
            isGm,
            error,
            refresh: async () => true,
            connect: () => undefined,
          },
          route: router.currentRoute.value,
          router,
          formatError: cause => String(cause),
          reportError,
        })
        return () => null
      },
    }))

    const snapA = session.capture()
    const loadA = session.loadPlayContext()
    await flushPromises()

    // The session's AbortSignal reaches the network layer, not just the snapshot.
    expect(roomASignal).toBeDefined()
    expect(roomASignal?.aborted).toBe(false)

    // Switch to room-b while room-a's /characters request is still in flight.
    currentGame.value = 'room-b'
    expect(snapA.signal.aborted).toBe(true)
    expect(snapA.isCurrent()).toBe(false)
    expect(roomASignal?.aborted).toBe(true)

    const loadB = session.loadPlayContext()
    roomBChars.resolve({ rule_meta: { rule_id: 'dnd2024' }, rule_attrs: [] })
    await loadB
    await flushPromises()

    expect(roomBSignal?.aborted).toBe(false)
    expect(session.ruleMeta.value.rule_id).toBe('dnd2024')
    expect(session.preview.value).toBe(false)
    expect(session.unresolvedHealthCount.value).toBe(0)

    // Now room-a's stale response finally arrives; it must be ignored completely.
    roomAChars.resolve({ rule_meta: { rule_id: 'coc7e' }, rule_attrs: [] })
    await loadA
    await flushPromises()

    expect(session.ruleMeta.value.rule_id).toBe('dnd2024')
    expect(session.preview.value).toBe(false)
    expect(session.unresolvedHealthCount.value).toBe(0)
    expect(reportError).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('prevents duplicate in-flight submissions and resets cleanly on room switch', async () => {
    const router = await createPlayRouter()
    const currentGame = ref('room-a')
    const userId = ref('')
    const isGm = computed(() => true)
    const error = ref('')
    const detail = ref<GameDetail | null>({ game_key: 'room-a', state: 'active_action' } as GameDetail)
    const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }

    const advanceA = deferred<{ ok: boolean }>()
    const advanceB = deferred<{ ok: boolean }>()
    mocks.api.mockImplementation(async (path: string) => {
      if (path === '/games/room-a/advance') return advanceA.promise
      if (path === '/games/room-b/advance') return advanceB.promise
      return {}
    })

    let session!: ReturnType<typeof usePlaySessionLifecycle>
    let table!: ReturnType<typeof usePlayTableActions>
    const wrapper = mount(defineComponent({
      setup() {
        session = usePlaySessionLifecycle({
          game: { currentGame, userId, isGm, error, refresh: async () => true, connect: () => undefined },
          route: router.currentRoute.value,
          router,
          formatError: cause => String(cause),
          reportError: message => toast.error(message),
        })
        table = usePlayTableActions({
          session,
          currentGame,
          detail,
          ruleMeta: session.ruleMeta,
          locale: ref('zh-CN'),
          economyCurrencySystem: computed(() => null),
          pendingCheckDecisionsCount: computed(() => 0),
          continueAsFailure: computed(() => false),
          refreshGame: async () => true,
          reloadPlayContext: async () => undefined,
          t: key => key,
          formatError: cause => String(cause),
          confirm: async () => true,
          toast,
        })
        return () => null
      },
    }))

    // Double-firing advance while first request is in-flight only sends one POST.
    const first = table.command('advance', { force: true })
    const duplicate = table.command('advance', { force: true })
    await duplicate
    expect(mocks.api).toHaveBeenCalledTimes(1)
    expect(session.isActionBusy('command:advance')).toBe(true)
    expect(table.gmThinking.value).toBe(true)

    // Switch to room-b: new room is not blocked by room-a's in-flight advance.
    currentGame.value = 'room-b'
    expect(session.isActionBusy('command:advance')).toBe(false)
    expect(table.gmThinking.value).toBe(false)

    const secondRoomCall = table.command('advance', { force: true })
    expect(mocks.api).toHaveBeenCalledTimes(2)
    expect(table.gmThinking.value).toBe(true)

    // Room-a's late completion must NOT clear room-b's gmThinking or fire a toast.
    advanceA.resolve({ ok: true })
    await first
    await flushPromises()
    expect(table.gmThinking.value).toBe(true)
    expect(toast.success).not.toHaveBeenCalled()

    advanceB.resolve({ ok: true })
    await secondRoomCall
    await flushPromises()
    expect(table.gmThinking.value).toBe(false)
    expect(toast.success).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('ignores stale SSE messages after reconnect and preserves P2P peer subscription parity on room switch', async () => {
    vi.useFakeTimers()
    const firstSource = {
      onmessage: null as ((event: MessageEvent) => void) | null,
      onopen: null as (() => void) | null,
      onerror: null as (() => void) | null,
      close: vi.fn(),
      addEventListener: vi.fn(),
    }
    const secondSource = {
      onmessage: null as ((event: MessageEvent) => void) | null,
      onopen: null as (() => void) | null,
      onerror: null as (() => void) | null,
      close: vi.fn(),
      addEventListener: vi.fn(),
    }
    mocks.gameEventSource
      .mockResolvedValueOnce(firstSource)
      .mockResolvedValueOnce(secondSource)
    mocks.api.mockImplementation(async (path: string) => (
      path.endsWith('/characters') ? { players: [] }
        : path.endsWith('/map') ? { locations: [] }
          : path.endsWith('/log') ? { log: [] }
            : path.endsWith('/private-log') ? { messages: [] }
              : path.endsWith('/table-talk') ? { exchanges: [] }
                : { gm_uid: 'gm', world_id: '', world_name: 'Room' }
    ))

    let game!: ReturnType<typeof useGame>
    const wrapper = mount(defineComponent({
      setup() {
        game = useGame()
        return () => null
      },
    }))

    await game.connect()
    // Reconnect replaces firstSource with secondSource.
    await game.connect()
    expect(firstSource.close).toHaveBeenCalledTimes(1)

    // Late narration-delta from old closed EventSource must be ignored.
    firstSource.onmessage!(new MessageEvent('message', { data: JSON.stringify({ type: 'narration_delta', text: 'stale-text' }) }))
    expect(game.liveNarration.value).toBe('')

    // Current EventSource delivers narration cleanly.
    secondSource.onmessage!(new MessageEvent('message', { data: JSON.stringify({ type: 'narration_delta', text: 'fresh-text' }) }))
    expect(game.liveNarration.value).toBe('fresh-text')

    // Switch to a P2P room: old narration clears, peer subscriber triggers refresh only for active peer room.
    let peerListener: (() => void) | null = null
    const unsubscribe = vi.fn()
    mocks.activePeerGameClient.mockReturnValue({
      gameKey: 'peer-room',
      subscribe: (cb) => {
        peerListener = cb
        return unsubscribe
      },
    })
    await game.selectGame('peer-room')
    expect(game.liveNarration.value).toBe('')
    expect(secondSource.close).toHaveBeenCalledTimes(1)
    expect(peerListener).toBeTypeOf('function')

    mocks.api.mockClear()
    peerListener!()
    await vi.advanceTimersByTimeAsync(120)
    await flushPromises()
    expect(mocks.api).toHaveBeenCalledWith('/games/peer-room')

    // Switching away from peer-room unsubscribes and ignores any stray late peer callback.
    const strayPeerCallback = peerListener!
    mocks.activePeerGameClient.mockReturnValue(null)
    mocks.gameEventSource.mockResolvedValueOnce(secondSource)
    await game.selectGame('room-c')
    expect(unsubscribe).toHaveBeenCalledTimes(1)

    mocks.api.mockClear()
    strayPeerCallback()
    await vi.advanceTimersByTimeAsync(120)
    await flushPromises()
    expect(mocks.api).not.toHaveBeenCalled()

    wrapper.unmount()
  })

  it('ignores reset/restart/kick/forceAdvance confirmations that resolve after a room switch', async () => {
    const router = await createPlayRouter()
    const currentGame = ref('room-a')
    const userId = ref('')
    const isGm = computed(() => true)
    const error = ref('')
    const detail = ref<GameDetail | null>({ game_key: 'room-a' } as GameDetail)
    const players = ref<Player[]>([])
    const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }
    const confirmation = deferred<boolean>()
    const confirm = vi.fn(() => confirmation.promise)
    mocks.api.mockResolvedValue({})

    let session!: ReturnType<typeof usePlaySessionLifecycle>
    let table!: ReturnType<typeof usePlayTableActions>
    let seats!: ReturnType<typeof usePlaySeatActions>
    const wrapper = mount(defineComponent({
      setup() {
        session = usePlaySessionLifecycle({
          game: { currentGame, userId, isGm, error, refresh: async () => true, connect: () => undefined },
          route: router.currentRoute.value,
          router,
          formatError: cause => String(cause),
          reportError: message => toast.error(message),
        })
        table = usePlayTableActions({
          session,
          currentGame,
          detail,
          ruleMeta: session.ruleMeta,
          locale: ref('zh-CN'),
          economyCurrencySystem: computed(() => null),
          pendingCheckDecisionsCount: computed(() => 0),
          continueAsFailure: computed(() => false),
          refreshGame: async () => true,
          reloadPlayContext: async () => undefined,
          t: key => key,
          formatError: cause => String(cause),
          confirm,
          toast,
        })
        seats = usePlaySeatActions({
          session,
          router,
          currentGame,
          detail,
          players,
          player: computed(() => players.value[0]),
          isGm,
          actorId: computed(() => userId.value),
          ruleMeta: session.ruleMeta,
          preview: session.preview,
          delegate: session.delegate,
          hasRulesAwareCharacters: computed(() => false),
          ensureSettingsLoaded: async () => undefined,
          refreshGame: async () => true,
          t: key => key,
          formatError: cause => String(cause),
          confirm,
          toast,
        })
        return () => null
      },
    }))

    const reset = table.lifecycle('reset')
    const restart = table.lifecycle('restart')
    const forceAdvance = table.onForceAdvance()
    const kick = seats.kick('seat-1')
    await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(4)

    // Every dialog was opened for room-a; switching rooms before the answer
    // must make the answer a no-op instead of mutating room-b.
    currentGame.value = 'room-b'
    confirmation.resolve(true)
    await Promise.all([reset, restart, forceAdvance, kick])
    await flushPromises()

    expect(mocks.api).not.toHaveBeenCalled()
    expect(toast.success).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('drops a revoked event from the previous room connection after switching', async () => {
    function makeSource() {
      const listeners: Record<string, ((event: MessageEvent) => void)[]> = {}
      return {
        onmessage: null as ((event: MessageEvent) => void) | null,
        onopen: null as (() => void) | null,
        onerror: null as (() => void) | null,
        close: vi.fn(),
        addEventListener(type: string, listener: (event: MessageEvent) => void) {
          (listeners[type] ||= []).push(listener)
        },
        emit(type: string, data: unknown) {
          for (const listener of listeners[type] || []) {
            listener(new MessageEvent(type, { data: JSON.stringify(data) }))
          }
        },
      }
    }
    const firstSource = makeSource()
    const secondSource = makeSource()
    mocks.gameEventSource
      .mockResolvedValueOnce(firstSource)
      .mockResolvedValueOnce(secondSource)
    mocks.api.mockImplementation(async (path: string) => (
      path.endsWith('/characters') ? { players: [] }
        : path.endsWith('/map') ? { locations: [] }
          : path.endsWith('/log') ? { log: [] }
            : path.endsWith('/private-log') ? { messages: [] }
              : path.endsWith('/table-talk') ? { exchanges: [] }
                : { gm_uid: 'gm', world_id: '' }
    ))

    let game!: ReturnType<typeof useGame>
    const wrapper = mount(defineComponent({
      setup() {
        game = useGame()
        return () => null
      },
    }))

    await game.connect()
    await game.selectGame('room-b')
    // room-a's stream is closed on switch, but a queued revocation frame must
    // still be dropped rather than closing access for the new room.
    firstSource.emit('revoked', { error_code: 'PLAYER_ACCESS_CLOSED' })
    await flushPromises()

    expect(game.accessClosed.value).toBe(false)
    expect(game.error.value).toBe('')
    wrapper.unmount()
  })
})
