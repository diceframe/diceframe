import {
  encodeManualAnswer,
  encodeManualOffer,
  type ManualAnswerBundle,
  type ManualOfferBundle,
} from '@/peer/hubless/inviteFormats'
import { WebRtcTransport } from '@/peer/transport/WebRtcTransport'

export interface ManualTransportContext {
  stunUrls: readonly string[]
  iceServers?: readonly RTCIceServer[]
  onOpen: (peerId: string) => void
  onMessage: (peerId: string, raw: string) => void
  onClose: (peerId: string, detail: string) => void
  onDisconnected: (peerId: string) => void
  registerTransport: (peerId: string, transport: WebRtcTransport) => void
}

const MAX_MANUAL_CANDIDATES = 48
const ICE_GATHER_TIMEOUT_MS = 4_500

function createGatheringTransport(
  remotePeerId: string,
  initiator: boolean,
  ctx: ManualTransportContext,
): { transport: WebRtcTransport; candidates: RTCIceCandidateInit[]; gathered: Promise<void> } {
  const candidates: RTCIceCandidateInit[] = []
  let done = () => undefined
  const gathered = new Promise<void>(resolve => {
    const timer = window.setTimeout(resolve, ICE_GATHER_TIMEOUT_MS)
    done = () => {
      window.clearTimeout(timer)
      resolve()
    }
  })
  const transport = new WebRtcTransport({
    initiator,
    stunUrls: ctx.stunUrls,
    iceServers: ctx.iceServers,
    onIceCandidate: candidate => {
      if (candidates.length < MAX_MANUAL_CANDIDATES) candidates.push(candidate)
    },
    onIceComplete: done,
    onState: state => {
      if (state === 'failed') ctx.onClose(remotePeerId, 'direct_connect_failed')
      if (state === 'disconnected') ctx.onDisconnected(remotePeerId)
    },
    onOpen: () => ctx.onOpen(remotePeerId),
    onMessage: raw => ctx.onMessage(remotePeerId, raw),
    onError: detail => ctx.onClose(remotePeerId, detail),
    onClose: () => ctx.onClose(remotePeerId, 'peer_closed'),
  })
  ctx.registerTransport(remotePeerId, transport)
  return { transport, candidates, gathered }
}

export async function createManualOfferCode(
  hostPeerId: string,
  guestPeerId: string,
  meta: {
    roomId: string
    seatProof: string
    gameKey: string
    gameTitle?: string
    actorId?: string
    actorName?: string
    expiresAt: string
  },
  ctx: ManualTransportContext,
): Promise<string> {
  const { transport, candidates, gathered } = createGatheringTransport(guestPeerId, true, ctx)
  const offer = await transport.createOffer()
  await gathered
  const bundle: ManualOfferBundle = {
    version: 1,
    kind: 'offer',
    roomId: meta.roomId,
    peerId: guestPeerId,
    hostPeerId,
    seatProof: meta.seatProof,
    gameKey: meta.gameKey,
    ...(meta.gameTitle ? { gameTitle: meta.gameTitle } : {}),
    ...(meta.actorId ? { actorId: meta.actorId } : {}),
    ...(meta.actorName ? { actorName: meta.actorName } : {}),
    expiresAt: meta.expiresAt,
    stunUrls: [...ctx.stunUrls],
    sdp: transport.localDescription?.sdp || offer.sdp || '',
    candidates,
  }
  return encodeManualOffer(bundle)
}

export async function acceptManualOfferCode(
  offer: ManualOfferBundle,
  ctx: ManualTransportContext,
): Promise<string> {
  const { transport, candidates, gathered } = createGatheringTransport(offer.hostPeerId, false, ctx)
  const answer = await transport.acceptOffer({ type: 'offer', sdp: offer.sdp })
  for (const candidate of offer.candidates) await transport.addRemoteCandidate(candidate)
  await transport.completeRemoteIce()
  await gathered
  const bundle: ManualAnswerBundle = {
    version: 1,
    kind: 'answer',
    roomId: offer.roomId,
    peerId: offer.peerId,
    seatProof: offer.seatProof,
    sdp: transport.localDescription?.sdp || answer.sdp || '',
    candidates,
  }
  return encodeManualAnswer(bundle)
}

export async function applyManualAnswerToTransport(
  transport: WebRtcTransport,
  answer: ManualAnswerBundle,
): Promise<void> {
  await transport.acceptAnswer({ type: 'answer', sdp: answer.sdp })
  for (const candidate of answer.candidates) await transport.addRemoteCandidate(candidate)
  await transport.completeRemoteIce()
}
