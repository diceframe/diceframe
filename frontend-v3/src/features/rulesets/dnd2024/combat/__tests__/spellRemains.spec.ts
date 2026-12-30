import { describe, expect, it } from 'vitest'
import {
  isAnimatableRemains,
  isReassertSummon,
  remainsCountLimit,
  remainsObjectKind,
} from '../spellPayload'

describe('remains candidate helpers', () => {
it('classifies remains candidates and slot head counts from the projected row', () => {
    const animateSpell = { spell_ref: 'spell:animate_dead', level: 3 }
    const undeadSpell = {
      spell_ref: 'spell:create_undead',
      summon_forms: [{ id: 'ghoul', name: 'Ghoul', remains_kind: 'corpse' }],
    }
    expect(isReassertSummon(
      { kind: 'summon', source_spell_ref: 'spell:animate_dead', owner_actor_id: 'player:u1' },
      animateSpell,
      'player:u1',
    )).toBe(true)
    expect(isReassertSummon(
      { kind: 'summon', source_spell_ref: 'spell:create_undead', owner_actor_id: 'player:u1' },
      animateSpell,
      'player:u1',
    )).toBe(false)
    expect(isReassertSummon(
      { kind: 'summon', source_spell_ref: 'spell:animate_dead', owner_actor_id: 'player:other' },
      animateSpell,
      'player:u1',
    )).toBe(false)
    expect(isReassertSummon({ kind: 'player', owner_actor_id: 'player:u1' }, animateSpell, 'player:u1')).toBe(false)
    expect(isReassertSummon({ kind: 'summon', owner_actor_id: 'player:u1' }, animateSpell, 'player:u1')).toBe(false)
    expect(isReassertSummon(null, animateSpell, 'player:u1')).toBe(false)
    expect(remainsObjectKind({ kind: 'remains.corpse' })).toBe('animate')
    expect(remainsObjectKind({ kind: 'remains.bones' })).toBe('animate')
    expect(remainsObjectKind({ kind: 'remains.other' })).toBe('')
    expect(remainsObjectKind({ kind: 'container.chest' })).toBe('')
    expect(remainsObjectKind(null)).toBe('')
    const corpse = { kind: 'remains.corpse', size: 'medium', attrs: { creature_type: 'humanoid' } }
    const bones = { kind: 'remains.bones', size: 'small', attrs: { creature_type: 'humanoid' } }
    expect(isAnimatableRemains(corpse, animateSpell)).toBe(true)
    expect(isAnimatableRemains(bones, animateSpell)).toBe(true)
    expect(isAnimatableRemains(corpse, undeadSpell)).toBe(true)
    expect(isAnimatableRemains(bones, undeadSpell)).toBe(false)
    expect(isAnimatableRemains({ ...corpse, kind: 'remains.other' }, animateSpell)).toBe(false)
    expect(isAnimatableRemains({ ...corpse, size: 'large' }, animateSpell)).toBe(false)
    expect(isAnimatableRemains({ ...corpse, attrs: { creature_type: 'beast' } }, animateSpell)).toBe(false)
    expect(isAnimatableRemains(corpse, null)).toBe(false)

    const spell = {
      spell_ref: 'spell:animate_dead',
      level: 3,
      summon_counts: {
        animate: { base: 1, per_slot: 2 },
        reassert: { base: 4, per_slot: 2 },
      },
    }
    expect(remainsCountLimit(spell, 'animate', 3)).toBe(1)
    expect(remainsCountLimit(spell, 'animate', 4)).toBe(3)
    expect(remainsCountLimit(spell, 'reassert', 3)).toBe(4)
    expect(remainsCountLimit(spell, 'reassert', 2)).toBe(4)
    expect(remainsCountLimit({ spell_ref: 'x' }, 'animate', 5)).toBe(0)
  })

})
