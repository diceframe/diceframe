/**
 * Live Rule & Check Simulator for Creator Studio's Rule Designer.
 * Lets creators test their dice system, attribute modifiers, HP formula,
 * and check mechanics instantly without launching a full game.
 */

export interface SimulatedAttr {
  key: string
  name: string
  value: number
  modifier: number
}

export interface SimulatedCheckResult {
  diceExpr: string
  dieSides: number
  naturalRoll: number
  modifier: number
  total: number
  targetDc: number
  verdict: 'crit_success' | 'crit_failure' | 'success' | 'failure'
}

function parseDieSides(expr: string): number {
  const m = String(expr || 'd20').toLowerCase().match(/d(\d+)/)
  const sides = m ? Number(m[1]) : 20
  return Number.isFinite(sides) && sides >= 2 && sides <= 1000 ? sides : 20
}

export function computeModifier(value: number, dieSides: number): number {
  if (dieSides >= 100) return 0
  return Math.floor((value - 10) / 2)
}

export function buildSampleAttributes(rule: Record<string, unknown>): SimulatedAttr[] {
  const rawAttrs = Array.isArray(rule.attributes) ? (rule.attributes as Array<Record<string, unknown>>) : []
  const dieSides = parseDieSides(String(rule.dice_system || 'd20'))
  return rawAttrs.map((a, idx) => {
    const min = Number(a.min ?? (dieSides >= 100 ? 15 : 8))
    const max = Number(a.max ?? (dieSides >= 100 ? 90 : 18))
    const span = Math.max(1, max - min)
    const sampleVal = Math.round(min + span * (0.45 + ((idx * 17) % 35) / 100))
    return {
      key: String(a.key || `ATTR_${idx + 1}`),
      name: String(a.name || a.key || `Attr ${idx + 1}`),
      value: Math.min(max, Math.max(min, sampleVal)),
      modifier: computeModifier(sampleVal, dieSides),
    }
  })
}

export function evaluateSampleHp(rule: Record<string, unknown>, attrs: ReadonlyArray<SimulatedAttr>): number {
  const rawFormula = String(rule.hp_formula || '10 + CON').trim()
  let expr = rawFormula
  for (const attr of attrs) {
    const re = new RegExp(`\\b${attr.key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'gi')
    expr = expr.replace(re, String(attr.modifier || Math.floor(attr.value / 10)))
  }
  const tokens = expr.match(/[+-]?\s*\d+/g)
  if (!tokens) return 10
  const sum = tokens.reduce((acc, tok) => acc + Number(tok.replace(/\s+/g, '')), 0)
  return Math.max(1, Number.isFinite(sum) ? sum : 10)
}

export function simulateRuleCheck(
  rule: Record<string, unknown>,
  modifier: number,
  targetDc: number,
  rng: () => number = Math.random,
): SimulatedCheckResult {
  const checkMech = (rule.check_mechanic && typeof rule.check_mechanic === 'object')
    ? (rule.check_mechanic as Record<string, unknown>)
    : {}
  const diceExpr = String(checkMech.dice || rule.dice_system || 'd20')
  const dieSides = parseDieSides(diceExpr)
  const naturalRoll = Math.floor(rng() * dieSides) + 1
  const comparison = String(checkMech.comparison || (dieSides >= 100 ? 'roll_lte_target' : 'roll_plus_modifier_gte_target'))
  const crit = (checkMech.critical && typeof checkMech.critical === 'object')
    ? (checkMech.critical as Record<string, unknown>)
    : {}
  const critSuccess = Number(crit.success ?? (dieSides >= 100 ? 1 : dieSides))
  const critFailure = Number(crit.failure ?? (dieSides >= 100 ? 100 : 1))

  const rollUnder = comparison.includes('lte') || comparison.includes('under')
  const total = rollUnder ? naturalRoll : naturalRoll + modifier
  let verdict: SimulatedCheckResult['verdict']
  if (naturalRoll === critSuccess) verdict = 'crit_success'
  else if (naturalRoll === critFailure) verdict = 'crit_failure'
  else if (rollUnder ? total <= targetDc : total >= targetDc) verdict = 'success'
  else verdict = 'failure'

  return {
    diceExpr,
    dieSides,
    naturalRoll,
    modifier: rollUnder ? 0 : modifier,
    total,
    targetDc,
    verdict,
  }
}
