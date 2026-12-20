import { describe, expect, it } from 'vitest'
import {
  cleaveIntent,
  explorationItemPayload,
  itemActivationPayload,
  itemReadyToStage,
  itemSpellKey,
  itemTakesTarget,
  itemTargetsFor,
  lightExtraIntent,
  lightRowsForTab,
  remainingAttacks,
} from '../combatSupport'

describe('combatSupport item & granted-attack helpers', () => {
  it('filters item targets cleanly for ally vs creature', () => {
    const targets = [
      { actor_id: 'player:a', side: 'party' },
      { actor_id: 'enemy:b', side: 'enemy' },
    ]
    expect(itemTakesTarget({ target: 'ally' })).toBe(true)
    expect(itemTakesTarget({ target: 'self' })).toBe(false)
    expect(itemTargetsFor(targets, { target: 'ally' })).toHaveLength(1)
    expect(itemTargetsFor(targets, { target: 'creature' })).toHaveLength(2)
  })

  it('keys item spells by spell@slot_level and validates staging readiness', () => {
    const staff = {
      item_ref: 'item:staff_of_healing',
      target: 'ally',
      spells: [
        { spell: 'spell:cure_wounds', charge_cost: 1, slot_level: 1 },
        { spell: 'spell:cure_wounds', charge_cost: 2, slot_level: 2 },
      ],
    }
    expect(itemSpellKey(staff.spells[1]!)).toBe('spell:cure_wounds@2')
    expect(itemReadyToStage(staff, '', 'spell:cure_wounds@2')).toBe(false)
    expect(itemReadyToStage(staff, 'player:a', '')).toBe(false)
    expect(itemReadyToStage(staff, 'player:a', 'spell:cure_wounds@2')).toBe(true)

    expect(itemActivationPayload({
      type: 'activate_item',
      actorId: 'player:a',
      itemRef: staff.item_ref,
      needsTarget: true,
      targetId: 'player:b',
      spell: 'spell:cure_wounds',
      slotLevel: 2,
    })).toEqual({
      type: 'activate_item',
      actor_id: 'player:a',
      item_ref: 'item:staff_of_healing',
      target_id: 'player:b',
      spell: 'spell:cure_wounds',
      slot_level: 2,
    })
  })

  it('builds exploration item, light extra attack, and cleave intents', () => {
    expect(explorationItemPayload({ item_ref: 'item:potion', name: 'Potion', target: 'ally' }, 'player:a', 'item:potion', 'player:b')).toEqual({
      type: 'exploration.activate_item',
      actor_id: 'player:a',
      item_ref: 'item:potion',
      target_id: 'player:b',
    })

    const lightRow = {
      type: 'light_attack',
      actor_id: 'player:rogue',
      cost: 'bonus_action',
      weapons: [{ weapon_ref: 'weapon:dagger', name: 'Dagger' }],
    }
    expect(lightRowsForTab([lightRow], 'bonus')).toHaveLength(1)
    expect(lightRowsForTab([lightRow], 'action')).toHaveLength(0)
    expect(lightExtraIntent(lightRow, 'enemy:1')).toEqual({
      type: 'attack',
      actor_id: 'player:rogue',
      target_id: 'enemy:1',
      weapon_ref: 'weapon:dagger',
      light_extra_attack: true,
    })

    const cleaveRow = {
      type: 'cleave',
      actor_id: 'player:fighter',
      cleave_from: 'enemy:1',
      weapons: [{ weapon_ref: 'weapon:greataxe', name: 'Greataxe' }],
    }
    expect(cleaveIntent(cleaveRow, 'enemy:2')).toEqual({
      type: 'attack',
      actor_id: 'player:fighter',
      target_id: 'enemy:2',
      weapon_ref: 'weapon:greataxe',
      cleave_from: 'enemy:1',
    })
    expect(remainingAttacks({ economy: { attacks_remaining: 2 } })).toBe(2)
  })
})
