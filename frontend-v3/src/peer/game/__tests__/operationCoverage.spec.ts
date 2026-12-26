import { describe, expect, it, vi } from 'vitest'
import {
  EXPLICIT_DEGRADED_OPERATIONS,
  PLAYER_OPERATION_BY_NAME,
  PLAYER_OPERATION_SPECS,
} from '@/peer/game/operationRegistry'
import { PeerHostGameBridge } from '@/peer/game/PeerHostGameBridge'
import { PeerRemoteGameClient, matchPlayerRoute } from '@/peer/game/PeerRemoteGameClient'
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

/**
 * T14 Coverage Gate: every player-accessible route from coverage.csv and
 * backend `access_control.share_endpoint_kind` MUST be either mapped in
 * `PLAYER_OPERATION_SPECS` (and matched by `matchPlayerRoute`) OR explicitly
 * classified in `EXPLICIT_DEGRADED_OPERATIONS`.
 */
const REQUIRED_PLAYER_ROUTES: ReadonlyArray<{ method: 'GET' | 'POST' | 'PUT' | 'PATCH'; sampleTail: string }> = [
  { method: 'GET', sampleTail: '' },
  { method: 'GET', sampleTail: '/characters' },
  { method: 'GET', sampleTail: '/character-cards' },
  { method: 'GET', sampleTail: '/log' },
  { method: 'GET', sampleTail: '/private-log' },
  { method: 'GET', sampleTail: '/table-talk' },
  { method: 'GET', sampleTail: '/speech' },
  { method: 'POST', sampleTail: '/say' },
  { method: 'GET', sampleTail: '/map' },
  { method: 'GET', sampleTail: '/player-context' },
  { method: 'GET', sampleTail: '/adventure' },
  { method: 'GET', sampleTail: '/gameplay-view' },
  { method: 'POST', sampleTail: '/gameplay-actions/choose' },
  { method: 'GET', sampleTail: '/profile' },
  { method: 'POST', sampleTail: '/profile/actions' },
  { method: 'GET', sampleTail: '/sheet-proposals' },
  { method: 'GET', sampleTail: '/travel/options' },
  { method: 'POST', sampleTail: '/travel/request' },
  { method: 'GET', sampleTail: '/roll-requests' },
  { method: 'POST', sampleTail: '/roll-requests/quick' },
  { method: 'POST', sampleTail: '/roll-requests/r1/roll' },
  { method: 'GET', sampleTail: '/check-modes' },
  { method: 'POST', sampleTail: '/check-modes/seats/p1/request' },
  { method: 'GET', sampleTail: '/recovery' },
  { method: 'POST', sampleTail: '/recovery/request' },
  { method: 'POST', sampleTail: '/recovery/claim' },
  { method: 'POST', sampleTail: '/players' },
  { method: 'POST', sampleTail: '/players/p1/away' },
  { method: 'POST', sampleTail: '/action' },
  { method: 'POST', sampleTail: '/kp-question' },
  { method: 'GET', sampleTail: '/available-actions' },
  { method: 'POST', sampleTail: '/intents' },
  { method: 'POST', sampleTail: '/decisions/d1' },
  { method: 'POST', sampleTail: '/combat/action' },
  { method: 'GET', sampleTail: '/tactical-scenes' },
  { method: 'GET', sampleTail: '/tactical-scene' },
  { method: 'GET', sampleTail: '/tactical-scenes/s1' },
  { method: 'PATCH', sampleTail: '/tactical-scenes/s1/placeables/tokens/t1' },
  { method: 'POST', sampleTail: '/checks/c1/luck' },
  { method: 'POST', sampleTail: '/checks/c1/reveal' },
  { method: 'POST', sampleTail: '/checks/c1/push/request' },
  { method: 'POST', sampleTail: '/payments/pay1' },
  { method: 'PUT', sampleTail: '/character/p1' },
  { method: 'PATCH', sampleTail: '/character/p1/profile' },
  { method: 'POST', sampleTail: '/character/p1/rest' },
  { method: 'GET', sampleTail: '/character/p1/rest/options' },
  { method: 'POST', sampleTail: '/character/p1/ritual' },
  { method: 'GET', sampleTail: '/character/p1/ritual/options' },
  { method: 'GET', sampleTail: '/character/p1/spells' },
  { method: 'POST', sampleTail: '/character/p1/advancement/preview' },
  { method: 'POST', sampleTail: '/character/p1/advancement/apply' },
  // Explicitly degraded routes must stay classified
  { method: 'POST', sampleTail: '/speech' },
  { method: 'POST', sampleTail: '/avatars' },
  { method: 'POST', sampleTail: '/sse-ticket' },
]

describe('T14: V3 player operation coverage gate & bridge parity', () => {
  it('classifies every player-accessible route with zero silent omissions', () => {
    const degradedKeys = new Set(
      EXPLICIT_DEGRADED_OPERATIONS.map(item => `${item.method} ${item.routePattern}`),
    )
    const missing: string[] = []
    for (const route of REQUIRED_PLAYER_ROUTES) {
      const matched = matchPlayerRoute(route.method, route.sampleTail, new URLSearchParams(), {})
      if (matched) {
        expect(PLAYER_OPERATION_BY_NAME[matched.operation]).toBeDefined()
        continue
      }
      if (!degradedKeys.has(`${route.method} ${route.sampleTail}`)) {
        missing.push(`${route.method} ${route.sampleTail}`)
      }
    }
    expect(missing).toEqual([])
    expect(PLAYER_OPERATION_SPECS.length).toBeGreaterThanOrEqual(50)
  })

  it('forwards free roll, table speech, shared character cards, tactical scene, and combat action through bridge', async () => {
    const calls: Array<{ path: string; method: string; body?: string }> = []
    const onMutation = vi.fn()
    const bridge = new PeerHostGameBridge(
      'g1',
      async (path, init) => {
        calls.push({ path, method: String(init?.method || 'GET'), body: typeof init?.body === 'string' ? init.body : undefined })
        if (path === '/games/g1') return { game_key: 'g1', player_access_open: true }
        if (path.includes('/character-cards')) return { cards: [{ id: 'shared-1', owner_scope: 'shared' }] }
        return { ok: true, path }
      },
      onMutation,
      { p_guest: 'u1' },
      { p_guest: 'u1' },
    )

    const fakeSession = {
      requestGame: (_peerId: string, op: string, payload: Record<string, unknown>) =>
        bridge.handle('p_guest', op as never, payload),
    } as unknown as MultiPeerConnectionSession
    const client = new PeerRemoteGameClient(fakeSession, 'h_host', 'g1', 'u1')

    const quickRoll = await client.tryApi<{ ok: boolean }>('/games/g1/roll-requests/quick', {
      method: 'POST',
      body: JSON.stringify({ expression: '1d20+3', label: 'Perception', visibility: 'public', evil_field: 'stripped' }),
    })
    expect(quickRoll.handled).toBe(true)
    const quickCall = calls.find(c => c.path.includes('/roll-requests/quick'))
    expect(quickCall).toBeDefined()
    expect(JSON.parse(quickCall!.body!)).not.toHaveProperty('evil_field')

    const speechRead = await client.tryApi('/games/g1/speech?since=c1')
    expect(speechRead.handled).toBe(true)
    expect(calls.some(c => c.path.includes('/speech?since=c1'))).toBe(true)

    const sayRes = await client.tryApi('/games/g1/say', {
      method: 'POST',
      body: JSON.stringify({ text: 'Hello table', mode: 'in_character', audience: 'table' }),
    })
    expect(sayRes.handled).toBe(true)
    expect(calls.some(c => c.path.includes('/say'))).toBe(true)

    const cardsRes = await client.tryApi<{ cards: Array<{ id: string }> }>('/games/g1/character-cards')
    expect(cardsRes.handled).toBe(true)
    expect(cardsRes.value?.cards).toHaveLength(1)
    expect(calls.some(c => c.path.includes('/character-cards') && c.path.includes('share=1'))).toBe(true)

    const scenesRes = await client.tryApi('/games/g1/tactical-scenes')
    const sceneRes = await client.tryApi('/games/g1/tactical-scene')
    const tokenMove = await client.tryApi('/games/g1/tactical-scenes/s1/placeables/tokens/tok1', {
      method: 'PATCH',
      body: JSON.stringify({ placeable: { x: 4, y: 5 }, expected_revision: 2 }),
    })
    const combatRes = await client.tryApi('/games/g1/combat/action', {
      method: 'POST',
      body: JSON.stringify({ action_id: 'attack', target_id: 'orc1', intent_id: 'i1' }),
    })
    expect(scenesRes.handled).toBe(true)
    expect(sceneRes.handled).toBe(true)
    expect(tokenMove.handled).toBe(true)
    expect(combatRes.handled).toBe(true)
    expect(onMutation).toHaveBeenCalled()
  })
})

describe('S2: Hubless invite codecs, offline Trystero adapter (T01), and seat-scoped event relay (T03/T07)', () => {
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
    })
    expect(code.startsWith('DFD1-')).toBe(true)
    const decoded = decodeHublessInvite(code)
    expect(decoded.gameKey).toBe('web|demo')
    expect(decoded.actorName).toBe('Aria')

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

  it('connects host and guest end-to-end in hubless mode with ZERO Hub calls and forwards seat-scoped events (T01/T03)', async () => {
    // In-memory simulated Trystero room bus (zero network / zero Hub).
    type Listener = (data: unknown, fromTransportId: string) => void
    const participants = new Map<string, {
      actions: Map<string, Listener>
      onJoin: Array<(id: string) => void>
      onLeave: Array<(id: string) => void>
    }>()
    let seq = 0
    const roomFactory: HublessRoomFactory = async () => {
      const myTransportId = `tr_${++seq}`
      const entry = {
        actions: new Map<string, Listener>(),
        onJoin: [] as Array<(id: string) => void>,
        onLeave: [] as Array<(id: string) => void>,
      }
      participants.set(myTransportId, entry)
      const room: HublessRoomLike = {
        makeAction<T>(namespace: string) {
          const send = async (data: T, target?: string | string[] | null) => {
            const targets = typeof target === 'string'
              ? [target]
              : Array.isArray(target)
                ? target
                : [...participants.keys()].filter(id => id !== myTransportId)
            for (const tid of targets) {
              participants.get(tid)?.actions.get(namespace)?.(data, myTransportId)
            }
            return []
          }
          const onReceive = (cb: (data: T, peerId: string) => void) => {
            entry.actions.set(namespace, cb as Listener)
          }
          return [send, onReceive]
        },
        onPeerJoin(cb) {
          entry.onJoin.push(cb)
          queueMicrotask(() => {
            for (const otherId of participants.keys()) {
              if (otherId !== myTransportId) {
                cb(otherId)
                participants.get(otherId)?.onJoin.forEach(fn => fn(myTransportId))
              }
            }
          })
        },
        onPeerLeave(cb) {
          entry.onLeave.push(cb)
        },
        leave() {
          participants.delete(myTransportId)
          for (const other of participants.values()) {
            other.onLeave.forEach(fn => fn(myTransportId))
          }
        },
      }
      return room
    }

    const roomSecret = randomToken(20)
    const seatProof = randomToken(18)
    const hostPeerId = 'h_hostpeer1234'
    const guestPeerId = 'p_guestpeer1234'
    const guestEvents: PeerGameEventPayload[] = []
    let guestCaps: readonly string[] = []

    const hostBridge = new PeerHostGameBridge(
      'g1',
      async (path, init) => {
        if (path === '/games/g1') return { game_key: 'g1', player_access_open: true }
        if (path.includes('/roll-requests/quick')) {
          return { ok: true, roll: { expression: '1d20', total: 17 }, method: init?.method }
        }
        return { ok: true }
      },
      () => undefined,
      { [guestPeerId]: 'u1' },
      { [guestPeerId]: 'u1' },
    )

    const hostSession = new MultiPeerConnectionSession({
      mode: 'hubless',
      isHost: true,
      localPeerId: hostPeerId,
      token: roomSecret,
      roomSecret,
      hostPeerId,
      guestPeerIds: [guestPeerId],
      seatProofs: { [guestPeerId]: seatProof },
      roomCode: 'room_zero_hub_1234',
      gameKey: 'g1',
      websocketUrl: '',
      stunUrls: [],
      hublessRoomFactory: roomFactory,
      onState: () => undefined,
      onPeerState: () => undefined,
      onGameRequest: (pid, op, payload) => hostBridge.handle(pid, op, payload),
    })

    const guestSession = new MultiPeerConnectionSession({
      mode: 'hubless',
      isHost: false,
      localPeerId: guestPeerId,
      token: roomSecret,
      roomSecret,
      hostPeerId,
      guestPeerIds: [guestPeerId],
      seatProofs: { [guestPeerId]: seatProof },
      roomCode: 'room_zero_hub_1234',
      gameKey: 'g1',
      websocketUrl: '',
      stunUrls: [],
      hublessRoomFactory: roomFactory,
      onState: () => undefined,
      onPeerState: () => undefined,
      onPeerCapabilities: (_pid, caps) => { guestCaps = caps },
      onGameEvent: ev => guestEvents.push(ev),
    })

    hostSession.connect()
    guestSession.connect()
    await new Promise(resolve => setTimeout(resolve, 30))

    expect(hostSession.connectedPeerIds).toContain(guestPeerId)
    expect(guestSession.connectedPeerIds).toContain(hostPeerId)
    expect(guestCaps).toContain('rolls')
    expect(guestCaps).toContain('sse_events')

    const client = new PeerRemoteGameClient(guestSession, hostPeerId, 'g1', 'u1')
    const roll = await client.tryApi<{ ok: boolean; roll: { total: number } }>('/games/g1/roll-requests/quick', {
      method: 'POST',
      body: JSON.stringify({ expression: '1d20' }),
    })
    expect(roll.value?.roll.total).toBe(17)

    // Host emits a seat-scoped SSE event (e.g. background settlement after host action)
    hostSession.sendGameEvent(guestPeerId, {
      event: 'sse.event',
      event_type: 'public_actions',
      cursor: 'r2.p0.a1.s1',
      payload: { type: 'public_actions' },
    })
    await new Promise(resolve => setTimeout(resolve, 10))
    expect(guestEvents.some(e => e.event === 'sse.event' && e.event_type === 'public_actions')).toBe(true)

    hostSession.close()
    guestSession.close()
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

    // Revocation forwards sse.revoked and closes local EventSource
    for (const fn of fakeEs!.listeners.get('revoked') ?? []) {
      fn({ data: JSON.stringify({ error_code: 'PLAYER_ACCESS_CLOSED' }) } as MessageEvent)
    }
    expect(emitted[1]!.event).toMatchObject({ event: 'sse.revoked', error_code: 'PLAYER_ACCESS_CLOSED' })
    expect(fakeEs!.close).toHaveBeenCalled()
    relay.closeAll()
  })
})
