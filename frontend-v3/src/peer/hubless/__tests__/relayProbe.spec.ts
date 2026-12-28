import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { decodeHublessInvite, decodeManualOffer } from '@/peer/hubless/inviteFormats'
import {
  DEFAULT_RELAY_TARGET_COUNT,
  formatRelayHost,
  probeWebSocketRelay,
  selectHealthyRelays,
  type RelayProbeResult,
} from '@/peer/hubless/relayProbe'
import type { HublessRoomFactory, HublessRoomLike } from '@/peer/hubless/trysteroAdapter'
import { MAX_STUN_URLS, stunUrlsForPreset } from '@/peer/inviteCode'
import { usePeerSessionStore } from '@/peer/store/peerSession'

function makeMockRoom(): HublessRoomLike {
  return {
    ready: Promise.resolve(),
    makeAction: () => ({
      send: vi.fn(async () => undefined),
      onMessage: () => () => undefined,
      onProgress: () => () => undefined,
    }) as ReturnType<HublessRoomLike['makeAction']>,
    onPeerJoin: () => () => undefined,
    onPeerLeave: () => () => undefined,
    leave: vi.fn(async () => undefined),
  }
}

describe('P2P Nostr relay probing and multi-STUN resilience', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('selects fastest reachable relays and spills over to wave 2 when wave 1 relays fail', async () => {
    const pool = Array.from({ length: 16 }, (_, i) => `wss://relay-${i + 1}.example/`)
    const latencyByUrl = new Map<string, RelayProbeResult>()
    for (let i = 0; i < pool.length; i += 1) {
      const url = pool[i]!
      // Only 6 relays in the pool are alive, with distinct latencies.
      const alive = i < 6
      latencyByUrl.set(url, { url, ok: alive, latencyMs: alive ? (i + 1) * 40 : 2000 })
    }

    const res = await selectHealthyRelays({
      candidatePool: pool,
      targetCount: 5,
      batchSize: 6,
      probeFn: async (url) => latencyByUrl.get(url)!,
    })

    expect(res.relays).toHaveLength(5)
    expect(res.reachable).toBeGreaterThanOrEqual(5)
    // Results must be sorted fastest first.
    const latencies = res.relays.map(u => latencyByUrl.get(u)!.latencyMs)
    expect(latencies).toEqual([...latencies].sort((a, b) => a - b))
    expect(res.relays.every(u => latencyByUrl.get(u)!.ok)).toBe(true)
  })

  it('prioritizes fresh untried relays when excludeRelays is provided for rotation', async () => {
    const firstBatch = ['wss://a1.example/', 'wss://a2.example/', 'wss://a3.example/']
    const freshBatch = ['wss://b1.example/', 'wss://b2.example/', 'wss://b3.example/']
    const pool = [...firstBatch, ...freshBatch]

    const res = await selectHealthyRelays({
      candidatePool: pool,
      excludeRelays: firstBatch,
      targetCount: 3,
      batchSize: 3,
      probeFn: async (url) => ({ url, ok: true, latencyMs: 50 }),
    })

    expect(res.rotated).toBe(true)
    expect(new Set(res.relays)).toEqual(new Set(freshBatch))
  })

  it('exhausts fresh relays before filling gaps with faster previous selections', async () => {
    const fresh = Array.from({ length: 5 }, (_, i) => `wss://fresh-${i}.example/`)
    const previous = Array.from({ length: 5 }, (_, i) => `wss://old-${i}.example/`)
    for (const failed of [[], fresh.slice(3)]) {
      const result = await selectHealthyRelays({
        candidatePool: [...fresh, ...previous],
        excludeRelays: previous,
        targetCount: 5,
        probeFn: async (url) => ({ url, ok: !failed.includes(url), latencyMs: fresh.includes(url) ? 50 : 10 }),
      })
      expect(result.relays).toHaveLength(5)
      expect(new Set(result.relays.slice(0, 5 - failed.length))).toEqual(new Set(fresh.filter(url => !failed.includes(url))))
    }
  })

  it('defaults to 8 healthy relays for higher cross-network overlap and verifies Nostr REQ/EOSE protocol readiness', async () => {
    expect(DEFAULT_RELAY_TARGET_COUNT).toBe(8)
    const pool = Array.from({ length: 12 }, (_, i) => `wss://r${i + 1}.example/`)
    const defaultSelection = await selectHealthyRelays({
      candidatePool: pool,
      probeFn: async (url) => ({ url, ok: true, latencyMs: 35 }),
    })
    expect(defaultSelection.relays).toHaveLength(8)
    expect(formatRelayHost('wss://yabu.me/')).toBe('yabu.me')
    expect(formatRelayHost('wss://relay.example.org/nostr/')).toBe('relay.example.org/nostr')

    const sentByUrl = new Map<string, string[]>()
    class MockNostrWebSocket {
      static readonly OPEN = 1
      readyState = 0
      onopen: ((ev: Event) => void) | null = null
      onmessage: ((ev: MessageEvent) => void) | null = null
      onerror: ((ev: Event) => void) | null = null
      onclose: ((ev: CloseEvent) => void) | null = null
      constructor(readonly url: string) {
        queueMicrotask(() => {
          this.readyState = 1
          this.onopen?.(new Event('open'))
        })
      }
      send(data: string) {
        const list = sentByUrl.get(this.url) ?? []
        list.push(data)
        sentByUrl.set(this.url, list)
        const parsed = JSON.parse(data) as unknown[]
        if (parsed[0] !== 'REQ') return
        if (this.url.includes('good')) {
          queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(['EOSE', parsed[1]]) } as MessageEvent))
        } else if (this.url.includes('auth-blocked')) {
          queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(['CLOSED', parsed[1], 'auth-required: login']) } as MessageEvent))
        } else if (this.url.includes('notice-paid')) {
          queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(['NOTICE', 'restricted: paid relay only']) } as MessageEvent))
        }
      }
      close() {
        this.readyState = 3
      }
    }

    vi.stubGlobal('WebSocket', MockNostrWebSocket)
    try {
      const good = await probeWebSocketRelay('wss://good.example/', 1_500)
      const authBlocked = await probeWebSocketRelay('wss://auth-blocked.example/', 1_500)
      const noticePaid = await probeWebSocketRelay('wss://notice-paid.example/', 1_500)
      const quiet = await probeWebSocketRelay('wss://quiet.example/', 1_500)

      expect(good.ok).toBe(true)
      expect(sentByUrl.get('wss://good.example/')?.some(raw => raw.includes('"CLOSE"'))).toBe(true)
      expect(authBlocked.ok).toBe(false)
      expect(noticePaid.ok).toBe(false)
      expect(quiet.ok).toBe(true)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('discards the result of an old probe after resetting and starting a manual room', async () => {
    const store = usePeerSessionStore()
    let probeSignal: AbortSignal | undefined
    let finish!: (result: { relays: string[]; probed: number; reachable: number; rotated: boolean }) => void
    const pending = store.startHublessHost({
      gameKey: 'old', targets: [{}], stunUrls: [],
      roomFactory: async () => makeMockRoom(),
      relayProber: ({ signal }) => new Promise(resolve => {
        probeSignal = signal
        finish = resolve
      }),
      localApi: async () => ({}),
    })
    const outcome = pending.catch((error: unknown) => error)
    store.reset()
    expect(probeSignal?.aborted).toBe(true)
    await store.startMulti({
      mode: 'manual', isHost: true, localPeerId: 'host', hostPeerId: 'host', guestPeerIds: ['guest'],
      token: 'test', roomCode: 'new-room', websocketUrl: '', stunUrls: [], gameKey: 'new',
      localApi: async () => ({}),
    })
    finish({ relays: ['wss://late.example/'], probed: 1, reachable: 1, rotated: false })
    try {
      expect(await outcome).toMatchObject({ name: 'AbortError' })
      expect(store.gameKey).toBe('new')
      expect(store.mode).toBe('manual')
    } finally {
      store.reset()
    }
  })

  it('returns empty relays when every candidate fails', async () => {
    const res = await selectHealthyRelays({
      candidatePool: ['wss://dead-1.example/', 'wss://dead-2.example/'],
      targetCount: 5,
      probeFn: async (url) => ({ url, ok: false, latencyMs: 2400 }),
    })
    expect(res.relays).toEqual([])
    expect(res.reachable).toBe(0)
  })

  it('embeds probed relays into DFD1 invites and tracks activeRelays on peerSession', async () => {
    const store = usePeerSessionStore()
    const capturedConfigs: Array<string[] | undefined> = []
    const roomFactory: HublessRoomFactory = async (cfg) => {
      capturedConfigs.push(cfg.relayUrls)
      return makeMockRoom()
    }
    const chosen = ['wss://fast-1.example/', 'wss://fast-2.example/']

    const invites = await store.startHublessHost({
      gameKey: 'g-resilience',
      targets: [{ actorName: 'Player 1' }],
      stunUrls: stunUrlsForPreset('multi'),
      roomFactory,
      relayProber: async () => ({ relays: chosen, probed: 12, reachable: 2, rotated: false }),
      localApi: async () => ({ ok: true }),
    })

    expect(store.relaySelectionMode).toBe('auto')
    expect(store.activeRelays).toEqual(chosen)
    expect(capturedConfigs[0]).toEqual(chosen)
    const decoded = decodeHublessInvite(invites[0]!.inviteCode)
    expect(decoded.relays).toEqual(chosen)
    expect(decoded.stunUrls).toHaveLength(MAX_STUN_URLS)
    store.reset()
  })

  it('bypasses relay probing when custom relays are provided and fails clearly when auto probe finds none', async () => {
    const store = usePeerSessionStore()
    const prober = vi.fn(async () => ({ relays: [], probed: 12, reachable: 0, rotated: false }))
    const roomFactory: HublessRoomFactory = async () => makeMockRoom()

    // Custom relays -> prober is NEVER called
    await store.startHublessHost({
      gameKey: 'g-custom',
      targets: [{ actorName: 'P1' }],
      stunUrls: stunUrlsForPreset('multi'),
      relayUrls: ['wss://my-own-relay.example/'],
      roomFactory,
      relayProber: prober,
      localApi: async () => ({ ok: true }),
    })
    expect(prober).not.toHaveBeenCalled()
    expect(store.relaySelectionMode).toBe('custom')
    expect(store.activeRelays).toEqual(['wss://my-own-relay.example/'])
    store.reset()

    // Auto probe with 0 reachable -> fails fast with all_relays_unreachable
    await expect(store.startHublessHost({
      gameKey: 'g-fail',
      targets: [{ actorName: 'P1' }],
      stunUrls: stunUrlsForPreset('multi'),
      roomFactory,
      relayProber: prober,
      localApi: async () => ({ ok: true }),
    })).rejects.toThrow('all_relays_unreachable')
    expect(prober).toHaveBeenCalledTimes(1)
  })

  it('aborts slower probe signals on early settle and normalizes trailing slashes in excludeRelays', async () => {
    const abortedUrls: string[] = []
    const res = await selectHealthyRelays({
      candidatePool: ['wss://old-1.example', 'wss://fast-1.example', 'wss://fast-2.example', 'wss://slow.example'],
      excludeRelays: ['wss://old-1.example/'],
      targetCount: 2,
      batchSize: 4,
      timeoutMs: 2_000,
      probeFn: (url, _timeout, signal) => new Promise((resolve) => {
        if (url.includes('slow') || url.includes('old-1')) {
          signal?.addEventListener('abort', () => {
            abortedUrls.push(url)
            resolve({ url, ok: false, latencyMs: 2_000 })
          }, { once: true })
          return
        }
        resolve({ url, ok: true, latencyMs: 30 })
      }),
    })

    expect(new Set(res.relays)).toEqual(new Set(['wss://fast-1.example/', 'wss://fast-2.example/']))
    expect(abortedUrls.length).toBeGreaterThanOrEqual(1)
  })

  it('retains lastRelays when room connect fails so subsequent retry excludes the failed relays', async () => {
    const store = usePeerSessionStore()
    const failedRelays = ['wss://bad-1.example/', 'wss://bad-2.example/']
    const failingFactory: HublessRoomFactory = async () => ({
      ...makeMockRoom(),
      ready: Promise.reject(new Error('relay-failed')),
    })

    await expect(store.startHublessHost({
      gameKey: 'g-relay-fail',
      targets: [{ actorName: 'P1' }],
      stunUrls: stunUrlsForPreset('multi'),
      roomFactory: failingFactory,
      relayProber: async () => ({ relays: failedRelays, probed: 6, reachable: 2, rotated: false }),
      localApi: async () => ({ ok: true }),
    })).rejects.toThrow('relay-failed')

    expect(store.state).toBe('error')
    expect(store.activeRelays).toEqual([])
    expect(store.lastRelays).toEqual(failedRelays)
    store.reset()
    expect(store.lastRelays).toEqual([])
  })

  it('converts a late connect rejection into AbortError when another session replaces it', async () => {
    const store = usePeerSessionStore()
    let failConnect!: (err: Error) => void
    const pendingRoom: HublessRoomFactory = () => new Promise((_resolve, reject) => {
      failConnect = reject
    })

    const pending = store.startHublessHost({
      gameKey: 'old',
      targets: [{}],
      stunUrls: [],
      roomFactory: pendingRoom,
      relayProber: async () => ({ relays: ['wss://slow.example/'], probed: 1, reachable: 1, rotated: false }),
      localApi: async () => ({}),
    })
    const outcome = pending.catch((err: unknown) => err)
    await Promise.resolve()
    await Promise.resolve()

    await store.startMulti({
      mode: 'manual',
      isHost: true,
      localPeerId: 'host',
      hostPeerId: 'host',
      guestPeerIds: ['guest'],
      token: 'test',
      roomCode: 'new-room',
      websocketUrl: '',
      stunUrls: [],
      gameKey: 'new',
      localApi: async () => ({}),
    })
    failConnect(new Error('relay-failed'))

    try {
      expect(await outcome).toMatchObject({ name: 'AbortError' })
      expect(store.gameKey).toBe('new')
      expect(store.mode).toBe('manual')
      expect(store.state).not.toBe('error')
    } finally {
      store.reset()
    }
  })

  it('applies updated STUN/TURN settings to new manual offers without resetting an existing manual host session', async () => {
    const seenIceConfigs: Array<RTCConfiguration | undefined> = []
    class FakeRTCPeerConnection {
      localDescription: (RTCSessionDescriptionInit & { toJSON: () => RTCSessionDescriptionInit }) | null = null
      onicecandidate: ((ev: { candidate: RTCIceCandidate | null }) => void) | null = null
      onconnectionstatechange: (() => void) | null = null
      ondatachannel: ((ev: { channel: unknown }) => void) | null = null
      connectionState = 'new'
      constructor(config?: RTCConfiguration) {
        seenIceConfigs.push(config)
      }
      createDataChannel() {
        return { readyState: 'connecting', close: () => undefined, send: () => undefined }
      }
      async createOffer() {
        return { type: 'offer' as const, sdp: 'v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\n' }
      }
      async setLocalDescription(desc: RTCSessionDescriptionInit) {
        this.localDescription = { ...desc, toJSON: () => desc }
        queueMicrotask(() => this.onicecandidate?.({ candidate: null }))
      }
      close() {
        this.connectionState = 'closed'
      }
    }

    vi.stubGlobal('RTCPeerConnection', FakeRTCPeerConnection)
    const store = usePeerSessionStore()
    try {
      const first = await store.createManualHostOffer({
        gameKey: 'g-manual',
        target: { actorName: 'P1' },
        stunUrls: [],
        localApi: async () => ({}),
      })
      const firstRoomCode = store.roomCode
      const second = await store.createManualHostOffer({
        gameKey: 'g-manual',
        target: { actorName: 'P2' },
        stunUrls: ['stun:own.example:3478'],
        iceServers: [{ urls: 'turn:own.example:3478', username: 'u', credential: 'p' }],
        localApi: async () => ({}),
      })

      expect(store.roomCode).toBe(firstRoomCode)
      expect(decodeManualOffer(first.offerCode).stunUrls).toEqual([])
      expect(decodeManualOffer(second.offerCode).stunUrls).toEqual(['stun:own.example:3478'])
      expect(seenIceConfigs[0]?.iceServers).toEqual([])
      expect(seenIceConfigs[1]?.iceServers).toEqual([
        { urls: ['stun:own.example:3478'] },
        { urls: 'turn:own.example:3478', username: 'u', credential: 'p' },
      ])
    } finally {
      store.reset()
      vi.unstubAllGlobals()
    }
  })
})
