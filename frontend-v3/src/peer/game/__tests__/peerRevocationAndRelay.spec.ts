import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { MessageAction, MessageContext, PeerJoinContext, PeerLeaveContext } from 'trystero'
import { PeerRemoteGameClient } from '@/peer/game/PeerRemoteGameClient'
import { MultiPeerConnectionSession } from '@/peer/session/MultiPeerConnectionSession'
import type { HublessRoomFactory, HublessRoomLike } from '@/peer/hubless/trysteroAdapter'
import {
  decodeHublessInvite,
  decodeManualAnswer,
  decodeManualOffer,
  encodeHublessInvite,
  encodeManualAnswer,
  encodeManualOffer,
  randomToken,
} from '@/peer/hubless/inviteFormats'
import { PeerHostEventRelay } from '@/peer/game/PeerHostEventRelay'
import type { PeerGameEventPayload } from '@/peer/game/protocol'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { readPersistedPeerSession } from '@/peer/store/peerSessionStorage'

function createTrysteroV027InMemoryRoomBus(): HublessRoomFactory {
  type Listener = (data: unknown, context: MessageContext) => void
  const participants = new Map<string, {
    actions: Map<string, Listener>
    onJoin: Array<(ctx: PeerJoinContext) => void>
    onLeave: Array<(ctx: PeerLeaveContext) => void>
  }>()
  let seq = 0

  return async () => {
    const myTransportId = `tr_${++seq}`
    const entry = {
      actions: new Map<string, Listener>(),
      onJoin: [] as Array<(ctx: PeerJoinContext) => void>,
      onLeave: [] as Array<(ctx: PeerLeaveContext) => void>,
    }
    participants.set(myTransportId, entry)

    const room: HublessRoomLike = {
      ready: Promise.resolve(),
      makeAction<T>(namespace: string): MessageAction<T> {
        return {
          async send(data: T, options) {
            const target = options?.target
            const targets = typeof target === 'string'
              ? [target]
              : Array.isArray(target)
                ? target
                : [...participants.keys()].filter(id => id !== myTransportId)
            for (const tid of targets) {
              participants.get(tid)?.actions.get(namespace)?.(data, {
                peerId: myTransportId,
                userId: myTransportId,
                roles: [],
              })
            }
          },
          onMessage(cb) {
            entry.actions.set(namespace, cb as Listener)
            return () => {
              if (entry.actions.get(namespace) === cb) entry.actions.delete(namespace)
            }
          },
          onReceiveProgress: () => () => undefined,
          onReceive: () => () => undefined,
        }
      },
      onPeerJoin(cb) {
        entry.onJoin.push(cb)
        queueMicrotask(() => {
          for (const otherId of participants.keys()) {
            if (otherId !== myTransportId) {
              cb({ peerId: otherId, userId: otherId, roles: [] })
              participants.get(otherId)?.onJoin.forEach(fn => fn({ peerId: myTransportId, userId: myTransportId, roles: [] }))
            }
          }
        })
        return () => {
          const idx = entry.onJoin.indexOf(cb)
          if (idx >= 0) entry.onJoin.splice(idx, 1)
        }
      },
      onPeerLeave(cb) {
        entry.onLeave.push(cb)
        return () => {
          const idx = entry.onLeave.indexOf(cb)
          if (idx >= 0) entry.onLeave.splice(idx, 1)
        }
      },
      leave() {
        participants.delete(myTransportId)
        for (const other of participants.values()) {
          other.onLeave.forEach(fn => fn({ peerId: myTransportId, userId: myTransportId }))
        }
      },
    }
    return room
  }
}

describe('S2: Hubless codecs, Trystero 0.27 object-API adapter, revocation & multi-guest isolation', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    sessionStorage.clear()
  })

  it('subscribes appended manual seats without persisting pairing data', async () => {
    const store = usePeerSessionStore()
    const offer = vi.spyOn(MultiPeerConnectionSession.prototype, 'createManualOfferForPeer').mockResolvedValue('offer')
    const tickets: string[] = []
    const localApi = async (path: string) => {
      const url = new URL(path, 'http://localhost')
      if (url.pathname.endsWith('/sse-ticket')) {
        tickets.push(url.searchParams.get('user') || '')
        return {}
      }
      return { game_key: 'room', players: [{ user_id: 'a' }, { user_id: 'b' }] }
    }
    try {
      for (const actorId of ['a', 'b']) {
        const seat = await store.createManualHostOffer({
          gameKey: 'room', target: { actorId }, stunUrls: [], localApi,
        })
        await store.activeBridge()!.handle(seat.peerId, 'player.rebind', { user_id: actorId })
      }
      expect(store.manualSeats).toHaveLength(2)
      expect(tickets).toEqual(['a', 'b'])
      expect(readPersistedPeerSession()).toBeNull()
    } finally {
      store.stop()
      offer.mockRestore()
    }
  })

  it('round-trips DFD1 hubless invites and DFM1 manual offer/answer bundles', () => {
    const code = encodeHublessInvite({
      version: 1,
      mode: 'nostr',
      roomId: randomToken(16),
      roomSecret: randomToken(20),
      peerId: `p_${randomToken(10)}`,
      hostPeerId: `h_${randomToken(10)}`,
      seatProof: randomToken(16),
      gameKey: 'web|demo',
      gameTitle: 'Demo Table',
      actorName: 'Aria',
      expiresAt: new Date(Date.now() + 3600_000).toISOString(),
      stunUrls: ['stun:stun.cloudflare.com:3478'],
      relays: ['wss://relay.example.test'],
      experimentalScale: true,
    })
    expect(code.startsWith('DFD1-')).toBe(true)
    const decoded = decodeHublessInvite(code)
    expect(decoded.gameKey).toBe('web|demo')
    expect(decoded.actorName).toBe('Aria')
    expect(decoded.relays).toEqual(['wss://relay.example.test/'])
    expect(decoded.experimentalScale).toBe(true)

    const offerCode = encodeManualOffer({
      version: 1,
      kind: 'offer',
      roomId: randomToken(12),
      peerId: `p_${randomToken(10)}`,
      hostPeerId: `h_${randomToken(10)}`,
      seatProof: randomToken(16),
      gameKey: 'web|demo',
      expiresAt: new Date(Date.now() + 3600_000).toISOString(),
      stunUrls: [],
      sdp: 'v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\n',
      candidates: [],
    })
    expect(offerCode.startsWith('DFM1-O-')).toBe(true)
    expect(decodeManualOffer(offerCode).gameKey).toBe('web|demo')

    const answerCode = encodeManualAnswer({
      version: 1,
      kind: 'answer',
      roomId: randomToken(12),
      peerId: `p_${randomToken(10)}`,
      seatProof: randomToken(16),
      sdp: 'v=0\r\no=- 3 4 IN IP4 127.0.0.1\r\n',
      candidates: [],
    })
    expect(answerCode.startsWith('DFM1-A-')).toBe(true)
    expect(decodeManualAnswer(answerCode).sdp).toContain('v=0')
  })

  it('connects multiple guests over Trystero 0.27 object API, revokes seat in memory + persistence, and blocks rejoin after host restore', async () => {
    const roomFactory = createTrysteroV027InMemoryRoomBus()
    const hostStore = usePeerSessionStore()
    const invites = await hostStore.startHublessHost({
      gameKey: 'g1',
      gameTitle: 'Multi Table',
      targets: [
        { actorId: 'u1', actorName: 'Aria' },
        { actorId: 'u2', actorName: 'Bram' },
      ],
      stunUrls: [],
      roomFactory,
      localApi: async (path) => {
        if (path === '/games/g1') return { game_key: 'g1', player_access_open: true }
        if (path.includes('/characters')) return { players: [{ user_id: 'u1' }, { user_id: 'u2' }] }
        if (path.includes('/roll-requests/quick')) return { ok: true, roll: { expression: '1d20', total: 17 } }
        return { ok: true }
      },
    })
    expect(invites).toHaveLength(2)

    const inv1 = decodeHublessInvite(invites[0]!.inviteCode)
    const inv2 = decodeHublessInvite(invites[1]!.inviteCode)
    const guest1Events: PeerGameEventPayload[] = []
    let guest1Error = ''

    const mkGuest = (inv: typeof inv1, onErr?: (d: string) => void, onEv?: (e: PeerGameEventPayload) => void) =>
      new MultiPeerConnectionSession({
        mode: 'hubless',
        isHost: false,
        localPeerId: inv.peerId,
        token: inv.roomSecret,
        roomSecret: inv.roomSecret,
        hostPeerId: inv.hostPeerId,
        guestPeerIds: [inv.peerId],
        seatProofs: { [inv.peerId]: inv.seatProof },
        roomCode: inv.roomId,
        gameKey: 'g1',
        websocketUrl: '',
        stunUrls: [],
        hublessRoomFactory: roomFactory,
        onState: (st, detail) => { if (st === 'error') onErr?.(detail || '') },
        onPeerState: () => undefined,
        onGameEvent: onEv,
      })

    const guest1Session = mkGuest(inv1, d => { guest1Error = d }, ev => guest1Events.push(ev))
    const guest2Session = mkGuest(inv2)

    await guest1Session.connect()
    await new Promise(resolve => setTimeout(resolve, 25))
    expect(guest1Session.connectedPeerIds).toContain(inv1.hostPeerId)

    const client1 = new PeerRemoteGameClient(guest1Session, inv1.hostPeerId, 'g1', inv1.actorId)
    expect(await client1.rebindIdentity()).toBe(true)

    await guest2Session.connect()
    await new Promise(resolve => setTimeout(resolve, 25))
    expect(guest1Session.connectedPeerIds).toContain(inv1.hostPeerId)
    expect(guest2Session.connectedPeerIds).toContain(inv2.hostPeerId)

    const roll1 = await client1.tryApi<{ ok: boolean; roll: { total: number } }>('/games/g1/roll-requests/quick', {
      method: 'POST',
      body: JSON.stringify({ expression: '1d20' }),
    })
    expect(roll1.value?.roll.total).toBe(17)

    // Revoke Guest 1 -> must drop Guest 1 AND scrub persisted storage (while keeping Guest 2!)
    hostStore.revokePeer(inv1.peerId)
    await new Promise(resolve => setTimeout(resolve, 20))

    expect(guest1Events.some(e => e.event === 'sse.revoked')).toBe(true)
    expect(guest1Error).toBe('seat_revoked')
    expect(hostStore.hublessInvites.map(i => i.peerId)).toEqual([inv2.peerId])

    const persistedAfterRevoke = readPersistedPeerSession()
    expect(persistedAfterRevoke).not.toBeNull()
    expect(persistedAfterRevoke!.guestPeerIds).toEqual([inv2.peerId])
    expect(persistedAfterRevoke!.seatProofs?.[inv1.peerId]).toBeUndefined()
    expect(persistedAfterRevoke!.guestActorIds?.[inv1.peerId]).toBeUndefined()
    expect(persistedAfterRevoke!.boundActorIds?.[inv1.peerId]).toBeUndefined()

    // Regression: when remaining peer B binds/rebinds a character AFTER peer A was revoked,
    // persisted session state MUST keep peer A scrubbed (never resurrect revoked seats via stale closure!).
    const client2 = new PeerRemoteGameClient(guest2Session, inv2.hostPeerId, 'g1', inv2.actorId)
    expect(await client2.rebindIdentity()).toBe(true)
    const persistedAfterPeerBRebind = readPersistedPeerSession()
    expect(persistedAfterPeerBRebind).not.toBeNull()
    expect(persistedAfterPeerBRebind!.guestPeerIds).toEqual([inv2.peerId])
    expect(persistedAfterPeerBRebind!.guestPeerIds).toHaveLength(1)
    expect(persistedAfterPeerBRebind!.seatProofs?.[inv1.peerId]).toBeUndefined()
    expect(persistedAfterPeerBRebind!.hublessInvites?.map(inv => inv.peerId)).toEqual([inv2.peerId])
    expect(persistedAfterPeerBRebind!.boundActorIds?.[inv2.peerId]).toBe(inv2.actorId)

    // Old Guest 1 invite cannot reconnect BEFORE host reload
    let retryBeforeErr = ''
    const retryBefore = mkGuest(inv1, d => { retryBeforeErr = d })
    await retryBefore.connect()
    await new Promise(resolve => setTimeout(resolve, 25))
    expect(retryBefore.connectedPeerIds).toEqual([])
    expect(retryBeforeErr).toBe('seat_revoked')

    // Simulate Host page refresh: stop in-memory store, then restore from localStorage
    hostStore.stop()
    expect(hostStore.restore(async (path) => {
      if (path === '/games/g1') return { game_key: 'g1', player_access_open: true }
      if (path.includes('/characters')) return { players: [{ user_id: 'u1' }, { user_id: 'u2' }] }
      return { ok: true }
    }, roomFactory)).toBe(true)
    await new Promise(resolve => setTimeout(resolve, 25))

    // Old Guest 1 invite STILL cannot reconnect AFTER host refresh!
    let retryAfterErr = ''
    const retryAfter = mkGuest(inv1, d => { retryAfterErr = d })
    await retryAfter.connect()
    await new Promise(resolve => setTimeout(resolve, 25))
    expect(retryAfter.connectedPeerIds).toEqual([])
    expect(retryAfterErr).toBe('invalid_seat_proof')

    // Meanwhile Guest 2 CAN reconnect cleanly after host refresh!
    const guest2Rejoin = mkGuest(inv2)
    await guest2Rejoin.connect()
    await new Promise(resolve => setTimeout(resolve, 25))
    expect(guest2Rejoin.connectedPeerIds).toContain(inv2.hostPeerId)

    guest1Session.close()
    guest2Session.close()
    retryBefore.close()
    retryAfter.close()
    guest2Rejoin.close()
    hostStore.reset()
  })

  it('forwards seat-scoped SSE events and revocation per peer via PeerHostEventRelay', async () => {
    const emitted: Array<{ peerId: string; event: PeerGameEventPayload }> = []
    let fakeEs: {
      onmessage: ((ev: MessageEvent) => void) | null
      onopen: (() => void) | null
      onerror: (() => void) | null
      listeners: Map<string, Array<(ev: Event) => void>>
      addEventListener: (name: string, fn: (ev: Event) => void) => void
      close: ReturnType<typeof vi.fn>
    } | null = null

    const relay = new PeerHostEventRelay(
      'g1',
      async (path) => {
        expect(path).toContain('share=1&user=u1&delegate=1')
        return { ticket: 'tk_seat_u1' }
      },
      (peerId, event) => emitted.push({ peerId, event }),
      () => {
        const listeners = new Map<string, Array<(ev: Event) => void>>()
        fakeEs = {
          onmessage: null,
          onopen: null,
          onerror: null,
          listeners,
          addEventListener(name, fn) {
            listeners.set(name, [...(listeners.get(name) ?? []), fn])
          },
          close: vi.fn(),
        }
        return fakeEs as unknown as EventSource
      },
    )

    relay.watchSeat('p_1', 'u1')
    await new Promise(resolve => setTimeout(resolve, 10))
    expect(fakeEs).not.toBeNull()

    fakeEs!.onmessage?.({
      lastEventId: 'r3.p0.a2.s2',
      data: JSON.stringify({ type: 'narration', text: 'A door opens', internal_secret: 'nope' }),
    } as MessageEvent)
    expect(emitted).toHaveLength(1)
    expect(emitted[0]!.peerId).toBe('p_1')
    expect(emitted[0]!.event.event_type).toBe('narration')
    expect(emitted[0]!.event.payload).not.toHaveProperty('internal_secret')

    for (const fn of fakeEs!.listeners.get('revoked') ?? []) {
      fn({ data: JSON.stringify({ error_code: 'PLAYER_ACCESS_CLOSED' }) } as MessageEvent)
    }
    expect(emitted[1]!.event).toMatchObject({ event: 'sse.revoked', error_code: 'PLAYER_ACCESS_CLOSED' })
    expect(fakeEs!.close).toHaveBeenCalled()
    relay.closeAll()
  })
})
