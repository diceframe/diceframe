import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { WebRtcTransport } from '@/peer/transport/WebRtcTransport'

function sessionDescription(init: RTCSessionDescriptionInit) {
  return {
    type: init.type,
    sdp: init.sdp,
    toJSON: () => ({ type: init.type, sdp: init.sdp }),
  }
}

class FakeRtcPeerConnection {
  static instances: FakeRtcPeerConnection[] = []
  signalingState: RTCSignalingState = 'stable'
  remoteDescription: ReturnType<typeof sessionDescription> | null = null
  localDescription: ReturnType<typeof sessionDescription> | null = null
  iceGatheringState: RTCIceGatheringState = 'complete'
  connectionState: RTCPeerConnectionState = 'new'
  onicecandidate: ((event: { candidate: unknown }) => void) | null = null
  onconnectionstatechange: (() => void) | null = null
  ondatachannel: ((event: { channel: unknown }) => void) | null = null
  setRemoteDescriptionImpl: ((description: RTCSessionDescriptionInit) => void) | null = null
  channel = {
    readyState: 'connecting',
    bufferedAmount: 0,
    bufferedAmountLowThreshold: 0,
    onbufferedamountlow: null,
    onopen: null,
    onmessage: null,
    onerror: null,
    onclose: null,
    close: () => undefined,
    send: () => undefined,
  }

  constructor() {
    FakeRtcPeerConnection.instances.push(this)
  }

  createDataChannel(): RTCDataChannel {
    return this.channel as unknown as RTCDataChannel
  }

  async createOffer(): Promise<RTCSessionDescriptionInit> {
    return { type: 'offer', sdp: 'v=0\r\no=- offer\r\n' }
  }

  async createAnswer(): Promise<RTCSessionDescriptionInit> {
    return { type: 'answer', sdp: 'v=0\r\no=- answer\r\n' }
  }

  async setLocalDescription(description: RTCSessionDescriptionInit): Promise<void> {
    this.localDescription = sessionDescription(description)
    this.signalingState = description.type === 'offer' ? 'have-local-offer' : 'stable'
  }

  async setRemoteDescription(description: RTCSessionDescriptionInit): Promise<void> {
    this.setRemoteDescriptionImpl?.(description)
    if (description.type === 'answer' && this.signalingState !== 'have-local-offer') {
      throw new Error("Failed to execute 'setRemoteDescription' on 'RTCPeerConnection': Failed to set remote answer sdp: Called in wrong state: stable")
    }
    if (description.type === 'offer' && this.signalingState !== 'stable') {
      throw new Error("Failed to execute 'setRemoteDescription' on 'RTCPeerConnection': Failed to set remote offer sdp: Called in wrong state: have-local-offer")
    }
    this.remoteDescription = sessionDescription(description)
    this.signalingState = description.type === 'offer' ? 'have-remote-offer' : 'stable'
  }

  async addIceCandidate(): Promise<void> {}

  close(): void {}
}

function createTransport(initiator: boolean): WebRtcTransport {
  return new WebRtcTransport({
    initiator,
    stunUrls: [],
    onIceCandidate: () => undefined,
    onIceComplete: () => undefined,
    onState: () => undefined,
    onOpen: () => undefined,
    onMessage: () => undefined,
    onClose: () => undefined,
    onError: () => undefined,
  })
}

describe('WebRtcTransport signaling guards', () => {
  const originalRtcPeerConnection = globalThis.RTCPeerConnection

  beforeEach(() => {
    FakeRtcPeerConnection.instances = []
    globalThis.RTCPeerConnection = FakeRtcPeerConnection as unknown as typeof RTCPeerConnection
  })

  afterEach(() => {
    globalThis.RTCPeerConnection = originalRtcPeerConnection
  })

  it('maps answer applied in stable state to a domain error instead of leaking the raw browser message', async () => {
    const transport = createTransport(false)
    await expect(transport.acceptAnswer({ type: 'answer', sdp: 'v=0\r\no=- answer\r\n' })).rejects.toThrow(/^webrtc_answer_stale$/)
  })

  it('treats a duplicate answer submission as an idempotent no-op', async () => {
    const transport = createTransport(true)
    await transport.createOffer()
    await transport.acceptAnswer({ type: 'answer', sdp: 'v=0\r\no=- answer\r\n' })
    await expect(transport.acceptAnswer({ type: 'answer', sdp: 'v=0\r\no=- answer\r\n' })).resolves.toBeUndefined()
  })

  it('rejects a stale answer that differs from the already applied one', async () => {
    const transport = createTransport(true)
    await transport.createOffer()
    await transport.acceptAnswer({ type: 'answer', sdp: 'v=0\r\no=- answer\r\n' })
    await expect(transport.acceptAnswer({ type: 'answer', sdp: 'v=0\r\no=- old-answer\r\n' })).rejects.toThrow(/^webrtc_answer_stale$/)
  })

  it('treats a duplicate answer as idempotent even when the browser rewrote the stored remote SDP', async () => {
    const transport = createTransport(true)
    await transport.createOffer()
    const answer = { type: 'answer' as const, sdp: 'v=0\r\no=- answer\r\n' }
    await transport.acceptAnswer(answer)
    const peer = FakeRtcPeerConnection.instances[0]
    peer.remoteDescription!.sdp = 'v=0\nx-browser-rewritten:1\no=- answer\n'
    await expect(transport.acceptAnswer(answer)).resolves.toBeUndefined()
  })

  it('applies a concurrently submitted duplicate answer only once', async () => {
    const transport = createTransport(true)
    await transport.createOffer()
    const peer = FakeRtcPeerConnection.instances[0]
    let setRemoteCalls = 0
    const original = peer.setRemoteDescription.bind(peer)
    peer.setRemoteDescription = async description => {
      setRemoteCalls += 1
      await Promise.resolve()
      return original(description)
    }
    const answer = { type: 'answer' as const, sdp: 'v=0\r\no=- answer\r\n' }
    await Promise.all([transport.acceptAnswer(answer), transport.acceptAnswer(answer)])
    expect(setRemoteCalls).toBe(1)
  })

  it('returns the existing answer for a duplicate offer and rejects offers in a non-stable state', async () => {
    const transport = createTransport(false)
    const offer = { type: 'offer' as const, sdp: 'v=0\r\no=- offer\r\n' }
    const answer = await transport.acceptOffer(offer)
    expect(answer.type).toBe('answer')
    const peer = FakeRtcPeerConnection.instances[0]
    const setRemoteSpy = peer.setRemoteDescription.bind(peer)
    let setRemoteCalls = 0
    peer.setRemoteDescription = async desc => {
      setRemoteCalls += 1
      return setRemoteSpy(desc)
    }
    const duplicate = await transport.acceptOffer(offer)
    expect(duplicate.sdp).toBe(answer.sdp)
    expect(setRemoteCalls).toBe(0)

    const busyTransport = createTransport(false)
    FakeRtcPeerConnection.instances[1].signalingState = 'have-local-offer'
    await expect(busyTransport.acceptOffer({ type: 'offer', sdp: 'v=0\r\no=- other\r\n' })).rejects.toThrow(/^webrtc_offer_stale$/)
  })

  it('wraps browser setRemoteDescription failures as webrtc_offer_invalid', async () => {
    const transport = createTransport(false)
    const peer = FakeRtcPeerConnection.instances[0]
    peer.setRemoteDescriptionImpl = () => {
      throw new Error("Failed to execute 'setRemoteDescription' on 'RTCPeerConnection': malformed sdp")
    }
    await expect(transport.acceptOffer({ type: 'offer', sdp: 'v=0\r\no=- broken\r\n' })).rejects.toThrow(/^webrtc_offer_invalid$/)
  })
})
