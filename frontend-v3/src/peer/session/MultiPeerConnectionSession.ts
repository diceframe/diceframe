import { ALL_PEER_CAPABILITIES, type PeerCapabilityGroup, type PeerGameOperation } from '@/peer/game/operationRegistry'
import {
  CURRENT_PROTOCOL_VERSION, createGameChangedEvent, createGameRequest, createGameResponse,
  createHeartbeat, createSessionHello, createSessionWelcome, intersectCapabilities,
  type PeerApplicationMessage, type PeerGameEventPayload,
} from '@/peer/game/protocol'
import { ApplicationFrameDecoder, encodeApplicationFrames } from '@/peer/game/framing'
import {
  HublessDiscoveryAdapter,
  type HublessDiagnosticEvent,
  type HublessRoomFactory,
  type RelaySocketsProvider,
  type RelaySocketStatus,
} from '@/peer/hubless/trysteroAdapter'
import type { ManualAnswerBundle, ManualOfferBundle } from '@/peer/hubless/inviteFormats'
import type { PeerConnectionState } from '@/peer/protocol/signaling'
import { PeerHeartbeat } from '@/peer/session/heartbeat'
import { HubSignalingChannel } from '@/peer/session/hubSignaling'
import {
  acceptManualOfferCode, applyManualAnswerToTransport, createManualOfferCode, type ManualTransportContext,
} from '@/peer/session/manualPairing'
import { PendingIceQueue, PendingRequestMap } from '@/peer/session/sessionHelpers'
import { WebRtcTransport, type TransportPriority } from '@/peer/transport/WebRtcTransport'

export type PeerSignalingMode = 'hub' | 'hubless' | 'manual'

export interface MultiPeerConnectionOptions {
  mode?: PeerSignalingMode
  isHost: boolean
  localPeerId: string
  token: string
  hostPeerId: string
  guestPeerIds: readonly string[]
  roomCode: string
  gameKey?: string
  websocketUrl: string
  stunUrls: readonly string[]
  iceServers?: readonly RTCIceServer[]
  seatProofs?: Readonly<Record<string, string>>
  roomSecret?: string
  relayUrls?: readonly string[]
  experimentalScale?: boolean
  hublessRoomFactory?: HublessRoomFactory
  relaySocketsProvider?: RelaySocketsProvider
  onState: (state: PeerConnectionState, detail?: string) => void
  onPeerState: (peerId: string, state: PeerConnectionState, detail?: string) => void
  onDiagnostic?: (event: HublessDiagnosticEvent) => void
  onPeerCapabilities?: (peerId: string, capabilities: readonly PeerCapabilityGroup[], protocolVersion: number) => void
  onGameRequest?: (peerId: string, operation: PeerGameOperation, payload: Record<string, unknown>) => Promise<Record<string, unknown>>
  onGameEvent?: (event: PeerGameEventPayload) => void
}

const MAX_PENDING_GAME_REQUESTS = 32
const GAME_REQUEST_TIMEOUT_MS = 2 * 60 * 1000

export class MultiPeerConnectionSession {
  private readonly mode: PeerSignalingMode
  private hubChannel: HubSignalingChannel | null = null
  private hubless: HublessDiscoveryAdapter | null = null
  private readonly transports = new Map<string, WebRtcTransport>()
  private readonly heartbeats = new Map<string, PeerHeartbeat>()
  private readonly frameDecoders = new Map<string, ApplicationFrameDecoder>()
  private readonly openPeers = new Set<string>()
  private readonly pendingGameRequests = new PendingRequestMap()
  private readonly pendingIce = new PendingIceQueue()
  private readonly activeGuestPeerIds: Set<string>
  private readonly activeSeatProofs: Map<string, string>
  private readonly revokedPeers = new Set<string>()
  private connectPromise: Promise<void> = Promise.resolve()
  private closed = false

  constructor(private readonly options: MultiPeerConnectionOptions) {
    this.mode = options.mode ?? 'hub'
    if (!options.localPeerId || !options.hostPeerId) throw new Error('invalid_peer_identity')
    if (options.isHost && options.localPeerId !== options.hostPeerId) throw new Error('invalid_host_identity')
    if (!options.isHost && !options.guestPeerIds.includes(options.localPeerId)) throw new Error('invalid_guest_identity')
    this.activeGuestPeerIds = new Set(options.guestPeerIds)
    this.activeSeatProofs = new Map(Object.entries(options.seatProofs || {}))
  }

  get connectedPeerIds(): readonly string[] { return [...this.openPeers] }
  get signalingMode(): PeerSignalingMode { return this.mode }
  getRelayStatuses(): RelaySocketStatus[] { return this.hubless ? this.hubless.getRelayStatuses() : [] }
  whenReady(): Promise<void> { return this.connectPromise }
  hasActiveGuest(peerId: string): boolean { return !this.closed && this.options.isHost && this.activeGuestPeerIds.has(peerId) }

  connect(): Promise<void> {
    this.closed = false
    if (this.mode === 'manual') {
      this.options.onState('waiting', this.progressDetail())
      return (this.connectPromise = Promise.resolve())
    }
    if (this.mode === 'hubless') return (this.connectPromise = this.connectHubless())
    this.connectHub()
    return (this.connectPromise = Promise.resolve())
  }

  addGuestPeer(guestPeerId: string, seatProof: string): void {
    if (!this.options.isHost) throw new Error('host_only_operation')
    if (!guestPeerId || !seatProof) throw new Error('invalid_peer_identity')
    this.revokedPeers.delete(guestPeerId)
    this.activeGuestPeerIds.add(guestPeerId)
    this.activeSeatProofs.set(guestPeerId, seatProof)
    this.options.onPeerState(guestPeerId, 'waiting')
    this.updateAggregateState()
  }

  async createManualOfferForPeer(
    guestPeerId: string,
    meta: { roomId: string; seatProof: string; gameKey: string; gameTitle?: string; actorId?: string; actorName?: string; expiresAt: string },
    iceOverride?: { stunUrls: readonly string[]; iceServers?: readonly RTCIceServer[] },
  ): Promise<string> {
    if (!this.options.isHost || this.mode !== 'manual') throw new Error('manual_mode_required')
    const code = await createManualOfferCode(this.options.hostPeerId, guestPeerId, meta, this.manualContext(iceOverride))
    this.options.onPeerState(guestPeerId, 'waiting')
    return code
  }

  async acceptManualOffer(offer: ManualOfferBundle): Promise<string> {
    if (this.options.isHost || this.mode !== 'manual') throw new Error('manual_mode_required')
    this.options.onPeerState(offer.hostPeerId, 'connecting')
    this.options.onState('connecting', this.progressDetail())
    return acceptManualOfferCode(offer, this.manualContext())
  }

  async acceptManualAnswer(answer: ManualAnswerBundle): Promise<void> {
    if (!this.options.isHost || this.mode !== 'manual') throw new Error('manual_mode_required')
    if (this.revokedPeers.has(answer.peerId)) throw new Error('seat_revoked')
    const expectedProof = this.activeSeatProofs.get(answer.peerId)
    if (!expectedProof || answer.seatProof !== expectedProof) throw new Error('invalid_seat_proof')
    this.options.onPeerState(answer.peerId, 'connecting')
    if (this.openPeers.size === 0) {
      this.options.onState('connecting', this.progressDetail())
    }
    await applyManualAnswerToTransport(this.requiredTransport(answer.peerId), answer)
  }

  requestGame(
    peerId: string,
    operation: PeerGameOperation,
    payload: Record<string, unknown> = {},
    priority: TransportPriority = 'high',
  ): Promise<Record<string, unknown>> {
    if (this.pendingGameRequests.size >= MAX_PENDING_GAME_REQUESTS) {
      return Promise.reject(new Error('too_many_pending_game_requests'))
    }
    const request = createGameRequest(operation, payload)
    return new Promise((resolve, reject) => {
      const timer = window.setTimeout(() => {
        this.pendingGameRequests.delete(request.id)
        reject(new Error('game_request_timeout'))
      }, GAME_REQUEST_TIMEOUT_MS)
      this.pendingGameRequests.set(request.id, { peerId, resolve, reject, timer })
      try {
        this.sendApplication(peerId, request, priority)
      } catch (error) {
        window.clearTimeout(timer)
        this.pendingGameRequests.delete(request.id)
        reject(error instanceof Error ? error : new Error('game_request_failed'))
      }
    })
  }

  sendGameEvent(peerId: string, detail: PeerGameEventPayload): boolean {
    if (!this.options.isHost) throw new Error('host_only_operation')
    if (!this.openPeers.has(peerId)) return false
    return this.trySendApplication(peerId, createGameChangedEvent(detail))
  }

  notifyGameChanged(detail?: PeerGameEventPayload): void {
    if (!this.options.isHost) throw new Error('host_only_operation')
    const event = createGameChangedEvent(detail)
    for (const peerId of this.openPeers) this.trySendApplication(peerId, event)
  }

  disconnectPeer(peerId: string, reason = 'seat_revoked'): void {
    this.revokedPeers.add(peerId)
    this.activeGuestPeerIds.delete(peerId)
    this.activeSeatProofs.delete(peerId)
    if (this.openPeers.has(peerId) && this.options.isHost) {
      this.trySendApplication(peerId, createGameChangedEvent({ event: 'sse.revoked', error_code: 'SEAT_TOKEN_INVALID' }))
    }
    this.hubless?.revokePeer(peerId)
    this.closePeer(peerId, reason)
  }

  close(): void {
    if (this.closed) return
    this.closed = true
    this.cleanupResources('session_closed')
    this.options.onState('closed')
  }

  private manualContext(
    iceOverride?: { stunUrls: readonly string[]; iceServers?: readonly RTCIceServer[] },
  ): ManualTransportContext {
    return {
      stunUrls: iceOverride ? iceOverride.stunUrls : this.options.stunUrls,
      iceServers: iceOverride ? iceOverride.iceServers : this.options.iceServers,
      onOpen: peerId => this.peerOpened(peerId),
      onMessage: (peerId, raw) => this.handleApplicationMessage(peerId, raw),
      onClose: (peerId, detail) => this.closePeer(peerId, detail),
      onDisconnected: peerId => {
        if (!this.closed) this.options.onPeerState(peerId, 'connecting', 'peer_disconnected')
      },
      registerTransport: (peerId, transport) => {
        this.transports.get(peerId)?.close()
        this.transports.set(peerId, transport)
        this.frameDecoders.set(peerId, new ApplicationFrameDecoder())
      },
    }
  }

  private connectHubless(): Promise<void> {
    if (this.hubless) throw new Error('session_already_started')
    this.options.onState('waiting', this.progressDetail())
    this.hubless = new HublessDiscoveryAdapter({
      isHost: this.options.isHost,
      roomId: this.options.roomCode,
      roomSecret: this.options.roomSecret || this.options.token,
      localPeerId: this.options.localPeerId,
      hostPeerId: this.options.hostPeerId,
      seatProofs: Object.fromEntries(this.activeSeatProofs),
      stunUrls: this.options.stunUrls,
      iceServers: this.options.iceServers,
      relayUrls: this.options.relayUrls,
      experimentalScale: this.options.experimentalScale,
      roomFactory: this.options.hublessRoomFactory,
      relaySocketsProvider: this.options.relaySocketsProvider,
      onPeerOpen: peerId => {
        if (this.revokedPeers.has(peerId)) return
        if (!this.frameDecoders.has(peerId)) this.frameDecoders.set(peerId, new ApplicationFrameDecoder())
        this.peerOpened(peerId)
      },
      onPeerClose: (peerId, reason) => this.closePeer(peerId, reason),
      onFrame: (peerId, raw) => {
        if (!this.revokedPeers.has(peerId)) this.handleApplicationMessage(peerId, raw)
      },
      onError: detail => this.fail(detail),
      onDiagnostic: event => this.options.onDiagnostic?.(event),
    })
    return this.hubless.connect()
  }

  private connectHub(): void {
    if (this.hubChannel) throw new Error('session_already_started')
    this.hubChannel = new HubSignalingChannel({
      isHost: this.options.isHost,
      localPeerId: this.options.localPeerId,
      token: this.options.token,
      websocketUrl: this.options.websocketUrl,
      hasOpenPeers: () => this.openPeers.size > 0,
      progressDetail: () => this.progressDetail(),
      onState: (state, detail) => this.options.onState(state, detail),
      onPeerReady: async rawPeerId => {
        const remotePeerId = this.requiredRemotePeerId(rawPeerId)
        this.options.onPeerState(remotePeerId, 'connecting')
        this.options.onState('connecting', this.progressDetail())
        const transport = this.ensureTransport(remotePeerId, this.options.isHost)
        if (this.options.isHost) {
          this.hubChannel?.sendDirected(remotePeerId, { type: 'offer', description: await transport.createOffer() })
        }
      },
      onOffer: async (fromId, description) => {
        const remotePeerId = this.requiredRemotePeerId(fromId)
        const answer = await this.ensureTransport(remotePeerId, false).acceptOffer(description)
        this.hubChannel?.sendDirected(remotePeerId, { type: 'answer', description: answer })
      },
      onAnswer: async (fromId, description) => {
        await this.requiredTransport(this.requiredRemotePeerId(fromId)).acceptAnswer(description)
      },
      onIce: async (fromId, candidate) => {
        const remotePeerId = this.requiredRemotePeerId(fromId)
        const transport = this.transports.get(remotePeerId)
        if (!transport) this.pendingIce.push(remotePeerId, { candidate, complete: false })
        else await transport.addRemoteCandidate(candidate)
      },
      onIceComplete: async fromId => {
        const remotePeerId = this.requiredRemotePeerId(fromId)
        const transport = this.transports.get(remotePeerId)
        if (!transport) this.pendingIce.push(remotePeerId, { complete: true })
        else await transport.completeRemoteIce()
      },
      onPeerLeft: rawPeerId => this.closePeer(this.requiredRemotePeerId(rawPeerId), 'peer_left'),
      onSignalingLost: () => this.options.onState('connected', `signaling_lost:${this.progressDetail()}`),
      onFail: detail => this.fail(detail),
    })
    this.hubChannel.connect()
  }

  private ensureTransport(remotePeerId: string, initiator: boolean): WebRtcTransport {
    const existing = this.transports.get(remotePeerId)
    if (existing) return existing
    const transport = new WebRtcTransport({
      initiator,
      stunUrls: this.options.stunUrls,
      iceServers: this.options.iceServers,
      onIceCandidate: candidate => this.hubChannel?.sendDirected(remotePeerId, { type: 'ice', candidate }),
      onIceComplete: () => this.hubChannel?.sendDirected(remotePeerId, { type: 'ice-complete' }),
      onState: state => {
        if (state === 'failed') this.closePeer(remotePeerId, 'peer_connection_failed')
        if (state === 'disconnected' && !this.closed) this.options.onPeerState(remotePeerId, 'connecting', 'peer_disconnected')
      },
      onOpen: () => this.peerOpened(remotePeerId),
      onMessage: raw => this.handleApplicationMessage(remotePeerId, raw),
      onError: detail => this.closePeer(remotePeerId, detail),
      onClose: () => this.closePeer(remotePeerId, 'peer_closed'),
    })
    this.transports.set(remotePeerId, transport)
    this.frameDecoders.set(remotePeerId, new ApplicationFrameDecoder())
    void this.pendingIce.flush(remotePeerId, transport).catch(() => this.closePeer(remotePeerId, 'peer_ice_failed'))
    return transport
  }

  private peerOpened(remotePeerId: string): void {
    this.openPeers.add(remotePeerId)
    this.options.onPeerState(remotePeerId, 'connected')
    this.updateAggregateState()
    if (this.mode === 'hub') this.hubChannel?.sendDirected(remotePeerId, { type: 'complete' })
    if (!this.options.isHost) this.trySendApplication(remotePeerId, createSessionHello(ALL_PEER_CAPABILITIES))
    this.heartbeats.get(remotePeerId)?.stop()
    const heartbeat = new PeerHeartbeat({
      sendPing: sentAt => {
        if (!this.trySendApplication(remotePeerId, createHeartbeat('session.ping', sentAt))) {
          this.closePeer(remotePeerId, 'peer_heartbeat_failed')
        }
      },
      onTimeout: () => this.closePeer(remotePeerId, 'peer_heartbeat_timeout'),
    })
    this.heartbeats.set(remotePeerId, heartbeat)
    heartbeat.start()
  }

  private handleApplicationMessage(remotePeerId: string, raw: string): void {
    try {
      const message = this.frameDecoders.get(remotePeerId)?.accept(raw)
      if (!message) return
      this.heartbeats.get(remotePeerId)?.noteActivity()
      if (message.type === 'session.ping') {
        this.sendApplication(remotePeerId, createHeartbeat('session.pong', message.sent_at))
      } else if (message.type === 'session.hello' && this.options.isHost) {
        const shared = intersectCapabilities(ALL_PEER_CAPABILITIES, message.capabilities)
        this.options.onPeerCapabilities?.(remotePeerId, shared, Math.min(CURRENT_PROTOCOL_VERSION, message.protocol_version))
        this.trySendApplication(remotePeerId, createSessionWelcome(this.options.gameKey || this.options.roomCode, shared))
      } else if (message.type === 'session.welcome' && !this.options.isHost) {
        const shared = intersectCapabilities(ALL_PEER_CAPABILITIES, message.capabilities)
        this.options.onPeerCapabilities?.(remotePeerId, shared, Math.min(CURRENT_PROTOCOL_VERSION, message.protocol_version))
      } else if (message.type === 'game.request') {
        void this.handleGameRequest(remotePeerId, message.id, message.operation, message.payload)
      } else if (message.type === 'game.response') {
        this.handleGameResponse(remotePeerId, message.request_id, message)
      } else if (message.type === 'game.event') {
        this.options.onGameEvent?.({
          event: message.event, event_type: message.event_type, cursor: message.cursor,
          payload: message.payload, error_code: message.error_code, needs_room_password: message.needs_room_password,
        })
      }
    } catch (error) {
      this.closePeer(remotePeerId, error instanceof Error ? error.message : 'invalid_application_message')
    }
  }

  private closePeer(remotePeerId: string, detail: string): void {
    const transport = this.transports.get(remotePeerId)
    this.transports.delete(remotePeerId)
    this.openPeers.delete(remotePeerId)
    this.heartbeats.get(remotePeerId)?.stop()
    this.heartbeats.delete(remotePeerId)
    this.frameDecoders.get(remotePeerId)?.clear()
    this.frameDecoders.delete(remotePeerId)
    this.pendingIce.delete(remotePeerId)
    transport?.close()
    this.pendingGameRequests.rejectAll('peer_closed', remotePeerId)
    this.options.onPeerState(remotePeerId, 'closed', detail)
    if (!this.closed) this.updateAggregateState()
  }

  private updateAggregateState(): void {
    const signalingLost = Boolean(this.hubChannel?.isSignalingLost)
    if (this.openPeers.size > 0) {
      this.options.onState('connected', signalingLost ? `signaling_lost:${this.progressDetail()}` : this.progressDetail())
    } else if (signalingLost) this.fail('signaling_lost')
    else this.options.onState('waiting', this.progressDetail())
  }

  private progressDetail(): string {
    return `${this.openPeers.size}/${this.options.isHost ? Math.max(1, this.activeGuestPeerIds.size) : 1}`
  }

  private requiredRemotePeerId(value: string | undefined): string {
    const valid = value
      && !this.revokedPeers.has(value)
      && (this.options.isHost ? this.activeGuestPeerIds.has(value) : value === this.options.hostPeerId)
    if (!valid) throw new Error('unexpected_peer_id')
    return value
  }

  private requiredTransport(remotePeerId: string): WebRtcTransport {
    const transport = this.transports.get(remotePeerId)
    if (!transport) throw new Error('peer_connection_missing')
    return transport
  }

  private async handleGameRequest(
    peerId: string,
    requestId: string,
    operation: PeerGameOperation,
    payload: Record<string, unknown>,
  ): Promise<void> {
    const handler = this.options.onGameRequest
    if (!this.options.isHost || !handler) {
      this.trySendApplication(peerId, createGameResponse(requestId, false, undefined, 'game_request_not_allowed'))
      return
    }
    const priority: TransportPriority = operation === 'asset.read' ? 'low' : 'high'
    try {
      const response = await handler(peerId, operation, payload)
      if (!this.trySendApplication(peerId, createGameResponse(requestId, true, response), priority)) {
        this.trySendApplication(peerId, createGameResponse(requestId, false, undefined, 'game_response_delivery_failed'))
      }
    } catch (error) {
      this.trySendApplication(peerId, createGameResponse(requestId, false, undefined, error instanceof Error ? error.message : 'game_request_failed'))
    }
  }

  private handleGameResponse(
    peerId: string,
    requestId: string,
    message: Extract<PeerApplicationMessage, { type: 'game.response' }>,
  ): void {
    const pending = this.pendingGameRequests.take(requestId, peerId)
    if (!pending) return
    if (message.ok) pending.resolve(message.payload ?? {})
    else pending.reject(new Error(message.error || 'game_request_failed'))
  }

  private sendApplication(peerId: string, message: PeerApplicationMessage, priority: TransportPriority = 'high'): void {
    const frames = encodeApplicationFrames(message)
    if (this.mode === 'hubless') {
      if (!this.hubless) throw new Error('data_channel_not_ready')
      this.hubless.sendFrames(peerId, frames)
      return
    }
    this.requiredTransport(peerId).sendMany(frames, priority)
  }

  private trySendApplication(peerId: string, message: PeerApplicationMessage, priority: TransportPriority = 'high'): boolean {
    try {
      this.sendApplication(peerId, message, priority)
      return true
    } catch {
      return false
    }
  }

  private cleanupResources(reason: string): void {
    for (const heartbeat of this.heartbeats.values()) heartbeat.stop()
    for (const transport of this.transports.values()) transport.close()
    this.hubless?.close()
    this.hubless = null
    this.hubChannel?.close(reason === 'session_closed' ? 1000 : undefined)
    this.hubChannel = null
    this.heartbeats.clear()
    for (const decoder of this.frameDecoders.values()) decoder.clear()
    this.frameDecoders.clear()
    this.transports.clear()
    this.openPeers.clear()
    this.pendingIce.clear()
    this.pendingGameRequests.rejectAll(reason)
  }

  private fail(detail: string): void {
    if (this.closed) return
    this.closed = true
    this.cleanupResources(detail)
    this.options.onState('error', detail)
  }
}
