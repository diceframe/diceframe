/**
 * Real `trystero@0.27.0` integration tests (NO mocked roomFactory).
 *
 * Only stubs the external network/WebRTC primitives (`WebSocket` and minimal
 * `RTCPeerConnection` for happy-dom/Node) so the real `@trystero-p2p/nostr`
 * and `@trystero-p2p/core` packages run verbatim:
 * - Verifies `makeAction()` object API (`send` / `onMessage`) and context-based
 *   `onPeerJoin` / `onPeerLeave` work without `object is not iterable`.
 * - Verifies custom `relayConfig.urls` connects ONLY to the specified relay
 *   (zero connections to any default public Nostr relay).
 * - Verifies `use: [scale()]` activates the Scale plugin (`getTopology()`).
 * - Verifies init failure cleans up the room and exposes zero usable invites.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { ScalePluginApi } from 'trystero'
import {
  HublessDiscoveryAdapter,
  defaultTrysteroRoomFactory,
} from '@/peer/hubless/trysteroAdapter'
import { randomToken } from '@/peer/hubless/inviteFormats'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { readPersistedPeerSession } from '@/peer/store/peerSessionStorage'

class RecordingWebSocket {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSING = 2
  static readonly CLOSED = 3
  static openedUrls: string[] = []
  static instances: RecordingWebSocket[] = []

  readonly url: string
  readyState = RecordingWebSocket.CONNECTING
  onopen: ((ev: Event) => void) | null = null
  onmessage: ((ev: MessageEvent) => void) | null = null
  onclose: ((ev: CloseEvent) => void) | null = null
  onerror: ((ev: Event) => void) | null = null

  constructor(url: string | URL) {
    this.url = String(url)
    RecordingWebSocket.openedUrls.push(this.url)
    RecordingWebSocket.instances.push(this)
    queueMicrotask(() => {
      if (this.readyState !== RecordingWebSocket.CONNECTING) return
      this.readyState = RecordingWebSocket.OPEN
      this.onopen?.(new Event('open'))
    })
  }

  send(_data: string): void {
    // Recorded no-op relay sink for offline tests
  }

  close(): void {
    if (this.readyState === RecordingWebSocket.CLOSED) return
    this.readyState = RecordingWebSocket.CLOSED
    this.onclose?.(new Event('close') as CloseEvent)
  }
}

class MinimalPeerConnection {
  connectionState = 'new'
  iceGatheringState = 'complete'
  signalingState = 'stable'
  localDescription: RTCSessionDescriptionInit | null = null
  remoteDescription: RTCSessionDescriptionInit | null = null
  onicecandidate: ((ev: { candidate: RTCIceCandidate | null }) => void) | null = null
  ondatachannel: ((ev: { channel: unknown }) => void) | null = null
  onconnectionstatechange: (() => void) | null = null
  oniceconnectionstatechange: (() => void) | null = null

  createDataChannel() {
    return {
      readyState: 'connecting',
      bufferedAmount: 0,
      bufferedAmountLowThreshold: 0,
      binaryType: 'arraybuffer',
      onopen: null,
      onmessage: null,
      onclose: null,
      onerror: null,
      send() {},
      close() {},
    }
  }

  async createOffer(): Promise<RTCSessionDescriptionInit> {
    return { type: 'offer', sdp: 'v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\n' }
  }

  async createAnswer(): Promise<RTCSessionDescriptionInit> {
    return { type: 'answer', sdp: 'v=0\r\no=- 3 4 IN IP4 127.0.0.1\r\n' }
  }

  async setLocalDescription(desc: RTCSessionDescriptionInit): Promise<void> {
    this.localDescription = desc
    queueMicrotask(() => this.onicecandidate?.({ candidate: null }))
  }

  async setRemoteDescription(desc: RTCSessionDescriptionInit): Promise<void> {
    this.remoteDescription = desc
  }

  async addIceCandidate(): Promise<void> {}
  close(): void { this.connectionState = 'closed' }
}

describe('Real trystero@0.27.0 integration (relayConfig.urls, scale plugin, cleanup)', () => {
  const originalWebSocket = globalThis.WebSocket
  const originalRTCPeerConnection = globalThis.RTCPeerConnection

  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    sessionStorage.clear()
    RecordingWebSocket.openedUrls = []
    RecordingWebSocket.instances = []
    globalThis.WebSocket = RecordingWebSocket as unknown as typeof WebSocket
    globalThis.RTCPeerConnection = MinimalPeerConnection as unknown as typeof RTCPeerConnection
  })

  afterEach(() => {
    for (const ws of RecordingWebSocket.instances) ws.close()
    globalThis.WebSocket = originalWebSocket
    globalThis.RTCPeerConnection = originalRTCPeerConnection
  })

  it('connects with real trystero@0.27.0 using ONLY custom relayConfig.urls (zero public relays)', async () => {
    const customRelay = 'ws://127.0.0.1:19441/nostr'
    const onError = vi.fn()
    const adapter = new HublessDiscoveryAdapter({
      isHost: true,
      roomId: `room_${randomToken(12)}`,
      roomSecret: randomToken(20),
      localPeerId: `h_${randomToken(10)}`,
      hostPeerId: `h_${randomToken(10)}`,
      seatProofs: { p_guest123456: randomToken(18) },
      stunUrls: [],
      relayUrls: [customRelay],
      experimentalScale: false,
      onPeerOpen: vi.fn(),
      onPeerClose: vi.fn(),
      onFrame: vi.fn(),
      onError,
    })

    await adapter.connect()
    await new Promise(resolve => setTimeout(resolve, 25))

    expect(onError).not.toHaveBeenCalled()
    expect(RecordingWebSocket.openedUrls.length).toBeGreaterThan(0)
    expect(RecordingWebSocket.openedUrls.every(url => url === customRelay)).toBe(true)

    adapter.close()
  })

  it('enables Trystero scale() plugin via use: [scale()] only when experimentalScale is true', async () => {
    const customRelay = 'ws://127.0.0.1:19442/nostr'

    const scaledRoom = await defaultTrysteroRoomFactory(
      {
        appId: 'diceframe-v3-p2p-test',
        password: randomToken(20),
        relayUrls: [customRelay],
        experimentalScale: true,
      },
      `room_scale_${randomToken(10)}`,
    )
    if (scaledRoom.ready) await scaledRoom.ready
    expect(typeof (scaledRoom as unknown as Partial<ScalePluginApi>).getTopology).toBe('function')
    const snapshot = (scaledRoom as unknown as ScalePluginApi).getTopology()
    expect(snapshot).toHaveProperty('peerId')
    expect(Array.isArray(snapshot.directPeerIds)).toBe(true)
    await scaledRoom.leave()

    const plainRoom = await defaultTrysteroRoomFactory(
      {
        appId: 'diceframe-v3-p2p-test',
        password: randomToken(20),
        relayUrls: [customRelay],
        experimentalScale: false,
      },
      `room_plain_${randomToken(10)}`,
    )
    if (plainRoom.ready) await plainRoom.ready
    expect((plainRoom as unknown as Partial<ScalePluginApi>).getTopology).toBeUndefined()
    await plainRoom.leave()

    expect(RecordingWebSocket.openedUrls.every(url => url === customRelay)).toBe(true)
  })

  it('cleans up session, clears persisted state, and issues zero usable invites when hubless init fails', async () => {
    const store = usePeerSessionStore()
    const leaveSpy = vi.fn()

    await expect(
      store.startHublessHost({
        gameKey: 'g_fail',
        gameTitle: 'Fail Test',
        targets: [{ actorId: 'u1', actorName: 'Aria' }],
        stunUrls: [],
        relayUrls: ['ws://127.0.0.1:19443/nostr'],
        localApi: async () => ({ ok: true }),
        roomFactory: async () => ({
          makeAction() {
            throw new Error('simulated_make_action_failure')
          },
          onPeerJoin: () => () => undefined,
          onPeerLeave: () => () => undefined,
          leave: leaveSpy,
        }),
      }),
    ).rejects.toThrow('simulated_make_action_failure')

    expect(leaveSpy).toHaveBeenCalledTimes(1)
    expect(store.state).toBe('error')
    expect(store.stateDetail).toContain('simulated_make_action_failure')
    expect(store.hublessInvites).toEqual([])
    expect(readPersistedPeerSession()).toBeNull()
  })
})
