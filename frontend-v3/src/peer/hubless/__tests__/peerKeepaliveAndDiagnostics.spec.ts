import { ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { RoomError } from 'trystero'
import { i18n } from '@/i18n'
import HostPeerBanner from '@/components/common/HostPeerBanner.vue'
import RelayStatusDetails from '@/components/common/RelayStatusDetails.vue'
import { useJoinPeerFlow } from '@/pages/player/useJoinPeerFlow'
import { activePeerGameClient } from '@/peer/game/bridge'
import { probeWebSocketRelay } from '@/peer/hubless/relayProbe'
import type { HublessRoomFactory, HublessRoomLike } from '@/peer/hubless/trysteroAdapter'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { readPersistedPeerSession } from '@/peer/store/peerSessionStorage'

const mocks = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  toastInfo: vi.fn(),
  toastConfirm: vi.fn(async () => true),
  copyToClipboard: vi.fn(async (_text: string) => true),
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({
    success: mocks.toastSuccess,
    error: mocks.toastError,
    info: mocks.toastInfo,
    confirm: mocks.toastConfirm,
  }),
}))

vi.mock('@/lib/browser', () => ({
  copyToClipboard: mocks.copyToClipboard,
}))

function createControllableRoom(options: { ready?: Promise<void> } = {}) {
  let errorHandler: ((err: RoomError) => unknown) | null = null
  const room: HublessRoomLike = {
    ready: options.ready ?? Promise.resolve(),
    makeAction: () => ({
      send: vi.fn(async () => undefined),
      onMessage: () => () => undefined,
      onReceive: () => () => undefined,
      onReceiveProgress: () => () => undefined,
    }) as ReturnType<HublessRoomLike['makeAction']>,
    onPeerJoin: () => () => undefined,
    onPeerLeave: () => () => undefined,
    onError: (cb) => {
      errorHandler = cb
      return () => { errorHandler = null }
    },
    leave: vi.fn(async () => undefined),
  }
  return {
    room,
    emitError(err: RoomError) {
      errorHandler?.(err)
    },
  }
}

describe('P2P host global keep-alive, non-destructive recovery, and relay/NAT diagnostics', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    sessionStorage.clear()
    i18n.global.locale.value = 'zh-CN'
    vi.clearAllMocks()
    mocks.toastConfirm.mockResolvedValue(true)
  })

  afterEach(() => {
    const store = usePeerSessionStore()
    store.reset()
    vi.unstubAllGlobals()
  })

  it('preserves persisted host room on transient restore failure and recovers on retryHostRestore', async () => {
    const store = usePeerSessionStore()
    const okRoom = createControllableRoom()
    await store.startHublessHost({
      gameKey: 'g-keep',
      gameTitle: 'Harbor Run',
      targets: [{ actorId: 'u2', actorName: 'Aria' }],
      stunUrls: [],
      relayUrls: ['wss://yabu.me/', 'wss://relay.ditto.pub/'],
      roomFactory: async () => okRoom.room,
      localApi: async () => ({ ok: true }),
    })
    const savedBeforeReload = readPersistedPeerSession()
    expect(savedBeforeReload).not.toBeNull()
    expect(savedBeforeReload?.isHost).toBe(true)

    // Simulate full page reload: clear in-memory store, keep localStorage
    store.stop()
    expect(readPersistedPeerSession()).not.toBeNull()

    // First auto-restore hits transient relay failure -> MUST preserve localStorage and expose pendingHostRestore!
    const failingFactory: HublessRoomFactory = async () => createControllableRoom({
      ready: Promise.reject(new Error('relay-failed')),
    }).room
    expect(store.restoreHostOnStartup(async () => ({ ok: true }), failingFactory)).toBe(true)
    await flushPromises()

    expect(store.state).toBe('error')
    expect(readPersistedPeerSession()?.roomCode).toBe(savedBeforeReload?.roomCode)
    expect(store.pendingHostRestore?.gameKey).toBe('g-keep')
    expect(store.restoringHost).toBe(false)

    // Retry reconnect succeeds -> clears pendingHostRestore and resumes polling live relays!
    const recoveredRoom = createControllableRoom()
    const socketSnapshot = {
      'wss://yabu.me': { readyState: 1 },
      'wss://relay.ditto.pub/': { readyState: 0 },
    }
    expect(store.retryHostRestore(async () => ({ ok: true }), async () => recoveredRoom.room, () => socketSnapshot)).toBe(true)
    await flushPromises()

    expect(store.pendingHostRestore).toBeNull()
    expect(store.isHost).toBe(true)
    expect(store.gameKey).toBe('g-keep')
    expect(store.hublessInvites).toHaveLength(1)
    expect(store.relayStatuses).toEqual([
      { url: 'wss://yabu.me/', state: 'open' },
      { url: 'wss://relay.ditto.pub/', state: 'connecting' },
    ])
    expect(store.connectedRelayCount).toBe(1)

    // Subsequent async relay outage on live host room ALSO preserves localStorage + exposes pendingHostRestore
    recoveredRoom.emitError({ code: 'relay-failed', message: 'all_down', appId: 'a', roomId: 'r' })
    expect(store.state).toBe('error')
    expect(store.pendingHostRestore?.gameKey).toBe('g-keep')
    expect(readPersistedPeerSession()?.roomCode).toBe(savedBeforeReload?.roomCode)
  })

  it('surfaces non-fatal peer-connect-failed NAT diagnostics without tearing down the room', async () => {
    const store = usePeerSessionStore()
    const ctrl = createControllableRoom()
    const socketState = {
      'wss://yabu.me': { readyState: 1 },
      'wss://dead.example': { readyState: 3 },
    }

    await store.startMulti({
      mode: 'hubless',
      isHost: false,
      localPeerId: 'p_guest1',
      hostPeerId: 'h_host1',
      guestPeerIds: ['p_guest1'],
      token: 'secret',
      roomCode: 'room-nat',
      websocketUrl: '',
      stunUrls: [],
      gameKey: 'g-nat',
      seatProofs: { p_guest1: 'proof' },
      roomSecret: 'secret',
      relayUrls: ['wss://yabu.me/', 'wss://dead.example/', 'wss://retired.example/'],
      hublessRoomFactory: async () => ctrl.room,
    }, undefined, { relaySocketsProvider: () => socketState })

    expect(store.relayStatuses).toEqual([
      { url: 'wss://yabu.me/', state: 'open' },
      { url: 'wss://dead.example/', state: 'closed' },
      { url: 'wss://retired.example/', state: 'closed' },
    ])

    ctrl.emitError({
      code: 'peer-connect-failed',
      peerId: 'tr-peer-1',
      turnConfigured: false,
      message: 'ice_failed',
      appId: 'a',
      roomId: 'room-nat',
    })

    // Room MUST stay waiting (NOT error/closed), while diagnostic immediately surfaces NAT hint!
    expect(store.state).toBe('waiting')
    expect(store.diagnostic).toEqual({
      code: 'peer_connect_failed',
      peerId: 'tr-peer-1',
      turnConfigured: false,
      message: 'ice_failed',
    })
  })

  it('renders HostPeerBanner live and offline-restore states with jump, retry, and end actions', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/overview', name: 'overview', component: { template: '<div />' } },
        { path: '/play', name: 'play', component: { template: '<div />' } },
      ],
    })
    await router.push('/overview')
    await router.isReady()

    const store = usePeerSessionStore()
    store.isHost = true
    store.mode = 'hubless'
    store.gameKey = 'g-banner'
    store.gameTitle = 'Grey Tide'
    store.state = 'waiting'
    store.peerStates = { p1: 'connected', p2: 'waiting' }
    store.relayStatuses = [
      { url: 'wss://yabu.me/', state: 'open' },
      { url: 'wss://relay.ditto.pub/', state: 'open' },
      { url: 'wss://soloco.nl/', state: 'closed' },
    ]

    const wrapper = mount(HostPeerBanner, {
      global: { plugins: [i18n, router] },
    })
    expect(wrapper.find('[data-testid="host-peer-banner"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Grey Tide')
    expect(wrapper.text()).toContain('1/2')
    expect(wrapper.get('[data-testid="host-banner-relay-count"]').text()).toContain('2/3')

    // Jump back to hosted game
    await wrapper.get('[data-testid="host-peer-goto-game"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('play')
    expect(router.currentRoute.value.query.game).toBe('g-banner')
    // Already on hosted game -> jump button hides
    expect(wrapper.find('[data-testid="host-peer-goto-game"]').exists()).toBe(false)

    // Switch to offline pendingHostRestore state
    store.isHost = false
    store.state = 'error'
    store.pendingHostRestore = {
      mode: 'hubless',
      isHost: true,
      localPeerId: 'h1',
      hostPeerId: 'h1',
      guestPeerIds: ['p1'],
      token: 't',
      roomCode: 'r',
      websocketUrl: '',
      stunUrls: [],
      gameKey: 'g-banner',
      gameTitle: 'Grey Tide',
      savedAt: Date.now(),
    }
    await flushPromises()

    const retrySpy = vi.spyOn(store, 'retryHostRestore').mockReturnValue(true)
    expect(wrapper.find('[data-testid="host-peer-restore-banner"]').exists()).toBe(true)
    await wrapper.get('[data-testid="host-peer-retry-btn"]').trigger('click')
    expect(retrySpy).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('renders RelayStatusDetails live statuses, copies open relays, shows NAT diagnostic, and runs guest self-probe', async () => {
    class ProbeMockWebSocket {
      static readonly OPEN = 1
      readyState = 0
      onopen: ((ev: Event) => void) | null = null
      onmessage: ((ev: MessageEvent) => void) | null = null
      onerror: ((ev: Event) => void) | null = null
      onclose: ((ev: CloseEvent) => void) | null = null
      constructor(readonly url: string) {
        queueMicrotask(() => {
          if (this.url.includes('yabu.me') || this.url.includes('ditto.pub')) {
            this.readyState = 1
            this.onopen?.(new Event('open'))
          } else {
            this.readyState = 3
            this.onerror?.(new Event('error'))
          }
        })
      }
      send(data: string) {
        const parsed = JSON.parse(data) as unknown[]
        if (parsed[0] === 'REQ') {
          queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(['EOSE', parsed[1]]) } as MessageEvent))
        }
      }
      close() { this.readyState = 3 }
    }
    vi.stubGlobal('WebSocket', ProbeMockWebSocket)

    const wrapper = mount(RelayStatusDetails, {
      props: {
        relayStatuses: [
          { url: 'wss://yabu.me/', state: 'open' },
          { url: 'wss://relay.ditto.pub/', state: 'open' },
          { url: 'wss://soloco.nl/', state: 'closed' },
        ],
        diagnostic: {
          code: 'peer_connect_failed',
          peerId: 'p1',
          turnConfigured: false,
          message: 'ice_failed',
        },
        allowSelfProbe: true,
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.get('[data-testid="direct-connect-nat-diagnostic"]').text()).toContain('TURN')
    const pills = wrapper.findAll('[data-testid="relay-status-pill"]')
    expect(pills).toHaveLength(3)
    expect(pills[0]?.attributes('data-relay-state')).toBe('open')
    expect(pills[2]?.attributes('data-relay-state')).toBe('closed')

    // Copy connected relays
    await wrapper.get('[data-testid="relay-copy-open-btn"]').trigger('click')
    await flushPromises()
    expect(mocks.copyToClipboard).toHaveBeenCalledWith('wss://yabu.me/, wss://relay.ditto.pub/')

    // Guest 1-click self-probe finds yabu.me & relay.ditto.pub and copies them for host
    await wrapper.get('[data-testid="relay-self-probe-btn"]').trigger('click')
    await new Promise(resolve => setTimeout(resolve, 250))
    await flushPromises()
    const probedItems = wrapper.findAll('[data-testid="relay-self-probe-item"]')
    expect(probedItems.length).toBeGreaterThanOrEqual(2)

    await wrapper.get('[data-testid="relay-self-probe-copy"]').trigger('click')
    await flushPromises()
    const copiedArg = mocks.copyToClipboard.mock.calls.at(-1)?.[0] as string
    expect(copiedArg).toContain('wss://yabu.me/')
    expect(copiedArg).toContain('wss://relay.ditto.pub/')
    wrapper.unmount()
  })

  it('never resurrects a seat revoked while restore connect is in flight (P1-4) and cleans up when revoking last seat', async () => {
    const store = usePeerSessionStore()
    const okRoom = createControllableRoom()
    const invites = await store.startHublessHost({
      gameKey: 'g-rev',
      targets: [{ actorId: 'u1', actorName: 'A' }, { actorId: 'u2', actorName: 'B' }],
      stunUrls: [],
      relayUrls: ['wss://yabu.me/'],
      roomFactory: async () => okRoom.room,
      localApi: async () => ({ ok: true }),
    })
    store.stop()

    let resolveReady!: () => void
    const deferredRoom = createControllableRoom({ ready: new Promise<void>(r => { resolveReady = r }) })
    expect(store.restoreHostOnStartup(async () => ({ ok: true }), async () => deferredRoom.room)).toBe(true)
    await flushPromises()

    // Revoke seat A BEFORE connect() finishes
    store.revokePeer(invites[0]!.peerId)
    expect(readPersistedPeerSession()?.guestPeerIds).toEqual([invites[1]!.peerId])

    // Now connect() resolves -> MUST NOT overwrite localStorage with stale 2-seat snapshot!
    resolveReady()
    await flushPromises()
    expect(readPersistedPeerSession()?.guestPeerIds).toEqual([invites[1]!.peerId])

    // Revoking the final remaining seat ends the empty hubless host room cleanly
    store.revokePeer(invites[1]!.peerId)
    expect(readPersistedPeerSession()).toBeNull()
    expect(store.state).toBe('idle')
  })

  it('catches early relay-failed before room.ready (P1-5), releases guest dead runtime on async error (P1-3), and hides HostPeerBanner on public routes (P1-1)', async () => {
    const store = usePeerSessionStore()
    // 1) Guest async relay-failed releases dead session + activePeerGameClient so retry succeeds
    const guestRoom1 = createControllableRoom()
    await store.startMulti({
      mode: 'hubless', isHost: false, localPeerId: 'p1', hostPeerId: 'h1', guestPeerIds: ['p1'],
      token: 'sec', roomCode: 'r1', websocketUrl: '', stunUrls: [], gameKey: 'g-guest',
      seatProofs: { p1: 'pf' }, roomSecret: 'sec', relayUrls: ['wss://yabu.me/'],
      hublessRoomFactory: async () => guestRoom1.room,
    })
    expect(activePeerGameClient()).not.toBeNull()
    guestRoom1.emitError({ code: 'relay-failed', message: 'down', appId: 'a', roomId: 'r1' })
    expect(store.state).toBe('error')
    expect(activePeerGameClient()).toBeNull()
    const guestRoom2 = createControllableRoom()
    expect(store.restore(async () => ({}), async () => guestRoom2.room)).toBe(true)
    await flushPromises()
    expect(store.state).toBe('waiting')
    store.reset()

    // 2) Early relay-failed fired BEFORE room.ready resolves is caught (P1-5)
    let resolveReady!: () => void
    let earlyCtrl!: ReturnType<typeof createControllableRoom>
    const earlyFactory: HublessRoomFactory = async () => {
      earlyCtrl = createControllableRoom({ ready: new Promise<void>(r => { resolveReady = r }) })
      return earlyCtrl.room
    }
    const pendingHost = store.startHublessHost({
      gameKey: 'g-early', targets: [{ actorName: 'P1' }], stunUrls: [], relayUrls: ['wss://yabu.me/'],
      roomFactory: earlyFactory, localApi: async () => ({ ok: true }),
    })
    await flushPromises()
    earlyCtrl.emitError({ code: 'relay-failed', message: 'fast_reject', appId: 'a', roomId: 'r-early' })
    resolveReady()
    await expect(pendingHost).rejects.toThrow('fast_reject')
    expect(store.state).toBe('error')
    expect(store.stateDetail).toBe('fast_reject')
    expect(readPersistedPeerSession()).toBeNull()

    // 3) HostPeerBanner hidden on public /login route + expired TTL clears pendingHostRestore (P1-1, P2-6)
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/login', name: 'login', meta: { public: true }, component: { template: '<div />' } }],
    })
    await router.push('/login')
    await router.isReady()
    store.isHost = true
    store.gameKey = 'g-secret'
    store.state = 'waiting'
    const wrapper = mount(HostPeerBanner, { global: { plugins: [i18n, router] } })
    expect(wrapper.find('[data-testid="host-peer-banner"]').exists()).toBe(false)
    wrapper.unmount()

    store.stop()
    localStorage.clear()
    store.pendingHostRestore = {
      mode: 'hubless', isHost: true, localPeerId: 'h1', hostPeerId: 'h1', guestPeerIds: ['p1'],
      token: 't', roomCode: 'r', websocketUrl: '', stunUrls: [], gameKey: 'g-expired', savedAt: 1,
    }
    expect(store.retryHostRestore(async () => ({}))).toBe(false)
    expect(store.pendingHostRestore).toBeNull()

    // 4) probeWebSocketRelay rejects NIP-42 AUTH frames and send() throws (P2-4)
    class AuthAndThrowWs {
      readyState = 1
      onopen: ((ev: Event) => void) | null = null
      onmessage: ((ev: MessageEvent) => void) | null = null
      onerror: ((ev: Event) => void) | null = null
      onclose: ((ev: CloseEvent) => void) | null = null
      constructor(readonly url: string) {
        queueMicrotask(() => this.onopen?.(new Event('open')))
      }
      send() {
        if (this.url.includes('throw')) throw new Error('InvalidStateError')
        queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(['AUTH', 'challenge-123']) } as MessageEvent))
      }
      close() { this.readyState = 3 }
    }
    vi.stubGlobal('WebSocket', AuthAndThrowWs)
    expect((await probeWebSocketRelay('wss://nip42.example/', 1000)).ok).toBe(false)
    expect((await probeWebSocketRelay('wss://throw.example/', 1000)).ok).toBe(false)

    // 5) Fast guest auth_rejected BEFORE JoinPage mounts still surfaces peerRoomGone (not generic peerConnectionMissing)
    store.reset()
    store.mode = 'hubless'
    store.isHost = false
    store.gameKey = 'g-fast-reject'
    store.errorGameKey = 'g-fast-reject'
    store.state = 'error'
    store.stateDetail = 'invalid_seat_proof'
    const errMsg = ref('')
    const joinFlow = useJoinPeerFlow({
      gameKey: ref('g-fast-reject'),
      isPeerJoin: ref(true),
      errMsg,
      router,
      t: key => i18n.global.t(key),
      loadRoom: async () => {},
    })
    expect(joinFlow.startPeerJoinFlow()).toBe(true)
    expect(errMsg.value).toBe(i18n.global.t('peerRoomGone'))
    joinFlow.stopPeerFlow()
  })
})
