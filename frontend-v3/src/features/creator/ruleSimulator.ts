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
