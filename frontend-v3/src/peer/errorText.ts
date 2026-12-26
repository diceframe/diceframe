/**
 * Translate peer-connection diagnostics (WebRTC negotiation errors and our domain error codes)
 * into localizable i18n keys so raw browser messages never reach end users.
 */
export type PeerErrorI18nKey = 'directConnectAnswerOutdated' | 'directConnectNegotiationFailed'

export function peerErrorI18nKey(detail: string): PeerErrorI18nKey | null {
  if (!detail) return null
  if (detail.includes('webrtc_answer_stale')) return 'directConnectAnswerOutdated'
  if (
    detail.includes('webrtc_offer_stale')
    || detail.includes('webrtc_answer_invalid')
    || detail.includes('webrtc_offer_invalid')
    || detail.includes('webrtc_offer_failed')
    || detail.includes('webrtc_transport_closed')
    || detail.includes('offer_creation_failed')
    || detail.includes('answer_creation_failed')
  ) {
    return 'directConnectNegotiationFailed'
  }
  // Defensive fallback for stale sessions persisted before error codes existed, or
  // any browser RTC DOMException that slips through a path we did not anticipate.
  if (/RTCPeerConnection|setRemoteDescription|setLocalDescription|createOffer|createAnswer|Called in wrong state|Failed to set (remote|local) (offer|answer) sdp|InvalidStateError|OperationError/i.test(detail)) {
    return 'directConnectNegotiationFailed'
  }
  return null
}
