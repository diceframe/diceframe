import { describe, expect, it } from 'vitest'
import {
  currencyAmountToInputText,
  currencyEditableUnitLabel,
  currencyInputStep,
  extractCurrencySystem,
  formatCurrencyAmount,
  parseCurrencyInput,
  resolveDisplayUnit,
  resolveEditableUnit,
  type CurrencySystem,
} from '../currency'

const USD_SYSTEM: CurrencySystem = {
  base_unit: 'cent',
  display_unit: 'dollar',
  units: [
    { id: 'cent', name: 'Cent', rate: 1 },
    { id: 'dollar', name: 'Dollar', symbol: '$', rate: 100 },
  ],
}

const SINGLE_UNIT_SYSTEM: CurrencySystem = {
  base_unit: 'stone',
  display_unit: 'stone',
  units: [{ id: 'stone', name: '灵石', rate: 1 }],
}

const NON_DECIMAL_SYSTEM: CurrencySystem = {
  base_unit: 'copper',
  display_unit: 'silver',
  units: [
    { id: 'copper', name: '铜币', rate: 1 },
    { id: 'silver', name: '银币', rate: 3 },
  ],
}

describe('currency utilities', () => {
  it('formats decimal display units, single units, non-decimal systems, and fallback labels', () => {
    expect(formatCurrencyAmount(25, USD_SYSTEM)).toBe('$0.25')
    expect(formatCurrencyAmount(-1250, USD_SYSTEM)).toBe('-$12.50')
    expect(formatCurrencyAmount(25, SINGLE_UNIT_SYSTEM)).toBe('25 灵石')
    expect(formatCurrencyAmount(7, NON_DECIMAL_SYSTEM)).toBe('2 银币 1 铜币')
    expect(formatCurrencyAmount(2, NON_DECIMAL_SYSTEM)).toBe('2 铜币')
    expect(formatCurrencyAmount(42, null, 'GP')).toBe('42 GP')
    expect(formatCurrencyAmount(42, null)).toBe('42')
  })

  it('resolves editable units and input steps consistently with parseCurrencyInput', () => {
    expect(resolveDisplayUnit(USD_SYSTEM).id).toBe('dollar')
    expect(resolveEditableUnit(USD_SYSTEM).id).toBe('dollar')
    expect(currencyInputStep(USD_SYSTEM)).toBe('0.01')
    expect(currencyEditableUnitLabel(USD_SYSTEM)).toBe('Dollar')
    expect(currencyAmountToInputText(125, USD_SYSTEM)).toBe('1.25')
    expect(parseCurrencyInput('1.25', USD_SYSTEM)).toBe(125)
    expect(parseCurrencyInput('0.005', USD_SYSTEM)).toBeNull()
    expect(parseCurrencyInput('0', USD_SYSTEM)).toBeNull()
    expect(parseCurrencyInput('0', USD_SYSTEM, { allowZero: true })).toBe(0)

    // Non-decimal rate falls back to base unit so inputs remain exact
    expect(resolveEditableUnit(NON_DECIMAL_SYSTEM).id).toBe('copper')
    expect(currencyInputStep(NON_DECIMAL_SYSTEM)).toBe('1')
    expect(currencyEditableUnitLabel(NON_DECIMAL_SYSTEM)).toBe('铜币')
    expect(currencyAmountToInputText(7, NON_DECIMAL_SYSTEM)).toBe('7')
    expect(parseCurrencyInput('7', NON_DECIMAL_SYSTEM)).toBe(7)
    expect(parseCurrencyInput('1.5', NON_DECIMAL_SYSTEM)).toBeNull()
  })

  it('extracts valid CurrencySystem from rule_meta and ignores malformed inputs', () => {
    expect(extractCurrencySystem({ currency_system: USD_SYSTEM })).toEqual(USD_SYSTEM)
    expect(extractCurrencySystem({ currency_system: { units: [] } })).toBeNull()
    expect(extractCurrencySystem(null)).toBeNull()
  })
})
