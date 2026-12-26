interface WebRtcTransportOptions {
  initiator: boolean
  stunUrls: readonly string[]
  /** Optional custom RTCIceServer list (e.g. user-configured self-hosted TURN). */
  iceServers?: readonly RTCIceServer[]
  onIceCandidate: (candidate: RTCIceCandidateInit) => void
  onIceComplete: () => void
  onState: (state: RTCPeerConnectionState) => void
  onOpen: () => void
  onMessage: (message: string) => void
  onClose: () => void
  onError: (detail: string) => void
}

export type TransportPriority = 'high' | 'low'

const MAX_BUFFERED_BYTES = 256 * 1024
const BUFFERED_LOW_BYTES = 64 * 1024
const MAX_OUTBOUND_PENDING_BYTES = 3 * 1024 * 1024

function normalizeSdp(sdp?: string | null): string {
  return (sdp || '').replace(/\r\n/g, '\n').trim()
}

function toDomainError(error: unknown, fallback: string): Error {
  if (error instanceof Error && error.message.startsWith('webrtc_')) return error
  return new Error(fallback)
}

export class WebRtcTransport {
  private readonly peer: RTCPeerConnection
  private channel: RTCDataChannel | null = null
  private pendingCandidates: RTCIceCandidateInit[] = []
  private pendingIceComplete = false
  private highQueue: Array<{ message: string; bytes: number }> = []
  private lowQueue: Array<{ message: string; bytes: number }> = []
  private queuedBytes = 0
  private closed = false

  constructor(private readonly options: WebRtcTransportOptions) {
    const iceServers: RTCIceServer[] = []
    if (options.stunUrls.length) iceServers.push({ urls: [...options.stunUrls] })
    if (options.iceServers?.length) iceServers.push(...options.iceServers)
    this.peer = new RTCPeerConnection({ iceServers })
    this.peer.onicecandidate = event => {
      if (event.candidate) options.onIceCandidate(event.candidate.toJSON())
      else options.onIceComplete()
    }
    this.peer.onconnectionstatechange = () => options.onState(this.peer.connectionState)
    if (options.initiator) {
      this.bindChannel(this.peer.createDataChannel('diceframe-control', { ordered: true }))
    } else {
      this.peer.ondatachannel = event => this.bindChannel(event.channel)
    }
  }

  get isOpen(): boolean {
    return this.channel?.readyState === 'open'
  }

  get localDescription(): RTCSessionDescriptionInit | null {
    return this.peer.localDescription ? this.peer.localDescription.toJSON() : null
  }

  get iceGatheringState(): RTCIceGatheringState {
    return this.peer.iceGatheringState
  }

  async createOffer(): Promise<RTCSessionDescriptionInit> {
    if (this.closed) throw new Error('webrtc_transport_closed')
    try {
      const offer = await this.peer.createOffer()
      await this.peer.setLocalDescription(offer)
      if (!this.peer.localDescription) throw new Error('webrtc_offer_failed')
      return this.peer.localDescription.toJSON()
    } catch (error) {
      throw toDomainError(error, 'webrtc_offer_failed')
    }
  }

  async acceptOffer(description: RTCSessionDescriptionInit): Promise<RTCSessionDescriptionInit> {
    if (this.closed) throw new Error('webrtc_transport_closed')
    const state = this.peer.signalingState
    const incomingSdp = normalizeSdp(description.sdp)
    const currentRemoteSdp = normalizeSdp(this.peer.remoteDescription?.sdp)
    // Duplicate offer (e.g. signaling resend or retried join): reuse the existing answer
    // instead of renegotiating and tripping the browser's signaling state machine.
    if (currentRemoteSdp && incomingSdp && currentRemoteSdp === incomingSdp) {
      const existingAnswer = this.localDescription
      if (existingAnswer) return existingAnswer
    }
    if (state !== 'stable') throw new Error('webrtc_offer_stale')
    try {
      await this.peer.setRemoteDescription(description)
      await this.flushCandidates()
      const answer = await this.peer.createAnswer()
      await this.peer.setLocalDescription(answer)
      if (!this.peer.localDescription) throw new Error('webrtc_offer_failed')
      return this.peer.localDescription.toJSON()
    } catch (error) {
      throw toDomainError(error, 'webrtc_offer_invalid')
    }
  }

  async acceptAnswer(description: RTCSessionDescriptionInit): Promise<void> {
    if (this.closed) throw new Error('webrtc_transport_closed')
    const state = this.peer.signalingState
    const incomingSdp = normalizeSdp(description.sdp)
    const currentRemoteSdp = normalizeSdp(this.peer.remoteDescription?.sdp)
    // Idempotent no-op when the exact same answer was already applied; otherwise a
    // stable peer would throw "Called in wrong state: stable" on duplicate submission.
    if (state === 'stable' && currentRemoteSdp && incomingSdp === currentRemoteSdp) return
    if (state !== 'have-local-offer') throw new Error('webrtc_answer_stale')
    try {
      await this.peer.setRemoteDescription(description)
      await this.flushCandidates()
    } catch (error) {
      throw toDomainError(error, 'webrtc_answer_invalid')
    }
  }

  async addRemoteCandidate(candidate: RTCIceCandidateInit): Promise<void> {
    if (this.peer.remoteDescription) await this.peer.addIceCandidate(candidate)
    else this.pendingCandidates.push(candidate)
  }

  async completeRemoteIce(): Promise<void> {
    if (this.peer.remoteDescription) await this.peer.addIceCandidate(null)
    else this.pendingIceComplete = true
  }

  send(message: string, priority: TransportPriority = 'high'): void {
    this.sendMany([message], priority)
  }

  sendMany(messages: readonly string[], priority: TransportPriority = 'high'): void {
    if (!this.isOpen || !this.channel) throw new Error('data_channel_not_ready')
    const batch = messages.map(message => ({
      message,
      bytes: new TextEncoder().encode(message).byteLength,
    }))
    const batchBytes = batch.reduce((total, item) => total + item.bytes, 0)
    if (this.channel.bufferedAmount + this.queuedBytes + batchBytes > MAX_OUTBOUND_PENDING_BYTES) {
      throw new Error('data_channel_busy')
    }
    const target = priority === 'low' ? this.lowQueue : this.highQueue
    target.push(...batch)
    this.queuedBytes += batchBytes
    this.flushSendQueue()
  }

  close(): void {
    if (this.closed) return
    this.closed = true
    this.channel?.close()
    this.peer.close()
    this.channel = null
    this.pendingCandidates = []
    this.pendingIceComplete = false
    this.highQueue = []
    this.lowQueue = []
    this.queuedBytes = 0
  }

  private async flushCandidates(): Promise<void> {
    for (const candidate of this.pendingCandidates) await this.peer.addIceCandidate(candidate)
    this.pendingCandidates = []
    if (this.pendingIceComplete) {
      this.pendingIceComplete = false
      await this.peer.addIceCandidate(null)
    }
  }

  private bindChannel(channel: RTCDataChannel): void {
    // 覆盖前解绑旧 channel 的事件：重协商产生新 channel 时，
    // 旧 channel 迟到的事件不能继续喂给 session。
    const previous = this.channel
    if (previous) {
      previous.onopen = null
      previous.onmessage = null
      previous.onerror = null
      previous.onclose = null
    }
    this.channel = channel
    channel.bufferedAmountLowThreshold = BUFFERED_LOW_BYTES
    channel.onbufferedamountlow = () => this.flushSendQueue()
    channel.onopen = () => {
      this.flushSendQueue()
      this.options.onOpen()
    }
    channel.onmessage = event => {
      if (typeof event.data === 'string') this.options.onMessage(event.data)
    }
    channel.onerror = () => this.options.onError('data_channel_failed')
    channel.onclose = () => {
      if (!this.closed) this.options.onClose()
    }
  }

  private flushSendQueue(): void {
    const channel = this.channel
    if (!channel || channel.readyState !== 'open') return
    while ((this.highQueue.length || this.lowQueue.length) && channel.bufferedAmount <= MAX_BUFFERED_BYTES) {
      // High-priority gameplay frames (actions, dice, events) always drain ahead of low-priority assets.
      const next = this.highQueue.length ? this.highQueue.shift() : this.lowQueue.shift()
      if (!next) return
      this.queuedBytes = Math.max(0, this.queuedBytes - next.bytes)
      channel.send(next.message)
    }
  }
}
