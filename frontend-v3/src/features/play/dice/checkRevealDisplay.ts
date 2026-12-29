import type { CheckResult } from '@/api/types'

/** Pure display derivation for CheckRevealCard — verdict status, score,
 *  natural-roll badge, math breakdown, dice chips, mode badge. Kept out of
 *  the component so the card stays under the 500-line audit cap. */

export type CheckStatus = 'critical' | 'fumble' | 'success' | 'failure' | 'unknown'

export function checkStatus(chk: CheckResult): CheckStatus {
  const code = String(chk.verdict_code || '').toLowerCase()
  if (chk.is_critical || code === 'critical_success') return 'critical'
  if (chk.is_fumble || code === 'critical_failure' || code === 'fumble') return 'fumble'
  if (code.includes('success')) return 'success'
  if (code.includes('fail')) return 'failure'
  return 'unknown'
}

export function checkStatusLabel(
  chk: CheckResult,
  status: CheckStatus,
  t: (key: string) => string,
): string {
  const verdict = String(chk.verdict || '')
  // RT-specific band names ("Greater success", "Marginal success",
  // "Greater failure") live in the verdict field; prefer them when present
  // so RT checks show RT terminology.
  const rtBands = ['greater success', 'marginal success', 'greater failure']
  if (verdict && rtBands.some(band => verdict.toLowerCase().includes(band))) {
    return verdict
  }
  if (status === 'unknown') return verdict
  return {
    critical: t('criticalSuccess'),
    fumble: t('criticalFailure'),
    success: t('checkSuccess'),
    failure: t('checkFailure'),
    unknown: '',
  }[status]
}

export function displayScore(chk: CheckResult): number | undefined {
  if (typeof chk.threshold !== 'number' && typeof chk.total === 'number') return chk.total
  return chk.roll
}

export function natBadge(chk: CheckResult, revealed: boolean): string {
  if (!revealed || typeof chk.threshold === 'number') return ''
  if (!chk.dice || !/^(?:1)?d20$/i.test(String(chk.dice).trim())) return ''
  if (chk.roll === 20) return 'NAT 20'
  if (chk.roll === 1) return 'NAT 1'
  return ''
}

export function mathParts(chk: CheckResult) {
  if (typeof chk.threshold === 'number') {
    return {
      roll: `${chk.dice || 'd100'}=${chk.roll ?? ''}`,
      modifier: '',
      total: '',
      target: ` (≤ ${chk.threshold})`,
      isLowWins: true,
    }
  }
  const modifier = Number(chk.modifier || 0)
  const modifierText = modifier ? ` ${modifier > 0 ? '+' : '-'} ${Math.abs(modifier)}` : ''
  const total = typeof chk.total === 'number' ? ` = ${chk.total}` : ''
  return {
    roll: `${chk.dice || 'd20'}=${chk.roll ?? ''}`,
    modifier: modifierText,
    total,
    target: typeof chk.dc === 'number' ? ` vs DC ${chk.dc}` : '',
    isLowWins: false,
  }
}

export function diceChips(chk: CheckResult): Array<{ value: number; taken: boolean }> {
  const rolls = (chk.rolls?.length ? chk.rolls : [chk.roll])
    .filter((value): value is number => typeof value === 'number')
  if (rolls.length < 2) return []
  const takenIndex = rolls.findIndex(value => value === chk.roll)
  return rolls.map((value, index) => ({ value, taken: index === takenIndex }))
}

export function modeBadge(chk: CheckResult, t: (key: string) => string): string {
  const mode = String(chk.advantage_mode || '')
  if (chk.dice_mechanic === 'coc_bonus_penalty') {
    if (mode === 'advantage') return t('diceBonusDie')
    if (mode === 'disadvantage') return t('dicePenaltyDie')
  }
  if (mode === 'advantage') return t('checkModeAdvantage')
  if (mode === 'disadvantage') return t('checkModeDisadvantage')
  return ''
}
