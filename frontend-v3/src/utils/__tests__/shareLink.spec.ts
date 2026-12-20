import { describe, expect, it } from 'vitest'
import { buildJoinLink, buildPairingPayload, isLoopbackUrl, normalizePublicBaseUrl, withHost } from '../shareLink'

describe('utils/shareLink', () => {
  it('builds native diceframe://pair QR payload with normalized backend URL and short code', () => {
    const payload = buildPairingPayload('https://trpg.example.com/app///', 'AB34CD56')
    expect(payload).toBe('diceframe://pair?s=https%3A%2F%2Ftrpg.example.com%2Fapp&c=AB34CD56')
  })

  it('detects loopback URLs accurately', () => {
    expect(isLoopbackUrl('http://localhost:5179/#/join?game=g1')).toBe(true)
    expect(isLoopbackUrl('http://127.0.0.1:18000/#/join?game=g1')).toBe(true)
    expect(isLoopbackUrl('http://[::1]:18000/')).toBe(true)
    expect(isLoopbackUrl('http://192.168.1.25:18000/')).toBe(false)
    expect(isLoopbackUrl('https://diceframe.example.com/')).toBe(false)
  })

  it('replaces host while preserving protocol, port, and path', () => {
    expect(withHost('http://localhost:5179/app/', '192.168.1.42')).toBe('http://192.168.1.42:5179/app')
    expect(withHost('https://localhost:8443', 'fe80::1')).toBe('https://[fe80::1]:8443')
  })

  it('builds shareable join links with share=1, optional seat token, and optional server', () => {
    expect(normalizePublicBaseUrl('play.example.com/')).toBe('http://play.example.com')
    const url = buildJoinLink('demo_1', 'https://play.example.com', 'seat_tok_abc', 'https://api.example.com')
    expect(url).toContain('https://play.example.com/#/join?')
    const hashParams = new URLSearchParams(url.split('#/join?')[1] || '')
    expect(hashParams.get('game')).toBe('demo_1')
    expect(hashParams.get('share')).toBe('1')
    expect(hashParams.get('seat')).toBe('seat_tok_abc')
    expect(hashParams.get('server')).toBe('https://api.example.com')
  })
})
