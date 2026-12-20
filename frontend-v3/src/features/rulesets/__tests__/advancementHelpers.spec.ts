import { describe, expect, it } from 'vitest'
import {
  buildFeatureChoicesPayload,
  characterLevelOf,
  computeSpellLimit,
  resolveAbilityProfile,
  seedSpellChoices,
  unavailableReasonKey,
} from '../advancementHelpers'

describe('advancementHelpers', () => {
  it('extracts level and seeds spellbook baseline from canonical character', () => {
    const char = {
      ruleset_character: {
        level: 3,
        spellcasting: {
          class: {
            cantrip_refs: ['spell:fire_bolt'],
            prepared_spell_refs: ['spell:shield'],
            spellbook_refs: ['spell:shield', 'spell:magic_missile', 'spell:detect_magic'],
          },
        },
      },
    }
    expect(characterLevelOf(char)).toBe(3)
    const seeded = seedSpellChoices(char)
    expect(seeded?.spellbookBaseline).toBe(3)
    expect(seeded?.prepared_spell_refs).toEqual(['spell:shield'])
  })

  it('uses selected feat ability_increase profile over generic ASI slot', () => {
    const reqs = [
      { id: 'ability_score_increases', total: 2, allowed: 'any', pattern: '2_or_1_1' },
      {
        id: 'feat_ref',
        options: [
          {
            value: 'feat:grappler',
            ability_increase: { points: 1, allowed: ['str', 'dex'], pattern: '1' },
          },
        ],
      },
    ]
    expect(resolveAbilityProfile(reqs, {})?.total).toBe(2)
    const withFeat = resolveAbilityProfile(reqs, { feat_ref: 'feat:grappler' })
    expect(withFeat?.total).toBe(1)
    expect(withFeat?.allowed).toEqual(['str', 'dex'])
  })

  it('computes fixed-baseline spellbook limits and feature choice payloads with object bindings', () => {
    const spec = { cantrip_count: 3, prepared_spell_count: 6, spellbook_minimum: 6, spellbook_additions: 2 }
    expect(computeSpellLimit(spec, 'spellbook_refs', 8)).toBe(10)
    expect(computeSpellLimit(spec, 'prepared_spell_refs', 8)).toBe(6)

    const payload = buildFeatureChoicesPayload(
      [{ id: 'invocations', owner: 'class', feature_id: 'eldritch_invocations', choice_id: 'pick' }],
      {
        invocations: [
          { ref: 'inv:agonizing_blast', object_ref: 'spell:eldritch_blast' },
          { ref: 'inv:pact_of_the_tome' },
        ],
      },
    )
    expect(payload).toEqual([
      {
        owner: 'class',
        feature_id: 'eldritch_invocations',
        choice_id: 'pick',
        selected_refs: [
          { ref: 'inv:agonizing_blast', object_ref: 'spell:eldritch_blast' },
          'inv:pact_of_the_tome',
        ],
      },
    ])

    expect(unavailableReasonKey(['already_bound'])).toBe('advReasonAlreadyBound')
    expect(unavailableReasonKey(['unknown_code'])).toBe('advReasonPrereqNotMet')
  })
})
