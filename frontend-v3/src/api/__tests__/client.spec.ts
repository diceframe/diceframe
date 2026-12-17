import { beforeEach, describe, expect, it } from 'vitest'
import {
  ApiError,
  buildApiUrl,
  clearAccessToken,
  errorMessage,
  getAccessToken,
  getRoomToken,
  normalizeBackendUrl,
  setAccessToken,
  storeRoomToken,
} from '../client'

describe('api/client utilities', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('normalizes valid backend URLs and rejects invalid ones', () => {
    expect(normalizeBackendUrl('127.0.0.1:18000/')).toBe('http://127.0.0.1:18000')
    expect(normalizeBackendUrl('https://play.diceframe.app///')).toBe('https://play.diceframe.app')
    expect(normalizeBackendUrl('javascript:alert(1)')).toBe('')
    expect(normalizeBackendUrl('https://user:pass@example.com')).toBe('')
    expect(normalizeBackendUrl('')).toBe('')
  })

  it('builds /api-prefixed paths cleanly', () => {
    expect(buildApiUrl('/games')).toBe('/api/games')
    expect(buildApiUrl('games/demo')).toBe('/api/games/demo')
    expect(buildApiUrl('/api/config')).toBe('/api/config')
  })

  it('stores and clears access & room tokens', () => {
    setAccessToken('secret-tok')
    expect(getAccessToken()).toBe('secret-tok')
    clearAccessToken()
    expect(getAccessToken()).toBe('')

    storeRoomToken('g1', 'room-tok')
    expect(getRoomToken('g1')).toBe('room-tok')
    storeRoomToken('g1', '')
    expect(getRoomToken('g1')).toBe('')
  })

  it('extracts friendly errorMessage from ApiError, Error, and unknown', () => {
    expect(errorMessage(new ApiError('Bad Request', 400))).toBe('Bad Request')
    expect(errorMessage(new Error('Boom'))).toBe('Boom')
    expect(errorMessage('raw string')).toBe('raw string')
  })
})
