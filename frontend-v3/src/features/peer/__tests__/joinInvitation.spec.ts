import { describe, expect, it } from 'vitest'
import { encodePeerInvites } from '@/peer/inviteCode'
import { classifyJoinInvitation, joinInvitationErrorKeys } from '../joinInvitation'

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
  it('handles empty and non-URL / non-DFP2 input', () => {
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

  it('classifies HTTP invite URLs and rejects unsupported or unsafe links', () => {
    const joinLink = 'https://play.example.com/#/join?game=g1&share=1&seat=tok123'
    expect(classifyJoinInvitation(joinLink)).toEqual({
      kind: 'link',
      url: joinLink,
      origin: 'https://play.example.com',
    })

    const playShare = 'http://192.168.1.5:8080/#/play?game=g1&share=1'
    expect(classifyJoinInvitation(playShare)).toEqual({
      kind: 'link',
      url: playShare,
      origin: 'http://192.168.1.5:8080',
    })

    // Play link without share=1 is rejected
    expect(classifyJoinInvitation('https://play.example.com/#/play?game=g1')).toEqual({
      kind: 'invalid',
      reason: 'unsupported-link',
    })
    // Peer link is rejected
    expect(classifyJoinInvitation('https://play.example.com/#/join?game=g1&peer=1')).toEqual({
      kind: 'invalid',
      reason: 'unsupported-link',
    })
    // Missing game param
    expect(classifyJoinInvitation('https://play.example.com/#/join?share=1')).toEqual({
      kind: 'invalid',
      reason: 'missing-game',
    })
    // Credentials in URL rejected
    expect(classifyJoinInvitation('https://user:pass@play.example.com/#/join?game=g1')).toEqual({
      kind: 'invalid',
      reason: 'link',
    })
    expect(joinInvitationErrorKeys['expired-code']).toBe('peerInviteExpired')
  })
})
