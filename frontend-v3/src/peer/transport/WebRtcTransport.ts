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
  private appliedAnswerSdp: string | null = null
  private acceptedOfferSdp: string | null = null
  private cachedAnswer: RTCSessionDescriptionInit | null = null
  private pendingOffer: { sdp: string; promise: Promise<RTCSessionDescriptionInit> } | null = null
  private pendingAnswer: { sdp: string; promise: Promise<void> } | null = null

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
    const incomingSdp = normalizeSdp(description.sdp)
    // Duplicate offer (e.g. signaling resend or retried join): reuse the answer we
    // already negotiated instead of re-entering the browser's signaling state machine.
    if (incomingSdp && this.acceptedOfferSdp === incomingSdp && this.cachedAnswer) {
      return { ...this.cachedAnswer }
    }
    if (this.pendingOffer) {
      if (incomingSdp && this.pendingOffer.sdp === incomingSdp) return this.pendingOffer.promise
      throw new Error('webrtc_offer_stale')
    }
    if (this.peer.signalingState !== 'stable') throw new Error('webrtc_offer_stale')
    const task = (async (): Promise<RTCSessionDescriptionInit> => {
      try {
        await this.peer.setRemoteDescription(description)
        await this.flushCandidates()
        const answer = await this.peer.createAnswer()
        await this.peer.setLocalDescription(answer)
        if (!this.peer.localDescription) throw new Error('webrtc_offer_failed')
        const result = this.peer.localDescription.toJSON()
        this.acceptedOfferSdp = incomingSdp
        this.cachedAnswer = { type: result.type, sdp: result.sdp }
        return result
      } catch (error) {
        throw toDomainError(error, 'webrtc_offer_invalid')
      }
    })()
    this.pendingOffer = { sdp: incomingSdp, promise: task }
    try {
      return await task
    } finally {
      if (this.pendingOffer?.promise === task) this.pendingOffer = null
    }
  }

  async acceptAnswer(description: RTCSessionDescriptionInit): Promise<void> {
    if (this.closed) throw new Error('webrtc_transport_closed')
    const incomingSdp = normalizeSdp(description.sdp)
    // Idempotent no-op when this exact answer was already applied (or is in flight);
    // otherwise a stable peer throws "Called in wrong state: stable" on duplicates.
    if (incomingSdp && this.appliedAnswerSdp === incomingSdp) return
    if (this.pendingAnswer) {
      if (incomingSdp && this.pendingAnswer.sdp === incomingSdp) return this.pendingAnswer.promise
      throw new Error('webrtc_answer_stale')
    }
    if (this.peer.signalingState !== 'have-local-offer') throw new Error('webrtc_answer_stale')
    const task = (async (): Promise<void> => {
      try {
        await this.peer.setRemoteDescription(description)
        this.appliedAnswerSdp = incomingSdp
        await this.flushCandidates()
      } catch (error) {
        throw toDomainError(error, 'webrtc_answer_invalid')
      }
    })()
    this.pendingAnswer = { sdp: incomingSdp, promise: task }
    try {
      await task
    } finally {
      if (this.pendingAnswer?.promise === task) this.pendingAnswer = null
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
    this.appliedAnswerSdp = null
    this.acceptedOfferSdp = null
    this.cachedAnswer = null
    this.pendingOffer = null
    this.pendingAnswer = null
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
