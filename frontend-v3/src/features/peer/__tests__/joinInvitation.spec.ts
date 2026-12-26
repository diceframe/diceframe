import { describe, expect, it } from 'vitest'
import { encodePeerInvites } from '@/peer/inviteCode'
import {
  encodeHublessInvite,
  encodeManualAnswer,
  encodeManualOffer,
  randomToken,
} from '@/peer/hubless/inviteFormats'
import {
  buildDesktopDeepLink,
  classifyJoinInvitation,
  joinInvitationErrorKeys,
  unwrapDeepLinkInvitation,
} from '../joinInvitation'

function makeInviteCode(expiresAt: string): string {
  const [encoded] = encodePeerInvites(
    {
      room_code: 'ABCD1234',
      host_peer_id: 'h_1234567890',
      host_token: 'h'.repeat(40),
      websocket_url: 'wss://hub.example.com/ws',
      expires_at: expiresAt,
      invitations: [{ peer_id: 'p_1234567890', token: 'g'.repeat(40) }],
    },
    ['stun:stun.cloudflare.com:3478'],
    'demo_game',
  )
  return encoded!.inviteCode
}

describe('features/peer/joinInvitation', () => {
  it('handles empty and non-URL / non-code input', () => {
    expect(classifyJoinInvitation('   ')).toEqual({ kind: 'empty' })
    expect(classifyJoinInvitation('hello world')).toEqual({ kind: 'invalid', reason: 'input' })
  })

  it('classifies valid, malformed, and expired DFP2 peer invite codes', () => {
    const valid = makeInviteCode(new Date(Date.now() + 3600_000).toISOString())
    expect(classifyJoinInvitation(`  ${valid}  `)).toEqual({ kind: 'peer', code: valid })

    const expired = makeInviteCode(new Date(Date.now() - 60_000).toISOString())
    expect(classifyJoinInvitation(expired)).toEqual({ kind: 'invalid', reason: 'expired-code' })

    expect(classifyJoinInvitation('DFP2-not-valid')).toEqual({ kind: 'invalid', reason: 'code' })
  })

  it('classifies DFD1 hubless invites and DFM1 manual offer/answer bundles', () => {
    const hubless = encodeHublessInvite({
      version: 1,
      mode: 'nostr',
      roomId: randomToken(16),
      roomSecret: randomToken(20),
      peerId: `p_${randomToken(10)}`,
      hostPeerId: `h_${randomToken(10)}`,
      seatProof: randomToken(16),
      gameKey: 'demo_game',
      gameTitle: 'Demo',
      expiresAt: new Date(Date.now() + 3600_000).toISOString(),
      stunUrls: ['stun:stun.cloudflare.com:3478'],
    })
    const resHubless = classifyJoinInvitation(hubless)
    expect(resHubless.kind).toBe('hubless')

    const expiredHubless = encodeHublessInvite({
      version: 1,
      mode: 'nostr',
      roomId: randomToken(16),
      roomSecret: randomToken(20),
      peerId: `p_${randomToken(10)}`,
      hostPeerId: `h_${randomToken(10)}`,
      seatProof: randomToken(16),
      gameKey: 'demo_game',
      expiresAt: new Date(Date.now() - 60_000).toISOString(),
      stunUrls: [],
    })
    expect(classifyJoinInvitation(expiredHubless)).toEqual({ kind: 'invalid', reason: 'expired-code' })

    const offer = encodeManualOffer({
      version: 1,
      kind: 'offer',
      roomId: randomToken(12),
      peerId: `p_${randomToken(10)}`,
      hostPeerId: `h_${randomToken(10)}`,
      seatProof: randomToken(16),
      gameKey: 'demo_game',
      expiresAt: new Date(Date.now() + 3600_000).toISOString(),
      stunUrls: [],
      sdp: 'v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\n',
      candidates: [],
    })
    expect(classifyJoinInvitation(offer).kind).toBe('manual-offer')

    const answer = encodeManualAnswer({
      version: 1,
      kind: 'answer',
      roomId: randomToken(12),
      peerId: `p_${randomToken(10)}`,
      seatProof: randomToken(16),
      sdp: 'v=0\r\no=- 3 4 IN IP4 127.0.0.1\r\n',
      candidates: [],
    })
    expect(classifyJoinInvitation(answer).kind).toBe('manual-answer')
  })

  it('classifies HTTP invite URLs, unwraps diceframe:// deep links, and rejects unsafe links', () => {
    const joinLink = 'https://play.example.com/#/join?game=g1&share=1&seat=tok123'
    expect(classifyJoinInvitation(joinLink)).toEqual({
      kind: 'link',
      url: joinLink,
      origin: 'https://play.example.com',
      gameKey: 'g1',
      hasSeatToken: true,
    })

    const deepLink = buildDesktopDeepLink(joinLink)
    expect(deepLink.startsWith('diceframe://join?url=')).toBe(true)
    expect(unwrapDeepLinkInvitation(deepLink)).toBe(joinLink)
    expect(classifyJoinInvitation(deepLink)).toEqual({
      kind: 'link',
      url: joinLink,
      origin: 'https://play.example.com',
      gameKey: 'g1',
      hasSeatToken: true,
    })

    const playShare = 'http://192.168.1.5:8080/#/play?game=g1&share=1'
    expect(classifyJoinInvitation(playShare)).toEqual({
      kind: 'link',
      url: playShare,
      origin: 'http://192.168.1.5:8080',
      gameKey: 'g1',
      hasSeatToken: false,
    })

    expect(classifyJoinInvitation('https://play.example.com/#/play?game=g1')).toEqual({
      kind: 'invalid',
      reason: 'unsupported-link',
    })
    expect(classifyJoinInvitation('https://play.example.com/#/join?game=g1&peer=1')).toEqual({
      kind: 'invalid',
      reason: 'unsupported-link',
    })
    expect(classifyJoinInvitation('https://play.example.com/#/join?share=1')).toEqual({
      kind: 'invalid',
      reason: 'missing-game',
    })
    expect(classifyJoinInvitation('https://user:pass@play.example.com/#/join?game=g1')).toEqual({
      kind: 'invalid',
      reason: 'link',
    })
    expect(joinInvitationErrorKeys['expired-code']).toBe('peerInviteExpired')
  })
})
