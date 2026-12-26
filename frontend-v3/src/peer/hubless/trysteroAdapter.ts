/**
 * Isolated Hubless WebRTC Discovery Adapter backed by Trystero (Nostr strategy).
 *
 * Design boundaries (HANDOFF §4.1, §5):
 * - Lazily imports `trystero/nostr` ONLY when a user explicitly starts/joins a
 *   Hubless room. Zero third-party connections at startup or during solo play.
 * - Accepts an injectable `roomFactory` for deterministic offline unit/integration
 *   testing without touching public Nostr relays in CI.
 * - Enforces authenticated host-star binding via per-seat `seatProof` before any
 *   application frame is delivered to the host game bridge.
 */

export interface HublessRoomLike {
  makeAction<T>(namespace: string): [
    send: (data: T, targetPeers?: string | string[] | null) => Promise<void[]>,
    onReceive: (cb: (data: T, peerId: string) => void) => void,
  ]
  onPeerJoin(cb: (peerId: string) => void): void
  onPeerLeave(cb: (peerId: string) => void): void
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
  onPeerOpen: (logicalPeerId: string) => void
  onPeerClose: (logicalPeerId: string, reason: string) => void
  onFrame: (logicalPeerId: string, rawFrame: string) => void
  onError: (detail: string) => void
}

interface AuthPacket {
  kind: 'auth'
  peerId: string
  seatProof: string
  isHost: boolean
}

const APP_ID = 'diceframe-v3-p2p'

async function defaultTrysteroRoomFactory(
  config: HublessJoinConfig,
  roomId: string,
): Promise<HublessRoomLike> {
  // trystero@0.27.0 default export uses Nostr strategy directly (HANDOFF §5).
  const mod = await import('trystero')
  const joinConfig: Record<string, unknown> = {
    appId: config.appId,
    password: config.password,
  }
  if (config.relayUrls?.length) joinConfig.relayUrls = config.relayUrls
  if (config.rtcConfig) joinConfig.rtcConfig = config.rtcConfig
  const room = mod.joinRoom(joinConfig as unknown as Parameters<typeof mod.joinRoom>[0], roomId)
  if (config.experimentalScale && typeof (room as unknown as { scale?: () => void }).scale === 'function') {
    ;(room as unknown as { scale: () => void }).scale()
  }
  return room as unknown as HublessRoomLike
}

export class HublessDiscoveryAdapter {
  private room: HublessRoomLike | null = null
  private sendAuth: ((data: AuthPacket, target?: string | string[] | null) => Promise<void[]>) | null = null
  private sendFrame: ((data: string, target?: string | string[] | null) => Promise<void[]>) | null = null
  private readonly logicalByTransport = new Map<string, string>()
  private readonly transportByLogical = new Map<string, string>()
  private closed = false

  constructor(private readonly options: HublessAdapterOptions) {}

  async connect(): Promise<void> {
    if (this.closed) return
    const iceServers: RTCIceServer[] = []
    if (this.options.stunUrls.length) iceServers.push({ urls: [...this.options.stunUrls] })
    if (this.options.iceServers?.length) iceServers.push(...this.options.iceServers)
    const factory = this.options.roomFactory ?? defaultTrysteroRoomFactory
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
      if (this.closed) {
        await room.leave()
        return
      }
      this.room = room
      const [sendAuth, onAuth] = room.makeAction<AuthPacket>('df-auth')
      const [sendFrame, onFrame] = room.makeAction<string>('df-frame')
      this.sendAuth = sendAuth
      this.sendFrame = sendFrame

      onAuth((packet, transportPeerId) => {
        if (this.closed || !packet || packet.kind !== 'auth') return
        this.handleAuth(transportPeerId, packet)
      })
      onFrame((rawFrame, transportPeerId) => {
        if (this.closed || typeof rawFrame !== 'string') return
        const logicalId = this.logicalByTransport.get(transportPeerId)
        if (!logicalId) return
        this.options.onFrame(logicalId, rawFrame)
      })
      room.onPeerJoin((transportPeerId) => {
        if (this.closed) return
        const myProof = this.options.isHost
          ? this.options.roomSecret
          : (this.options.seatProofs[this.options.localPeerId] || '')
        void this.sendAuth?.(
          {
            kind: 'auth',
            peerId: this.options.localPeerId,
            seatProof: myProof,
            isHost: this.options.isHost,
          },
          transportPeerId,
        )
      })
      room.onPeerLeave((transportPeerId) => {
        const logicalId = this.logicalByTransport.get(transportPeerId)
        if (!logicalId) return
        this.logicalByTransport.delete(transportPeerId)
        if (this.transportByLogical.get(logicalId) === transportPeerId) {
          this.transportByLogical.delete(logicalId)
        }
        this.options.onPeerClose(logicalId, 'peer_left')
      })
    } catch (err) {
      this.options.onError(err instanceof Error ? err.message : 'hubless_discovery_failed')
    }
  }

  sendFrames(logicalPeerId: string, frames: readonly string[]): void {
    const transportId = this.transportByLogical.get(logicalPeerId)
    if (!transportId || !this.sendFrame) throw new Error('data_channel_not_ready')
    for (const frame of frames) {
      void this.sendFrame(frame, transportId).catch(() => {
        this.options.onPeerClose(logicalPeerId, 'data_channel_failed')
      })
    }
  }

  revokePeer(logicalPeerId: string): void {
    const transportId = this.transportByLogical.get(logicalPeerId)
    if (transportId) {
      this.logicalByTransport.delete(transportId)
      this.transportByLogical.delete(logicalPeerId)
    }
  }

  close(): void {
    if (this.closed) return
    this.closed = true
    const current = this.room
    this.room = null
    this.sendAuth = null
    this.sendFrame = null
    this.logicalByTransport.clear()
    this.transportByLogical.clear()
    if (current) void current.leave()
  }

  private handleAuth(transportPeerId: string, packet: AuthPacket): void {
    if (this.options.isHost) {
      if (packet.isHost) return
      const expectedProof = this.options.seatProofs[packet.peerId]
      if (!expectedProof || packet.seatProof !== expectedProof) return
      // Replace stale transport for the same logical seat (reconnect after refresh).
      const prevTransport = this.transportByLogical.get(packet.peerId)
      if (prevTransport && prevTransport !== transportPeerId) {
        this.logicalByTransport.delete(prevTransport)
      }
      this.logicalByTransport.set(transportPeerId, packet.peerId)
      this.transportByLogical.set(packet.peerId, transportPeerId)
      this.options.onPeerOpen(packet.peerId)
    } else {
      if (!packet.isHost || packet.peerId !== this.options.hostPeerId) return
      if (packet.seatProof !== this.options.roomSecret) return
      this.logicalByTransport.set(transportPeerId, this.options.hostPeerId)
      this.transportByLogical.set(this.options.hostPeerId, transportPeerId)
      this.options.onPeerOpen(this.options.hostPeerId)
    }
  }
}
