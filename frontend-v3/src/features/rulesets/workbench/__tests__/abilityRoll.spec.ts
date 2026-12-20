import { describe, expect, it } from 'vitest'
import {
  MAX_ABILITY_ROLL_HISTORY,
  abandonRollRecord,
  abilityMultisetMatches,
  abilityRollHistory,
  abilityRollState,
  isValidManualValues,
  recommendedAssignment,
  withManualRecord,
  withRollResult,
} from '../abilityRoll'
import { emptyDraft, setDraftPath, type WorkbenchDraft } from '../draft'
import type { AbilityRoll, Requirement } from '../types.gen'

function makeRoll(rollId = 'roll_0123456789abcdef', values = [16, 14, 13, 12, 10, 8]): AbilityRoll {
  return {
    mode: 'rolled',
    roll_id: rollId,
    formula: '4d6kh3',
    rolls: [],
    values: [...values],
  }
}

function draftWith(overrides: Record<string, unknown>): WorkbenchDraft {
  let draft = emptyDraft('zh-CN')
  for (const [key, value] of Object.entries(overrides)) {
    draft = setDraftPath(draft, key, value)
  }
  return draft
}

describe('ability roll helpers', () => {
  it('derives idle/rolled/assigned/adjusted from the draft', () => {
    const roll = makeRoll()
    expect(abilityRollState(emptyDraft('zh-CN'))).toBe('idle')
    expect(abilityRollState(draftWith({ ability_method: 'rolled' }))).toBe('idle')
    expect(abilityRollState(draftWith({ ability_method: 'rolled', ability_roll: roll }))).toBe('rolled')
    // Permuted assignment still matches the multiset.
    expect(abilityRollState(draftWith({
      ability_method: 'rolled',
      ability_roll: roll,
      base_abilities: { str: 8, dex: 10, con: 12, int: 13, wis: 14, cha: 16 },
    }))).toBe('assigned')
    // Same set, different multiset (duplicate values) is NOT a match.
    const dupRoll = makeRoll('roll_aaaaaaaaaaaaaaaa', [16, 16, 14, 12, 10, 8])
    expect(abilityRollState(draftWith({
      ability_method: 'rolled',
      ability_roll: dupRoll,
      base_abilities: { str: 16, dex: 16, con: 14, int: 12, wis: 10, cha: 8 },
    }))).toBe('assigned')
    expect(abilityRollState(draftWith({
      ability_method: 'rolled',
      ability_roll: dupRoll,
      base_abilities: { str: 16, dex: 14, con: 14, int: 12, wis: 10, cha: 8 },
    }))).toBe('adjusted')
    expect(abilityMultisetMatches([16, 16, 14, 12, 10, 8], { str: 16, dex: 14, con: 14, int: 12, wis: 10, cha: 8 })).toBe(false)
    // Manual and legacy records do not enter the rolled state machine.
    expect(abilityRollState(draftWith({
      ability_method: 'rolled',
      ability_roll: { mode: 'manual', roll_id: null, formula: null, rolls: [], values: [10, 10, 10, 10, 10, 10] },
    }))).toBe('idle')
    expect(abilityRollState(draftWith({
      ability_method: 'rolled',
      ability_roll: { mode: 'unverified', source: 'legacy' },
    }))).toBe('idle')
    // Non-rolled methods ignore any stale roll record.
    expect(abilityRollState(draftWith({ ability_method: 'standard_array', ability_roll: roll }))).toBe('idle')
  })

  it('stores a new roll without touching base_abilities and archives the previous roll', () => {
    const first = makeRoll('roll_1111111111111111')
    const second = makeRoll('roll_2222222222222222', [15, 14, 13, 12, 10, 9])
    const draft = draftWith({
      ability_method: 'rolled',
      ability_roll: first,
      base_abilities: { str: 18, dex: 8 },
    })
    const next = withRollResult(draft, second)
    expect(next.ability_roll).toEqual(second)
    expect(next.ability_roll_history).toEqual([first])
    expect(next.base_abilities).toEqual({ str: 18, dex: 8 })
    expect(next.ability_method).toBe('rolled')
    expect(draft.ability_roll).toEqual(first)
  })

  it('keeps only the newest twenty history entries and skips non-rolled records', () => {
    const history = Array.from({ length: MAX_ABILITY_ROLL_HISTORY }, (_, index) => makeRoll(`roll_${(index + 1).toString(16).padStart(16, '0')}`))
    const current = makeRoll('roll_ffffffffffffffff')
    const draft = draftWith({ ability_method: 'rolled', ability_roll: current, ability_roll_history: history })
    const next = withRollResult(draft, makeRoll('roll_eeeeeeeeeeeeeeee'))
    const nextHistory = next.ability_roll_history as AbilityRoll[]
    expect(nextHistory).toHaveLength(20)
    expect(nextHistory[0].roll_id).toBe('roll_0000000000000002')
    expect(nextHistory[19].roll_id).toBe('roll_ffffffffffffffff')

    const manual: WorkbenchDraft = {
      ability_method: 'rolled',
      ability_roll: { mode: 'manual', roll_id: null, formula: null, rolls: [], values: [10, 10, 10, 10, 10, 10] },
    }
    const afterManual = withRollResult(manual, makeRoll('roll_3333333333333333'))
    expect('ability_roll_history' in afterManual).toBe(false)
    expect(abilityRollHistory(afterManual)).toEqual([])
    expect(abilityRollHistory(draftWith({ ability_roll_history: 'broken' }))).toEqual([])
  })

  it('writes manual records with the exact contract shape', () => {
    const draft = withManualRecord(emptyDraft('zh-CN'), [10, 11, 12, 13, 14, 15])
    expect(draft.ability_roll).toEqual({
      mode: 'manual',
      roll_id: null,
      formula: null,
      rolls: [],
      values: [10, 11, 12, 13, 14, 15],
    })
    expect(isValidManualValues([10, 11, 12, 13, 14, 15])).toBe(true)
    expect(isValidManualValues([10, 11, 12, 13, 14])).toBe(false)
    expect(isValidManualValues([2, 11, 12, 13, 14, 15])).toBe(false)
    expect(isValidManualValues([10, 11, 12, 13, 14, 19])).toBe(false)
    expect(isValidManualValues([10, 11, 12, 13, 14, 15.5])).toBe(false)
  })

  it('returns a recommended assignment only when all six values are present', () => {
    const req = (recommended: unknown): Requirement => ({
      id: 'abilities',
      kind: 'abilities',
      title: 'Abilities',
      abilities: recommended === undefined
        ? { methods: [] }
        : { methods: [], recommended_values: recommended as Record<string, number> },
    })
    expect(recommendedAssignment(req({ str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 }))).toEqual({
      str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8,
    })
    expect(recommendedAssignment(req({ str: 15, dex: 14, con: 13, int: 12, wis: 10 }))).toBeNull()
    expect(recommendedAssignment(req({ str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: '8' }))).toBeNull()
    expect(recommendedAssignment(req(undefined))).toBeNull()
    expect(recommendedAssignment(null)).toBeNull()
  })

  it('abandons a roll record into a manual record carrying the current base scores', () => {
    const roll = makeRoll()
    const draft = draftWith({
      ability_method: 'rolled',
      ability_roll: roll,
      base_abilities: { str: 12, dex: 11, con: 14, int: 9, wis: 13, cha: 10 },
    })
    const next = abandonRollRecord(draft)
    expect(next).not.toBeNull()
    expect(next!.ability_roll).toEqual({
      mode: 'manual',
      roll_id: null,
      formula: null,
      rolls: [],
      values: [12, 11, 14, 9, 13, 10],
    })
    expect(next!.ability_roll_history).toEqual([roll])
    expect(next!.base_abilities).toEqual({ str: 12, dex: 11, con: 14, int: 9, wis: 13, cha: 10 })

    expect(abandonRollRecord(draftWith({ ability_method: 'rolled', ability_roll: roll, base_abilities: { str: 12 } }))).toBeNull()
    expect(abandonRollRecord(draftWith({
      ability_method: 'rolled',
      ability_roll: roll,
      base_abilities: { str: 2, dex: 11, con: 14, int: 9, wis: 13, cha: 10 },
    }))).toBeNull()
  })
})
