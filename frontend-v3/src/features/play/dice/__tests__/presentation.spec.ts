import { describe, expect, it } from 'vitest'
import { projectedFaces, validPercentileDice } from '../presentation'

describe('dice presentation projection', () => {
  it('validates CoC percentile dice structures strictly', () => {
    expect(validPercentileDice({
      units: 5,
      tens: [30, 80],
      candidates: [35, 85],
      taken_index: 0,
      bonus_dice: 1,
      penalty_dice: 0,
    })).toBe(true)

    expect(validPercentileDice({
      units: 0,
      tens: [0],
      candidates: [100],
      taken_index: 0,
      bonus_dice: 0,
      penalty_dice: 0,
    })).toBe(true)

    expect(validPercentileDice({
      units: 5,
      tens: [35],
      candidates: [40],
      taken_index: 0,
      bonus_dice: 0,
      penalty_dice: 0,
    })).toBe(false)
  })

  it('projects percentile dice with units + tens faces and taken flag', () => {
    const faces = projectedFaces({
      dice: 'd100',
      roll: 35,
      percentile_dice: {
        units: 5,
        tens: [30, 80],
        candidates: [35, 85],
        taken_index: 0,
        bonus_dice: 1,
        penalty_dice: 0,
      },
    })
    expect(faces).toEqual([
      { value: 5, label: '5', sides: 10, taken: true },
      { value: 30, label: '30', sides: 100, taken: true },
      { value: 80, label: '80', sides: 100, taken: false },
    ])
  })

  it('projects advantage/disadvantage d20 rolls marking the authoritative adopted die', () => {
    const faces = projectedFaces({
      dice: '2d20+4',
      roll: 18,
      rolls: [7, 18],
    })
    expect(faces).toEqual([
      { value: 7, label: '7', sides: 20, taken: false },
      { value: 18, label: '18', sides: 20, taken: true },
    ])
  })

  it('rejects out-of-range rolls or non-standard expressions safely', () => {
    expect(projectedFaces({ dice: '1d20', roll: 25, rolls: [25] })).toEqual([])
    expect(projectedFaces({ dice: 'custom', roll: 5 })).toEqual([])
  })
})
