import { describe, expect, it } from 'vitest'
import { peerErrorI18nKey } from '@/peer/errorText'

describe('peerErrorI18nKey', () => {
  it('maps domain signaling error codes to localized message keys', () => {
    expect(peerErrorI18nKey('webrtc_answer_stale')).toBe('directConnectAnswerOutdated')
    expect(peerErrorI18nKey('webrtc_answer_invalid')).toBe('directConnectNegotiationFailed')
    expect(peerErrorI18nKey('webrtc_offer_stale')).toBe('directConnectNegotiationFailed')
    expect(peerErrorI18nKey('webrtc_offer_failed')).toBe('directConnectNegotiationFailed')
  })

  it('maps legacy raw browser RTCPeerConnection errors to a friendly key', () => {
    expect(peerErrorI18nKey(
      "Failed to execute 'setRemoteDescription' on 'RTCPeerConnection': Failed to set remote answer sdp: Called in wrong state: stable",
    )).toBe('directConnectNegotiationFailed')
  })

  it('leaves unrelated details untouched', () => {
    expect(peerErrorI18nKey('seat_revoked')).toBeNull()
    expect(peerErrorI18nKey('')).toBeNull()
  })
})
