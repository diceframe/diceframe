/**
 * Minimum length for a room password being set now. The server enforces the
 * same rules; passwords are NEVER trimmed anywhere (create, change, or join).
 * Mirrors frontend-v2/src/utils/roomPassword.ts & src/engine/modules/room_access.py.
 */
export const ROOM_PASSWORD_MIN_LENGTH = 6

export type RoomPasswordProblem = 'blank' | 'too_short'

export function roomPasswordProblem(password: string): RoomPasswordProblem | null {
  const value = String(password ?? '')
  if (!value) return null
  if (!value.trim()) return 'blank'
  // Count Unicode code points like the server does, not UTF-16 code units.
  return [...value].length < ROOM_PASSWORD_MIN_LENGTH ? 'too_short' : null
}

export function isRoomPasswordTooShort(password: string): boolean {
  return roomPasswordProblem(password) === 'too_short'
}

export function roomPasswordProblemMessage(
  problem: RoomPasswordProblem,
): ['roomPasswordBlank' | 'roomPasswordTooShort', Record<string, number>] {
  return problem === 'blank'
    ? ['roomPasswordBlank', {}]
    : ['roomPasswordTooShort', { min: ROOM_PASSWORD_MIN_LENGTH }]
}
