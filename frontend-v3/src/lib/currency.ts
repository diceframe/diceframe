/**
 * Multi-unit currency formatting & parsing utilities (canonical base-unit int <-> display/input).
 *
 * Backend economy operates strictly on canonical base-unit integers; UI code must
 * convert exclusively through this module instead of dividing/multiplying by 100.
 */

export interface CurrencyUnit {
  id: string
  name: string
  symbol?: string
  rate: number
}

export interface CurrencySystem {
  schema_version?: number
  base_unit: string
  display_unit?: string
  units: CurrencyUnit[]
}

const MAX_FORMAT_DECIMALS = 8
const DECIMAL_RE = /^\d+(\.\d+)?$/

export function resolveDisplayUnit(cs?: CurrencySystem | null): CurrencyUnit {
  const units = (cs?.units || []).filter(u => u && Number(u.rate) > 0)
  if (!units.length) return { id: 'unit', name: '', rate: 1 }
  const want = String(cs?.display_unit || cs?.base_unit || '')
  return units.find(u => u.id === want) || units[0]!
}

function decimalsForRate(rate: number): number | null {
  const r = Math.round(Number(rate) || 0)
  if (r <= 1) return null
  for (let candidate = 1; candidate <= MAX_FORMAT_DECIMALS; candidate += 1) {
    if (10 ** candidate % r === 0) return candidate
  }
  return null
}

function unitText(unit: CurrencyUnit, value: string): string {
  if (unit.symbol) return `${unit.symbol}${value}`
  return unit.name ? `${value} ${unit.name}` : value
}

/**
 * Editable unit for inputs: uses display unit when its rate has a finite decimal
 * representation (> 1), otherwise falls back to the base unit.
 */
export function resolveEditableUnit(cs?: CurrencySystem | null): CurrencyUnit {
  const display = resolveDisplayUnit(cs)
  const rate = Math.round(Number(display.rate) || 1)
  if (rate > 1 && decimalsForRate(rate) !== null) return display
  const units = (cs?.units || []).filter(u => u && Number(u.rate) > 0)
  return units.find(u => u.id === cs?.base_unit)
    || units.find(u => Math.round(Number(u.rate) || 0) === 1)
    || display
}

/**
 * Format one canonical base-unit integer for UI display.
 */
export function formatCurrencyAmount(
  amount: number,
  cs?: CurrencySystem | null,
  fallbackLabel?: string,
): string {
  const value = Math.round(Number(amount) || 0)
  if (!cs || !(cs.units || []).length) {
    return fallbackLabel ? `${value} ${fallbackLabel}` : String(value)
  }
  const sign = value < 0 ? '-' : ''
  const abs = Math.abs(value)
  const display = resolveDisplayUnit(cs)
  const displayRate = Math.round(Number(display.rate) || 1)
  if (displayRate > 1) {
    const decimals = decimalsForRate(displayRate)
    if (decimals !== null) {
      const text = (abs / displayRate).toFixed(decimals)
      return sign + unitText(display, text)
    }
  }
  const larger = (cs.units || [])
    .filter(u => Number(u.rate) > 1 && Number(u.rate) <= abs)
    .sort((a, b) => Number(b.rate) - Number(a.rate))
  if (larger.length) {
    const parts: string[] = []
    let remaining = abs
    for (const unit of larger) {
      const count = Math.floor(remaining / Number(unit.rate))
      remaining %= Number(unit.rate)
      if (count) parts.push(`${count} ${unit.name}`)
    }
    const baseUnit = (cs.units || []).find(u => u.id === cs.base_unit) || display
    if (remaining || !parts.length) parts.push(`${remaining} ${baseUnit.name || baseUnit.id}`)
    return sign + parts.join(' ')
  }
  if (displayRate === 1) return sign + unitText(display, String(abs))
  const baseUnit = (cs.units || []).find(u => u.id === cs.base_unit)
    || (cs.units || []).find(u => Number(u.rate) === 1)
    || display
  return sign + unitText(baseUnit, String(abs))
}

/**
 * Human-readable label for the editable input unit (aligned with parseCurrencyInput).
 */
export function currencyEditableUnitLabel(
  cs?: CurrencySystem | null,
  fallbackLabel?: string,
): string {
  const unit = resolveEditableUnit(cs)
  if (unit?.name) return unit.name
  return fallbackLabel || ''
}

/**
 * Canonical integer -> plain numeric string for edit inputs (round-trips with parseCurrencyInput).
 */
export function currencyAmountToInputText(
  amount: number,
  cs?: CurrencySystem | null,
): string {
  const value = Math.round(Number(amount) || 0)
  const unit = resolveEditableUnit(cs)
  const rate = Math.round(Number(unit.rate) || 1)
  if (rate <= 1) return String(value)
  const decimals = decimalsForRate(rate)
  if (decimals === null) return String(value)
  return (value / rate).toFixed(decimals)
}

/**
 * Parse an editable-unit decimal string into a canonical base-unit integer,
 * or null when invalid or not representable cleanly in base units.
 */
export function parseCurrencyInput(
  text: string | number,
  cs?: CurrencySystem | null,
  options?: { allowZero?: boolean },
): number | null {
  const raw = String(text ?? '').trim()
  if (!DECIMAL_RE.test(raw)) return null
  const unit = resolveEditableUnit(cs)
  const rate = Math.round(Number(unit.rate) || 1)
  const [intPart, fracPart = ''] = raw.split('.')
  let canonical = Number(intPart) * rate
  if (fracPart) {
    const denominator = 10 ** fracPart.length
    const numerator = Number(fracPart)
    const scaled = (numerator * rate) / denominator
    if (!Number.isInteger(scaled)) return null
    canonical += scaled
  }
  const allowZero = options?.allowZero === true
  return canonical > 0 || (allowZero && canonical === 0) ? canonical : null
}

/**
 * Input step matching the editable unit's decimal precision.
 */
export function currencyInputStep(cs?: CurrencySystem | null): string {
  const unit = resolveEditableUnit(cs)
  const rate = Math.round(Number(unit.rate) || 1)
  const decimals = rate > 1 ? decimalsForRate(rate) : null
  if (decimals === null) return '1'
  return `0.${'0'.repeat(decimals - 1)}1`
}

/**
 * Extract a valid CurrencySystem from a rule_meta object, if present.
 */
export function extractCurrencySystem(ruleMeta?: Record<string, unknown> | null): CurrencySystem | null {
  const raw = ruleMeta?.currency_system
  if (!raw || typeof raw !== 'object') return null
  const cs = raw as Partial<CurrencySystem>
  if (!Array.isArray(cs.units) || !cs.units.length || typeof cs.base_unit !== 'string') return null
  return cs as CurrencySystem
}
