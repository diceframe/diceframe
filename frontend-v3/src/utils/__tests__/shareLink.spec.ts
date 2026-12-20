import { describe, expect, it } from 'vitest'
import {
  buildJoinLink,
  buildPairingPayload,
  isLoopbackUrl,
  normalizePublicBaseUrl,
  withHost,
} from '../shareLink'

describe('shareLink', () => {
  it('builds native diceframe://pair QR payload with normalized backend URL and short code', () => {
    const payload = buildPairingPayload('https://trpg.example.com/app///', 'AB34CD56')
    expect(payload).toBe('diceframe://pair?s=https%3A%2F%2Ftrpg.example.com%2Fapp&c=AB34CD56')

    const parsed = new URL(payload)
    expect(parsed.protocol).toBe('diceframe:')
    expect(parsed.searchParams.get('s')).toBe('https://trpg.example.com/app')
    expect(parsed.searchParams.get('c')).toBe('AB34CD56')
  })

  it('normalizes public base URLs with optional scheme and subpath', () => {
    expect(normalizePublicBaseUrl('192.168.1.50:18000/')).toBe('http://192.168.1.50:18000')
    expect(normalizePublicBaseUrl('https://play.diceframe.app/sub/')).toBe('https://play.diceframe.app/sub')
  })

  it('detects loopback URLs accurately', () => {
    expect(isLoopbackUrl('http://localhost:18000')).toBe(true)
    expect(isLoopbackUrl('http://127.0.0.1:18000')).toBe(true)
    expect(isLoopbackUrl('http://[::1]:18000')).toBe(true)
    expect(isLoopbackUrl('http://192.168.1.10:18000')).toBe(false)
    expect(isLoopbackUrl('https://trpg.example.com')).toBe(false)
    expect(isLoopbackUrl('not-a-url')).toBe(false)
  })

  it('replaces host preserving scheme, port, path, and IPv6 brackets', () => {
    expect(withHost('http://localhost:18000/trpg/', '192.168.1.8')).toBe('http://192.168.1.8:18000/trpg')
    expect(withHost('https://localhost:8443', 'fe80::1')).toBe('https://[fe80::1]:8443')
  })

  it('builds share join links with share=1, optional seat token, and optional server', () => {
    const url = buildJoinLink('demo_1', 'https://play.example.com', 'seat_tok_abc', 'https://api.example.com/')
    expect(url).toContain('https://play.example.com/#/join?')
    const hashParams = new URLSearchParams(url.split('#/join?')[1] || '')
    expect(hashParams.get('game')).toBe('demo_1')
    expect(hashParams.get('share')).toBe('1')
    expect(hashParams.get('seat')).toBe('seat_tok_abc')
    expect(hashParams.get('server')).toBe('https://api.example.com')
  })
})
