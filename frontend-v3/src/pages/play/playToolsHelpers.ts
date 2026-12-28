import type { DiceSoundOutcome } from '@/features/play/dice/sound'

export interface RollResultEntry {
  id: number
  formula: string
  reason: string
  rolls: number[]
  sides: number
  total: number
  outcome: DiceSoundOutcome
  visibility: 'party' | 'private'
}

export interface PendingRollRequest {
  id: string
  label?: string
  formula?: string
  skill?: string
  reason?: string
  status?: string
  check?: { skill?: string; ability?: string }
  target_uids?: string[]
  results?: Record<string, unknown>
}

export interface ExtractedRollResult {
  rolls: number[]
  total: number
  sides: number
  outcome: DiceSoundOutcome
}

export const DIE_FACES = [4, 6, 8, 10, 12, 20, 100] as const

export function parseSidesFromFormula(formula: string): number {
  const m = formula.toLowerCase().match(/d(\d+)/)
  return m ? Math.max(2, Number(m[1])) : 20
}

/** Compute the next dice-pool formula after clicking a die face button. */
export function nextFormulaForDie(current: string, sides: number): string {
  const cur = current.trim()
  const re = new RegExp(`^(\\d+)d${sides}([+-]\\d+)?$`, 'i')
  const match = cur.match(re)
  if (match) {
    const nextCount = Math.min(20, Number(match[1]) + 1)
    return `${nextCount}d${sides}${match[2] || ''}`
  }
  return `1d${sides}`
}

/** Add a flat modifier to a dice formula, normalizing a zero total modifier away. */
export function adjustFormulaModifier(current: string, delta: number): string {
  const cur = current.trim() || '1d20'
  const match = cur.match(/^(.+?)([+-]\d+)$/)
  if (match) {
    const base = match[1]
    const nextMod = Number(match[2]) + delta
    return nextMod === 0 ? base : `${base}${nextMod > 0 ? '+' : ''}${nextMod}`
  }
  return `${cur}${delta > 0 ? '+' : ''}${delta}`
}

export function extractRollResult(res: Record<string, unknown>, formula: string): ExtractedRollResult {
  const r = (res.result && typeof res.result === 'object' ? res.result : res) as Record<string, unknown>
  const sides = parseSidesFromFormula(formula)
  const rawRolls = r.rolls || r.dice || r.values || r.individual_rolls
  let rolls: number[] = Array.isArray(rawRolls)
    ? rawRolls.map(n => Number(n)).filter(n => Number.isFinite(n))
    : []
  const total = Number(r.total ?? r.value ?? r.roll ?? (rolls.length ? rolls.reduce((a, b) => a + b, 0) : 0))
  if (!rolls.length && Number.isFinite(total)) rolls = [total]
  let outcome: DiceSoundOutcome = 'normal'
  const rawOutcome = String(r.outcome || r.tier || '').toLowerCase()
  if (rawOutcome.includes('crit') || (sides === 20 && rolls.length === 1 && rolls[0] === 20)) outcome = 'critical'
  else if (rawOutcome.includes('fumble') || (sides === 20 && rolls.length === 1 && rolls[0] === 1)) outcome = 'fumble'
  return { rolls, total: Number.isFinite(total) ? total : 0, sides, outcome }
}
