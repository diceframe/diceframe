import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ABILITIES_PAYLOAD, harness, makeRoll, resetPlanIds } from './helpers'
import type { AbilityKey } from '../draft'
import type { AbilityRoll, Requirement } from '../types.gen'

describe('character workbench ability rolls', () => {
  beforeEach(() => {
    resetPlanIds()
  })

  it('rolls into ability_roll only, archives the previous roll and keeps base_abilities untouched', async () => {
    const h = harness()
    await h.store.open()
    h.store.setDraftField('ability_method', 'rolled')
    await h.store.flushScheduled()
    const rollOne = makeRoll(1)
    const rollTwo = makeRoll(2, [15, 14, 13, 12, 10, 9])
    h.rollResults.push(rollOne, rollTwo)

    const first = await h.store.rollAbilities()
    expect(first.status).toBe('rolled')
    expect(h.store.draft.value.ability_roll).toEqual(rollOne)
    expect(h.store.draft.value.base_abilities).toEqual({})
    expect(h.store.draftRevision.value).toBe(2)
    const rollMock = vi.mocked(h.api.roll)
    expect(rollMock.mock.calls[0][0]).toEqual({ planId: h.store.plan.value!.plan_id })

    const second = await h.store.rollAbilities()
    expect(second.status).toBe('rolled')
    expect(h.store.draft.value.ability_roll).toEqual(rollTwo)
    expect(h.store.draft.value.ability_roll_history).toEqual([rollOne])
    expect(h.store.draft.value.base_abilities).toEqual({})
    await h.store.flushScheduled()
    expect(h.store.evaluationStatus.value).toBe('fresh')
  })

  it('refuses concurrent rolls while one is in flight', async () => {
    const h = harness()
    await h.store.open()
    h.store.setDraftField('ability_method', 'rolled')
    let release!: (roll: AbilityRoll) => void
    h.api.roll = vi.fn(() => new Promise<AbilityRoll>((resolve) => {
      release = resolve
    }))
    const pending = h.store.rollAbilities()
    expect(h.store.isRolling.value).toBe(true)
    const busy = await h.store.rollAbilities()
    expect(busy.status).toBe('busy')
    expect(vi.mocked(h.api.roll)).toHaveBeenCalledTimes(1)
    release(makeRoll(5))
    const finished = await pending
    expect(finished.status).toBe('rolled')
    expect(h.store.isRolling.value).toBe(false)
  })

  it('fails cleanly when not in rolled mode or when the roll request errors', async () => {
    const h = harness()
    await h.store.open()
    const calls = vi.mocked(h.api.roll).mock.calls.length
    expect((await h.store.rollAbilities()).status).toBe('failed')
    expect(vi.mocked(h.api.roll).mock.calls.length).toBe(calls)

    h.store.setDraftField('ability_method', 'rolled')
    h.api.roll = vi.fn(async () => {
      throw new Error('roll failed')
    })
    const failed = await h.store.rollAbilities()
    expect(failed.status).toBe('failed')
    expect(h.store.lastError.value?.code).toBe('unknown')
    expect(h.store.isRolling.value).toBe(false)
  })

  it('requires confirmation before rerolling over an adjusted assignment', async () => {
    const h = harness()
    await h.store.open()
    h.store.setDraftField('ability_method', 'rolled')
    const rollOne = makeRoll(1, [15, 14, 13, 12, 10, 8])
    h.rollResults.push(rollOne)
    await h.store.rollAbilities()
    expect(h.store.abilityRollState.value).toBe('rolled')
    expect(h.store.assignRecommendedAbilities()).toBe(true)
    expect(h.store.draft.value.base_abilities).toEqual(ABILITIES_PAYLOAD)
    expect(h.store.abilityRollState.value).toBe('assigned')
    expect(h.store.setBaseAbility('str', 18)).toBe(true)
    expect(h.store.abilityRollState.value).toBe('adjusted')

    const callsBefore = vi.mocked(h.api.roll).mock.calls.length
    const needsConfirm = await h.store.rollAbilities()
    expect(needsConfirm.status).toBe('needs_confirm')
    expect(vi.mocked(h.api.roll).mock.calls.length).toBe(callsBefore)

    const rollTwo = makeRoll(2, [15, 14, 13, 12, 10, 9])
    h.rollResults.push(rollTwo)
    const confirmed = await h.store.rollAbilities({ confirmReplaceAdjusted: true })
    expect(confirmed.status).toBe('rolled')
    expect(vi.mocked(h.api.roll).mock.calls.length).toBe(callsBefore + 1)
    expect(h.store.draft.value.base_abilities).toMatchObject({ str: 18 })
    expect(h.store.draft.value.ability_roll_history).toEqual([rollOne])
  })

  it('assigns scores, rejects unknown keys and handles missing recommendations', async () => {
    const h = harness()
    await h.store.open()
    expect(() => h.store.assignAbilities({ luck: 10 } as unknown as Partial<Record<AbilityKey, number>>)).toThrow()
    expect(h.store.assignRecommendedAbilities()).toBe(true)
    expect(h.store.draft.value.base_abilities).toEqual(ABILITIES_PAYLOAD)
    expect(h.store.setBaseAbility('str', 16)).toBe(true)
    expect(h.store.setBaseAbility('str', 16)).toBe(false)
    expect(h.store.draft.value.base_abilities).toMatchObject({ str: 16 })
    expect(() => h.store.setBaseAbility('luck' as AbilityKey, 10)).toThrow()

    const noRecommendation: Requirement[] = [{
      id: 'abilities',
      kind: 'abilities',
      title: 'Abilities',
      abilities: { methods: [{ id: 'rolled', automation_level: 'guided' }] },
    }]
    const h2 = harness({ planRequirements: noRecommendation })
    await h2.store.open()
    h2.store.setDraftField('ability_method', 'rolled')
    const revision = h2.store.draftRevision.value
    expect(h2.store.assignRecommendedAbilities()).toBe(false)
    expect(h2.store.draftRevision.value).toBe(revision)
  })

  it('enters manual entry only with six valid scores in a single mutation', async () => {
    const h = harness()
    await h.store.open()
    expect(h.store.enterManualEntry([1, 2, 3, 4, 5, 6])).toBe(false)
    expect(h.store.enterManualEntry([10, 11, 12, 13, 14])).toBe(false)
    expect(h.store.draftRevision.value).toBe(0)
    expect(h.store.enterManualEntry([10, 11, 12, 13, 14, 15])).toBe(true)
    expect(h.store.draftRevision.value).toBe(1)
    expect(h.store.draft.value.ability_method).toBe('rolled')
    expect(h.store.draft.value.ability_roll).toEqual({
      mode: 'manual',
      roll_id: null,
      formula: null,
      rolls: [],
      values: [10, 11, 12, 13, 14, 15],
    })
    expect(h.store.draft.value.base_abilities).toEqual({
      str: 10, dex: 11, con: 12, int: 13, wis: 14, cha: 15,
    })
    expect(h.store.abilityRollState.value).toBe('idle')
  })

  it('abandons a roll record into a manual record and refuses unusable base scores', async () => {
    const h = harness()
    await h.store.open()
    h.store.setDraftField('ability_method', 'rolled')
    const rollOne = makeRoll(1)
    h.rollResults.push(rollOne)
    await h.store.rollAbilities()
    expect(h.store.assignRecommendedAbilities()).toBe(true)
    expect(h.store.setBaseAbility('str', 18)).toBe(true)
    expect(h.store.abilityRollState.value).toBe('adjusted')
    expect(h.store.abandonRollRecord()).toBe(true)
    expect(h.store.draft.value.ability_roll).toEqual({
      mode: 'manual',
      roll_id: null,
      formula: null,
      rolls: [],
      values: [18, 14, 13, 12, 10, 8],
    })
    expect(h.store.draft.value.ability_roll_history).toEqual([rollOne])

    h.store.setDraftField('base_abilities', { str: 10 })
    const revision = h.store.draftRevision.value
    expect(h.store.abandonRollRecord()).toBe(false)
    expect(h.store.draftRevision.value).toBe(revision)
  })
})
