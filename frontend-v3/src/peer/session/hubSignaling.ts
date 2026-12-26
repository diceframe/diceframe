import { parseSignalingMessage, signalingErrorDetail, type SignalingMessage } from '@/peer/protocol/signaling'

export interface HubSignalCallbacks {
  isHost: boolean
  localPeerId: string
  token: string
  websocketUrl: string
  hasOpenPeers: () => boolean
  progressDetail: () => string
  onState: (state: 'signaling' | 'waiting' | 'connecting' | 'connected', detail?: string) => void
  onPeerReady: (remotePeerId: string) => Promise<void>
  onOffer: (fromPeerId: string, description: RTCSessionDescriptionInit) => Promise<void>
  onAnswer: (fromPeerId: string, description: RTCSessionDescriptionInit) => Promise<void>
  onIce: (fromPeerId: string, candidate: RTCIceCandidateInit) => Promise<void>
  onIceComplete: (fromPeerId: string) => Promise<void>
  onPeerLeft: (remotePeerId: string) => void
  onSignalingLost: () => void
  onFail: (detail: string) => void
}

class SignalingFailure extends Error {}

export class HubSignalingChannel {
  private socket: WebSocket | null = null
  private signalQueue: Promise<void> = Promise.resolve()
  private closed = false
  private deliberatelyClosed = false
  private lost = false

  constructor(private readonly cb: HubSignalCallbacks) {}

  get isSignalingLost(): boolean {
    return this.lost && !this.deliberatelyClosed
  }

  connect(): void {
    if (this.socket) throw new Error('session_already_started')
    this.closed = false
    this.cb.onState('signaling')
    this.socket = new WebSocket(this.cb.websocketUrl)
    this.socket.onopen = () => this.send({
      type: 'authenticate',
      peer_id: this.cb.localPeerId,
      token: this.cb.token,
    })
    this.socket.onmessage = event => {
      if (typeof event.data !== 'string') return
      this.signalQueue = this.signalQueue
        .then(() => this.handle(event.data as string))
        .catch(error => { if (error instanceof SignalingFailure) this.cb.onFail(error.message) })
    }
    this.socket.onerror = () => undefined
    this.socket.onclose = event => {
      this.socket = null
      if (this.closed || this.deliberatelyClosed) return
      if (this.cb.hasOpenPeers()) {
        this.lost = true
        this.cb.onSignalingLost()
        return
      }
      const publicReason = event.reason.trim().slice(0, 300)
      this.cb.onFail(publicReason || (event.code === 1006 ? 'signaling_socket_failed' : 'signaling_socket_closed'))
    }
  }

  sendDirected(peerId: string, payload: Record<string, unknown>): void {
    this.send({ ...payload, target_peer_id: peerId })
  }

  close(code?: number): void {
    this.closed = true
    this.socket?.close(code)
    this.socket = null
  }

  private send(payload: Record<string, unknown>): void {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(payload))
  }

  private async handle(raw: string): Promise<void> {
    const message: SignalingMessage = parseSignalingMessage(raw)
    if (message.type === 'authenticated' || message.type === 'peer-waiting') {
      this.cb.onState('waiting', this.cb.progressDetail())
      return
    }
    if (message.type === 'peer-ready' && message.peer_id) {
      await this.cb.onPeerReady(message.peer_id)
      return
    }
    if (message.type === 'offer' && !this.cb.isHost && message.description && message.from_peer_id) {
      await this.cb.onOffer(message.from_peer_id, message.description)
      return
    }
    if (message.type === 'answer' && this.cb.isHost && message.description && message.from_peer_id) {
      await this.cb.onAnswer(message.from_peer_id, message.description)
      return
    }
    if (message.type === 'ice' && message.candidate && message.from_peer_id) {
      await this.cb.onIce(message.from_peer_id, message.candidate)
      return
    }
    if (message.type === 'ice-complete' && message.from_peer_id) {
      await this.cb.onIceComplete(message.from_peer_id)
      return
    }
    if (message.type === 'peer-left' && message.peer_id) {
      this.cb.onPeerLeft(message.peer_id)
      return
    }
    if (message.type === 'error') throw new SignalingFailure(signalingErrorDetail(message))
    if (message.type === 'room-complete') {
      this.deliberatelyClosed = true
      this.socket?.close(1000)
    }
  }
}
