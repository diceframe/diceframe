import { describe, expect, it } from 'vitest'
import {
  adjustFormulaModifier,
  extractRollResult,
  nextFormulaForDie,
  parseSidesFromFormula,
} from '../playToolsHelpers'

describe('playToolsHelpers', () => {
  it('parses sides from formulas with a d20 default', () => {
    expect(parseSidesFromFormula('1d20')).toBe(20)
    expect(parseSidesFromFormula('2D6+3')).toBe(6)
    expect(parseSidesFromFormula('d100')).toBe(100)
    expect(parseSidesFromFormula('2d1')).toBe(2)
    expect(parseSidesFromFormula('plain')).toBe(20)
  })

  it('advances a die face click into the next pool formula', () => {
    expect(nextFormulaForDie('1d20', 20)).toBe('2d20')
    expect(nextFormulaForDie('2d6+3', 6)).toBe('3d6+3')
    expect(nextFormulaForDie('20d6+3', 6)).toBe('20d6+3')
    expect(nextFormulaForDie('1d20+2', 6)).toBe('1d6')
    expect(nextFormulaForDie(' 3d8-1 ', 8)).toBe('4d8-1')
  })

  it('adjusts flat formula modifiers and drops zero modifiers', () => {
    expect(adjustFormulaModifier('1d20', 2)).toBe('1d20+2')
    expect(adjustFormulaModifier('1d20+2', -2)).toBe('1d20')
    expect(adjustFormulaModifier('1d20+2', -1)).toBe('1d20+1')
    expect(adjustFormulaModifier('1d20-1', 1)).toBe('1d20')
    expect(adjustFormulaModifier('   ', 1)).toBe('1d20+1')
    expect(adjustFormulaModifier('1d6', -3)).toBe('1d6-3')
  })

  it('extracts rolls, totals, and critical outcomes from roll responses', () => {
    expect(extractRollResult({ rolls: [3, 5], total: 8 }, '2d6')).toEqual({
      rolls: [3, 5],
      total: 8,
      sides: 6,
      outcome: 'normal',
    })
    expect(extractRollResult({ result: { dice: ['4', '6'] } }, '2d6')).toEqual({
      rolls: [4, 6],
      total: 10,
      sides: 6,
      outcome: 'normal',
    })
    expect(extractRollResult({ total: 17 }, '1d20+5')).toEqual({
      rolls: [17],
      total: 17,
      sides: 20,
      outcome: 'normal',
    })
    expect(extractRollResult({ rolls: [20] }, '1d20')).toMatchObject({ outcome: 'critical' })
    expect(extractRollResult({ rolls: [1] }, '1d20')).toMatchObject({ outcome: 'fumble' })
    expect(extractRollResult({ rolls: [20, 5], outcome: 'critical hit' }, '2d20')).toMatchObject({ outcome: 'critical' })
    expect(extractRollResult({ rolls: [2, 3], tier: 'fumble' }, '2d6')).toMatchObject({ outcome: 'fumble' })
  })
})
