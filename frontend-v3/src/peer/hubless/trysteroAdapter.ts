/**
 * Isolated Hubless WebRTC Discovery Adapter backed by Trystero (Nostr strategy).
 *
 * Design boundaries (HANDOFF §4.1, §5):
 * - Lazily imports `trystero` ONLY when a user explicitly starts/joins a Hubless
 *   room. Zero third-party connections at startup or during solo play.
 * - Uses Trystero 0.27's real object-based `makeAction()` API (`send`, `onMessage`)
 *   and context-based `onPeerJoin` / `onPeerLeave` without masking casts.
 * - Passes custom relays via `relayConfig.urls` and Scale via `use: [scale()]`.
 * - Enforces authenticated host-star binding via per-seat `seatProof` before any
 *   application frame is delivered to the host game bridge.
 */

import type {
  DataPayload,
  DataPayloadValue,
  MessageAction,
  MessageContext,
  NostrRoomConfig,
  PeerJoinContext,
  PeerLeaveContext,
  ReplayListenerOptions,
  Room,
  RoomError,
  Unsubscribe,
} from 'trystero'
import { normalizeRelayUrlKey } from '@/peer/hubless/relayProbe'

export type RelaySocketState = 'open' | 'connecting' | 'closed'

export interface RelaySocketStatus {
  url: string
  state: RelaySocketState
}

export type HublessDiagnosticCode = 'peer_connect_failed' | 'handshake_failed'

export interface HublessDiagnosticEvent {
  code: HublessDiagnosticCode
  peerId: string
  turnConfigured?: boolean
  message: string
}

export type RelaySocketsProvider = () => Record<string, Pick<WebSocket, 'readyState'>>

export interface HublessRoomLike {
  ready?: Promise<void>
  makeAction<T = DataPayload>(
    namespace: [T] extends [DataPayloadValue<T>] ? string : never,
  ): MessageAction<T>
  onPeerJoin(cb: (context: PeerJoinContext) => unknown, options?: ReplayListenerOptions): Unsubscribe
  onPeerLeave(cb: (context: PeerLeaveContext) => unknown): Unsubscribe
  onError?(cb: (error: RoomError) => unknown): Unsubscribe
  leave(): Promise<void> | void
}

export interface HublessJoinConfig {
  appId: string
  password: string
  relayUrls?: string[]
  rtcConfig?: RTCConfiguration
  /** Experimental Trystero multi-hop relay (opt-in only, off by default). */
  experimentalScale?: boolean
}

export type HublessRoomFactory = (config: HublessJoinConfig, roomId: string) => Promise<HublessRoomLike>

export interface HublessAdapterOptions {
  isHost: boolean
  roomId: string
  roomSecret: string
  localPeerId: string
  hostPeerId: string
  /** Host: map of expected guest peerId -> seatProof. Guest: single entry for self. */
  seatProofs: Readonly<Record<string, string>>
  stunUrls: readonly string[]
  iceServers?: readonly RTCIceServer[]
  relayUrls?: readonly string[]
  experimentalScale?: boolean
  roomFactory?: HublessRoomFactory
  relaySocketsProvider?: RelaySocketsProvider
  onPeerOpen: (logicalPeerId: string) => void
  onPeerClose: (logicalPeerId: string, reason: string) => void
  onFrame: (logicalPeerId: string, rawFrame: string) => void
  onError: (detail: string) => void
  onDiagnostic?: (event: HublessDiagnosticEvent) => void
}

type AuthPacket =
  | {
      kind: 'auth'
      peerId: string
      seatProof: string
      isHost: boolean
    }
  | {
      kind: 'auth_challenge'
    }
  | {
      kind: 'auth_rejected'
      reason: string
    }

const APP_ID = 'diceframe-v3-p2p'

let loadedGetRelaySockets: (() => Record<string, WebSocket>) | null = null

export function readLoadedTrysteroRelaySockets(): Record<string, WebSocket> {
  return loadedGetRelaySockets ? loadedGetRelaySockets() : {}
}

export const HUBLESS_INSECURE_CONTEXT = 'hubless_insecure_context'

/**
 * P2P identity generation requires WebCrypto (`crypto.subtle`), which browsers
 * only expose in secure contexts (HTTPS or localhost/127.0.0.1). Plain-HTTP LAN
 * access (e.g. Docker port published and opened via http://<ip>:<port>) would
 * otherwise surface a raw `reading 'generateKey'` TypeError from Trystero.
 */
export function isHublessSecureContextAvailable(): boolean {
  if (typeof window !== 'undefined' && window.isSecureContext === false) return false
  return typeof globalThis.crypto?.subtle !== 'undefined'
}

export async function defaultTrysteroRoomFactory(
  config: HublessJoinConfig,
  roomId: string,
): Promise<HublessRoomLike> {
  if (!isHublessSecureContextAvailable()) {
    throw new Error(HUBLESS_INSECURE_CONTEXT)
  }
  // trystero@0.27.0 default export uses Nostr strategy directly (HANDOFF §5).
  const mod = await import('trystero')
  if (typeof mod.getRelaySockets === 'function') {
    loadedGetRelaySockets = mod.getRelaySockets
  }
  const baseConfig: NostrRoomConfig = {
    appId: config.appId,
    password: config.password,
    ...(config.relayUrls?.length ? { relayConfig: { urls: [...config.relayUrls] } } : {}),
    ...(config.rtcConfig ? { rtcConfig: config.rtcConfig } : {}),
  }
  const room: Room = config.experimentalScale
    ? mod.joinRoom({ ...baseConfig, use: [mod.scale()] }, roomId)
    : mod.joinRoom(baseConfig, roomId)
  return room
}

export class HublessDiscoveryAdapter {
  private room: HublessRoomLike | null = null
  private authAction: MessageAction<AuthPacket> | null = null
  private frameAction: MessageAction<string> | null = null
  private readonly unsubscribers: Unsubscribe[] = []
  private readonly seatProofs: Map<string, string>
  private readonly revokedPeers = new Set<string>()
  private readonly logicalByTransport = new Map<string, string>()
  private readonly transportByLogical = new Map<string, string>()
  private readonly observedRelayUrls = new Set<string>()
  private closed = false

  constructor(private readonly options: HublessAdapterOptions) {
    this.seatProofs = new Map(Object.entries(options.seatProofs))
  }

  async connect(): Promise<void> {
    if (this.closed) return
    const iceServers: RTCIceServer[] = []
    if (this.options.stunUrls.length) iceServers.push({ urls: [...this.options.stunUrls] })
    if (this.options.iceServers?.length) iceServers.push(...this.options.iceServers)
    const factory = this.options.roomFactory ?? defaultTrysteroRoomFactory
    let createdRoom: HublessRoomLike | null = null
    try {
      const room = await factory(
        {
          appId: APP_ID,
          password: this.options.roomSecret,
          ...(this.options.relayUrls?.length ? { relayUrls: [...this.options.relayUrls] } : {}),
          rtcConfig: { iceServers },
          experimentalScale: this.options.experimentalScale,
        },
        this.options.roomId,
      )
      createdRoom = room
      if (this.closed) {
        await room.leave()
        return
      }
      // Subscribe to room errors BEFORE awaiting room.ready so fast relay-failed
      // events fired during IndexedDB/WebCrypto init are never missed.
      let earlyFatalError = ''
      let readySettled = false
      if (typeof room.onError === 'function') {
        this.unsubscribers.push(
          room.onError((roomErr: RoomError) => {
            if (this.closed) return
            if (
              roomErr.code === 'relay-failed'
              || roomErr.code === 'plugin-failed'
              || roomErr.code === 'identity-failed'
            ) {
              const detail = roomErr.message || roomErr.code
              if (!readySettled) earlyFatalError = detail
              this.room = this.room ?? room
              this.close()
              this.options.onError(detail)
              return
            }
            if (roomErr.code === 'peer-connect-failed') {
              this.options.onDiagnostic?.({
                code: 'peer_connect_failed',
                peerId: roomErr.peerId,
                turnConfigured: Boolean(roomErr.turnConfigured),
                message: roomErr.message || roomErr.code,
              })
            } else if (roomErr.code === 'handshake-failed') {
              this.options.onDiagnostic?.({
                code: 'handshake_failed',
                peerId: roomErr.peerId,
                message: roomErr.message || roomErr.code,
              })
            }
          }),
        )
      }
      if (room.ready) await room.ready
      readySettled = true
      if (earlyFatalError) throw new Error(earlyFatalError)
      if (this.closed) {
        await room.leave()
        return
      }
      this.room = room
      const authAction = room.makeAction<AuthPacket>('df-auth')
      const frameAction = room.makeAction<string>('df-frame')
      this.authAction = authAction
      this.frameAction = frameAction

      this.unsubscribers.push(
        authAction.onMessage((packet: AuthPacket, context: MessageContext) => {
          if (this.closed || !packet) return
          this.handleAuth(context.peerId, packet)
        }),
        frameAction.onMessage((rawFrame: string, context: MessageContext) => {
          if (this.closed || typeof rawFrame !== 'string') return
          const logicalId = this.logicalByTransport.get(context.peerId)
          if (!logicalId || this.revokedPeers.has(logicalId)) return
          this.options.onFrame(logicalId, rawFrame)
        }),
        room.onPeerJoin(
          (context: PeerJoinContext) => {
            if (this.closed) return
            this.initiateAuth(context.peerId)
          },
          { replay: true },
        ),
        room.onPeerLeave((context: PeerLeaveContext) => {
          const transportPeerId = context.peerId
          const logicalId = this.logicalByTransport.get(transportPeerId)
          if (!logicalId) return
          this.logicalByTransport.delete(transportPeerId)
          if (this.transportByLogical.get(logicalId) === transportPeerId) {
            this.transportByLogical.delete(logicalId)
          }
          this.options.onPeerClose(logicalId, 'peer_left')
        }),
      )
    } catch (err) {
      const detail = err instanceof Error ? err.message : 'hubless_discovery_failed'
      const alreadyClosed = this.closed
      if (createdRoom && this.room !== createdRoom) {
        try {
          await createdRoom.leave()
        } catch {
          // ignore secondary cleanup errors
        }
      }
      this.close()
      if (!alreadyClosed) this.options.onError(detail)
      throw err instanceof Error ? err : new Error(detail)
    }
  }

  getRelayStatuses(): RelaySocketStatus[] {
    if (this.closed || !this.room) return []
    const provider = this.options.relaySocketsProvider
      ?? (this.options.roomFactory ? null : readLoadedTrysteroRelaySockets)
    if (!provider) return []
    let rawSockets: Record<string, Pick<WebSocket, 'readyState'>>
    try {
      rawSockets = provider() || {}
    } catch {
      return []
    }
    const byNormalized = new Map<string, number>()
    for (const [url, sock] of Object.entries(rawSockets)) {
      if (sock && typeof sock.readyState === 'number') {
        byNormalized.set(normalizeRelayUrlKey(url), sock.readyState)
        if (!this.options.relayUrls?.length) this.observedRelayUrls.add(url)
      }
    }
    const urls = this.options.relayUrls?.length ? [...this.options.relayUrls] : [...this.observedRelayUrls]
    return urls.map((url): RelaySocketStatus => {
      const readyState = byNormalized.get(normalizeRelayUrlKey(url))
      if (readyState === 1) return { url, state: 'open' }
      if (readyState === 0) return { url, state: 'connecting' }
      return { url, state: 'closed' }
    })
  }

  sendFrames(logicalPeerId: string, frames: readonly string[]): void {
    const transportId = this.transportByLogical.get(logicalPeerId)
    if (!transportId || !this.frameAction || this.revokedPeers.has(logicalPeerId)) {
      throw new Error('data_channel_not_ready')
    }
    for (const frame of frames) {
      void this.frameAction.send(frame, { target: transportId }).catch(() => {
        this.options.onPeerClose(logicalPeerId, 'data_channel_failed')
      })
    }
  }

  revokePeer(logicalPeerId: string): void {
    this.revokedPeers.add(logicalPeerId)
    this.seatProofs.delete(logicalPeerId)
    const transportId = this.transportByLogical.get(logicalPeerId)
    if (transportId) {
      this.logicalByTransport.delete(transportId)
      this.transportByLogical.delete(logicalPeerId)
      void this.authAction?.send(
        { kind: 'auth_rejected', reason: 'seat_revoked' },
        { target: transportId },
      ).catch(() => undefined)
    }
  }

  close(): void {
    if (this.closed) return
    this.closed = true
    for (const unsub of this.unsubscribers.splice(0)) {
      try {
        unsub()
      } catch {
        // ignore unsubscribe cleanup failures
      }
    }
    const current = this.room
    this.room = null
    this.authAction = null
    this.frameAction = null
    this.logicalByTransport.clear()
    this.transportByLogical.clear()
    if (current) void Promise.resolve(current.leave()).catch(() => undefined)
  }

  private initiateAuth(transportPeerId: string): void {
    if (this.options.isHost) {
      void this.authAction?.send({ kind: 'auth_challenge' }, { target: transportPeerId }).catch(() => undefined)
      return
    }
    this.sendGuestAuth(transportPeerId)
  }

  private sendGuestAuth(transportPeerId: string): void {
    const myProof = this.seatProofs.get(this.options.localPeerId) || ''
    void this.authAction?.send(
      {
        kind: 'auth',
        peerId: this.options.localPeerId,
        seatProof: myProof,
        isHost: false,
      },
      { target: transportPeerId },
    ).catch(() => undefined)
  }

  private handleAuth(transportPeerId: string, packet: AuthPacket): void {
    if (packet.kind === 'auth_challenge') {
      if (!this.options.isHost && !this.logicalByTransport.has(transportPeerId)) {
        this.sendGuestAuth(transportPeerId)
      }
      return
    }
    if (packet.kind === 'auth_rejected') {
      if (!this.options.isHost) {
        const reason = packet.reason || 'seat_revoked'
        this.close()
        this.options.onError(reason)
      }
      return
    }
    if (packet.kind !== 'auth') return

    if (this.options.isHost) {
      if (packet.isHost) return
      if (this.revokedPeers.has(packet.peerId)) {
        void this.authAction?.send(
          { kind: 'auth_rejected', reason: 'seat_revoked' },
          { target: transportPeerId },
        ).catch(() => undefined)
        return
      }
      const expectedProof = this.seatProofs.get(packet.peerId)
      if (!expectedProof || packet.seatProof !== expectedProof) {
        void this.authAction?.send(
          { kind: 'auth_rejected', reason: 'invalid_seat_proof' },
          { target: transportPeerId },
        ).catch(() => undefined)
        return
      }
      const alreadyMapped = this.logicalByTransport.get(transportPeerId) === packet.peerId
      // Replace stale transport for the same logical seat (reconnect after refresh).
      const prevTransport = this.transportByLogical.get(packet.peerId)
      if (prevTransport && prevTransport !== transportPeerId) {
        this.logicalByTransport.delete(prevTransport)
      }
      this.logicalByTransport.set(transportPeerId, packet.peerId)
      this.transportByLogical.set(packet.peerId, transportPeerId)
      if (!alreadyMapped) this.options.onPeerOpen(packet.peerId)
      // Acknowledge AFTER host registers the mapping so guest frames never race host auth.
      void this.authAction?.send(
        {
          kind: 'auth',
          peerId: this.options.hostPeerId,
          seatProof: this.options.roomSecret,
          isHost: true,
        },
        { target: transportPeerId },
      ).catch(() => undefined)
    } else {
      if (!packet.isHost || packet.peerId !== this.options.hostPeerId) return
      if (packet.seatProof !== this.options.roomSecret) return
      const alreadyMapped = this.logicalByTransport.get(transportPeerId) === this.options.hostPeerId
      this.logicalByTransport.set(transportPeerId, this.options.hostPeerId)
      this.transportByLogical.set(this.options.hostPeerId, transportPeerId)
      if (!alreadyMapped) this.options.onPeerOpen(this.options.hostPeerId)
    }
  }
}
