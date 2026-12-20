import { describe, expect, it } from 'vitest'
import {
  ROOM_PASSWORD_MIN_LENGTH,
  isRoomPasswordTooShort,
  roomPasswordProblem,
  roomPasswordProblemMessage,
} from '../roomPassword'

describe('features/create/roomPassword', () => {
  it('accepts empty password as no password', () => {
    expect(roomPasswordProblem('')).toBeNull()
    expect(isRoomPasswordTooShort('')).toBe(false)
  })

  it('rejects whitespace-only password without trimming', () => {
    expect(roomPasswordProblem('      ')).toBe('blank')
    expect(roomPasswordProblem('\t\n  ')).toBe('blank')
    expect(roomPasswordProblemMessage('blank')).toEqual(['roomPasswordBlank', {}])
  })

  it('enforces minimum 6 Unicode code points without trimming leading/trailing spaces', () => {
    expect(ROOM_PASSWORD_MIN_LENGTH).toBe(6)
    expect(roomPasswordProblem('12345')).toBe('too_short')
    expect(isRoomPasswordTooShort('abcde')).toBe(true)
    expect(roomPasswordProblem('123456')).toBeNull()
    // Leading/trailing spaces count as characters when non-whitespace is present
    expect(roomPasswordProblem('  ab  ')).toBeNull()
    // Surrogate pairs count as 1 Unicode code point each (5 astral chars < 6)
    const fiveAstral = '\u{1D400}\u{1D401}\u{1D402}\u{1D403}\u{1D404}'
    const sixAstral = `${fiveAstral}\u{1D405}`
    expect(fiveAstral.length).toBe(10)
    expect(roomPasswordProblem(fiveAstral)).toBe('too_short')
    expect(roomPasswordProblem(sixAstral)).toBeNull()
    expect(roomPasswordProblemMessage('too_short')).toEqual(['roomPasswordTooShort', { min: 6 }])
  })
})
