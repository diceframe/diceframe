import type { RuleCapabilitiesResponse } from '@/api/modules/catalog'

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

function evalSafeArithmetic(expr: string, vars: Record<string, number>): number | null {
  const tokens: string[] = []
  let i = 0
  while (i < expr.length) {
    const ch = expr[i]!
    if (/\s/.test(ch)) {
      i += 1
      continue
    }
    if (ch === '/' && expr[i + 1] === '/') {
      tokens.push('//')
      i += 2
      continue
    }
    if ('+-*/,()'.includes(ch)) {
      tokens.push(ch)
      i += 1
      continue
    }
    if (/\d/.test(ch)) {
      let j = i
      while (j < expr.length && /[\d.]/.test(expr[j]!)) j += 1
      tokens.push(expr.slice(i, j))
      i = j
      continue
    }
    if (/[A-Za-z_]/.test(ch)) {
      let j = i
      while (j < expr.length && /[A-Za-z0-9_]/.test(expr[j]!)) j += 1
      tokens.push(expr.slice(i, j))
      i = j
      continue
    }
    return null
  }

  let pos = 0
  const peek = () => tokens[pos]
  const consume = () => tokens[pos++]

  function parseExpr(): number | null {
    let left = parseTerm()
    if (left === null) return null
    while (peek() === '+' || peek() === '-') {
      const op = consume()
      const right = parseTerm()
      if (right === null) return null
      left = op === '+' ? left + right : left - right
    }
    return left
  }

  function parseTerm(): number | null {
    let left = parseUnary()
    if (left === null) return null
    while (peek() === '*' || peek() === '/' || peek() === '//') {
      const op = consume()
      const right = parseUnary()
      if (right === null) return null
      if (op === '*') left *= right
      else if (right === 0) return null
      else if (op === '//') left = Math.floor(left / right)
      else left = Math.trunc(left / right)
    }
    return left
  }

  function parseUnary(): number | null {
    if (peek() === '+') {
      consume()
      return parseUnary()
    }
    if (peek() === '-') {
      consume()
      const val = parseUnary()
      return val === null ? null : -val
    }
    return parsePrimary()
  }

  function parsePrimary(): number | null {
    const tok = peek()
    if (!tok) return null
    if (tok === '(') {
      consume()
      const val = parseExpr()
      if (val === null || consume() !== ')') return null
      return val
    }
    if (/^\d/.test(tok)) {
      consume()
      const num = Number(tok)
      return Number.isFinite(num) ? Math.trunc(num) : null
    }
    if (/^[A-Za-z_]/.test(tok)) {
      consume()
      if (peek() === '(') {
        consume()
        const args: number[] = []
        if (peek() !== ')') {
          while (true) {
            const arg = parseExpr()
            if (arg === null) return null
            args.push(arg)
            if (peek() === ',') consume()
            else break
          }
        }
        if (consume() !== ')' || !args.length) return null
        const fn = tok.toLowerCase()
        if (fn === 'max') return Math.max(...args)
        if (fn === 'min') return Math.min(...args)
        if (fn === 'abs') return Math.abs(args[0]!)
        if (fn === 'int') return Math.trunc(args[0]!)
        return null
      }
      return vars[tok] ?? vars[tok.toLowerCase()] ?? 0
    }
    return null
  }

  const out = parseExpr()
  if (out === null || pos !== tokens.length || !Number.isFinite(out)) return null
  return Math.trunc(out)
}

export function evaluateSampleHp(rule: Record<string, unknown>, attrs: ReadonlyArray<SimulatedAttr>): number {
  const rawFormula = String(rule.hp_formula || '10 + CON').trim()
  const vars: Record<string, number> = { con: 0, con_mod: 0, class_hp_die: 8 }
  for (const attr of attrs) {
    const val = attr.modifier || Math.floor(attr.value / 10)
    vars[attr.key] = val
    vars[attr.key.toLowerCase()] = val
    vars[attr.key.toUpperCase()] = val
    if (attr.key.toLowerCase() === 'con') {
      vars.con_mod = attr.modifier
    }
  }
  const evaluated = evalSafeArithmetic(rawFormula, vars)
  return Math.max(1, evaluated !== null ? evaluated : 10)
}

/** Evaluates hp_formula with raw attribute values matching backend RuleSystem.calculate_hp(). */
export function evaluateEngineHpFormula(rule: Record<string, unknown>, attrs: ReadonlyArray<SimulatedAttr>): number {
  const rawFormula = String(rule.hp_formula || '10 + con * 2').trim()
  const vars: Record<string, number> = { con: 10, con_mod: 0, class_hp_die: 8 }
  for (const attr of attrs) {
    vars[attr.key] = attr.value
    vars[attr.key.toLowerCase()] = attr.value
    vars[attr.key.toUpperCase()] = attr.value
    if (attr.key.toLowerCase() === 'con') {
      vars.con_mod = Math.floor((attr.value - 10) / 2)
    }
  }
  const evaluated = evalSafeArithmetic(rawFormula, vars)
  return Math.max(1, evaluated !== null ? evaluated : 10)
}

export interface RuleDraftValidationIssue {
  key: string
  params?: Record<string, string | number>
}

const DEFAULT_CHECK_MECHANICS: Record<string, Record<string, unknown>> = {
  d20: {
    dice: 'd20',
    comparison: 'roll_plus_modifier_gte_target',
    critical: { success: 20, failure: 1 },
  },
  d100: {
    dice: 'd100',
    comparison: 'roll_lte_target',
    difficulty_levels: true,
    critical: { success: 1, failure: 100 },
  },
  none: {
    dice: 'none',
    comparison: 'narrative_only',
  },
}

const ALLOWED_COMPARISONS_BY_DICE: Record<string, ReadonlySet<string>> = {
  d20: new Set(['roll_plus_modifier_gte_target']),
  d100: new Set(['roll_lte_target']),
  none: new Set(['narrative_only', 'none']),
}

export function defaultCheckMechanicForDice(
  diceSystem: string,
  capabilities?: RuleCapabilitiesResponse | null,
): Record<string, unknown> {
  const normalized = String(diceSystem || 'd20').trim().toLowerCase()
  const descriptor = capabilities?.dice_systems?.find(d => d.id === normalized)
  if (descriptor?.default_check_mechanic && typeof descriptor.default_check_mechanic === 'object') {
    return JSON.parse(JSON.stringify(descriptor.default_check_mechanic)) as Record<string, unknown>
  }
  const fallback = DEFAULT_CHECK_MECHANICS[normalized]
  if (fallback) {
    return JSON.parse(JSON.stringify(fallback)) as Record<string, unknown>
  }
  return { dice: normalized }
}

export function isValidHpFormula(
  formula: string,
  attrs: ReadonlyArray<SimulatedAttr> = [],
): boolean {
  const trimmed = String(formula || '').trim()
  if (!trimmed) return false
  const vars: Record<string, number> = { con: 10, CON: 10, siz: 50, SIZ: 50, con_mod: 0, class_hp_die: 8 }
  for (const attr of attrs) {
    const val = Math.max(1, Number(attr.value) || 10)
    vars[attr.key] = val
    vars[attr.key.toLowerCase()] = val
    vars[attr.key.toUpperCase()] = val
    if (attr.key.toLowerCase() === 'con') {
      vars.con_mod = Math.floor((val - 10) / 2)
    }
  }
  return evalSafeArithmetic(trimmed, vars) !== null
}

export function validateRuleDraftClient(
  draft: Record<string, unknown> | null,
  capabilities?: RuleCapabilitiesResponse | null,
): RuleDraftValidationIssue[] {
  if (!draft || typeof draft !== 'object') return []
  const issues: RuleDraftValidationIssue[] = []

  const ruleName = String(draft.rule_name || '').trim()
  if (!ruleName) {
    issues.push({ key: 'ruleAiValNameRequired' })
  }

  const supportedDice = capabilities?.supported_dice_system_ids?.length
    ? capabilities.supported_dice_system_ids
    : ['d20', 'd100', 'none']
  const dice = String(draft.dice_system || 'd20').trim().toLowerCase()
  if (!supportedDice.includes(dice)) {
    issues.push({ key: 'ruleAiValDiceUnsupported', params: { dice } })
  }

  if (draft.check_mechanic !== undefined && draft.check_mechanic !== null) {
    if (typeof draft.check_mechanic !== 'object' || Array.isArray(draft.check_mechanic)) {
      issues.push({ key: 'ruleAiValCheckMechanicInvalid' })
    } else {
      const check = draft.check_mechanic as Record<string, unknown>
      if ('dice' in check) {
        const checkDice = String(check.dice || '').trim().toLowerCase()
        if (checkDice !== dice) {
          issues.push({ key: 'ruleAiValCheckDiceMismatch', params: { dice } })
        }
      }
      if ('comparison' in check && check.comparison !== undefined && check.comparison !== null) {
        const comparison = String(check.comparison || '').trim().toLowerCase()
        const allowed = ALLOWED_COMPARISONS_BY_DICE[dice]
        if (allowed && comparison && !allowed.has(comparison)) {
          issues.push({ key: 'ruleAiValCheckComparisonIncompatible', params: { comparison, dice } })
        }
      }
    }
  }

  const [dcMin, dcMax] = capabilities?.max_check_dc_range ?? [1, 40]
  if (dice === 'd20' && draft.max_check_dc !== undefined) {
    const rawDc = draft.max_check_dc
    const numDc = typeof rawDc === 'boolean' ? Number.NaN : Number(rawDc)
    if (!Number.isInteger(numDc) || numDc < dcMin || numDc > dcMax) {
      issues.push({ key: 'ruleAiValMaxDcRange', params: { min: dcMin, max: dcMax } })
    }
  }

  if (draft.hp_formula !== undefined && draft.hp_formula !== null) {
    if (typeof draft.hp_formula !== 'string' || !isValidHpFormula(draft.hp_formula, buildSampleAttributes(draft))) {
      issues.push({ key: 'ruleAiValHpFormulaInvalid' })
    }
  }

  if (Array.isArray(draft.attributes)) {
    const seen = new Set<string>()
    draft.attributes.forEach((rawAttr, idx) => {
      if (!rawAttr || typeof rawAttr !== 'object') {
        issues.push({ key: 'ruleAiValAttrKeyEmpty', params: { index: idx + 1 } })
        return
      }
      const attr = rawAttr as Record<string, unknown>
      const key = String(attr.key || '').trim()
      if (!key) {
        issues.push({ key: 'ruleAiValAttrKeyEmpty', params: { index: idx + 1 } })
      } else {
        const lowered = key.toLowerCase()
        if (seen.has(lowered)) {
          issues.push({ key: 'ruleAiValAttrKeyDuplicate', params: { key } })
        }
        seen.add(lowered)
      }
      if (attr.min !== undefined && attr.max !== undefined) {
        const min = Number(attr.min)
        const max = Number(attr.max)
        if (!Number.isFinite(min) || !Number.isFinite(max) || min > max) {
          issues.push({ key: 'ruleAiValAttrRangeInvalid', params: { key: key || `#${idx + 1}` } })
        }
      }
    })
  }

  return issues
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
