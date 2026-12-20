/**
 * Per-card seat control contract for game creation (human / ai / unclaimed).
 *
 * Mirrors backend Player Control Contract and frontend-v2/src/features/create/cardControl.ts.
 * Slot 0 is always the GM seat and can only toggle human <-> ai (never unclaimed).
 * Additional slots default to 'unclaimed' so seats wait for players instead of auto-acting.
 */

export const CARD_CONTROL_MODES = ['human', 'ai', 'unclaimed'] as const

export type CardControlMode = (typeof CARD_CONTROL_MODES)[number]

export function defaultCardControl(index: number): CardControlMode {
  return index === 0 ? 'human' : 'unclaimed'
}

export const GM_SEAT_CONTROL_MODES: readonly CardControlMode[] = ['human', 'ai']

export function cardControlModesAt(index: number): readonly CardControlMode[] {
  return index === 0 ? GM_SEAT_CONTROL_MODES : CARD_CONTROL_MODES
}

export function normalizeCardControl(value: unknown, index: number): CardControlMode {
  const text = String(value ?? '')
  return (cardControlModesAt(index) as readonly string[]).includes(text)
    ? (text as CardControlMode)
    : defaultCardControl(index)
}

export function syncCardControls(
  count: number,
  current: readonly unknown[],
): CardControlMode[] {
  return Array.from(
    { length: Math.max(0, count) },
    (_, index) => normalizeCardControl(current[index], index),
  )
}

export function cardControlPayload(
  count: number,
  current: readonly unknown[],
): CardControlMode[] {
  return syncCardControls(count, current)
}

export function cardControlAt(current: readonly unknown[], index: number): CardControlMode {
  return normalizeCardControl(current[index], index)
}

export function cycleCardControl(
  current: readonly unknown[],
  index: number,
): CardControlMode[] {
  const next = syncCardControls(current.length, current)
  if (index < 0 || index >= next.length) return next
  const modes = cardControlModesAt(index)
  const position = modes.indexOf(next[index])
  next[index] = modes[(position + 1) % modes.length]
  return next
}

export function removeCardControl(
  current: readonly unknown[],
  index: number,
): CardControlMode[] {
  const next = syncCardControls(current.length, current)
  if (index < 0 || index >= next.length) return next
  next.splice(index, 1)
  return syncCardControls(next.length, next)
}
