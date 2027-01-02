import { describe, expect, it } from 'vitest'
import {
  actorTemplateRef,
  encounterResolution,
  hasStatBlockText,
  liveActorValues,
  statBlockFor,
} from '../combatActorContext'

describe('combat actor context', () => {
  it('binds template ref only from explicit identity and never by display name', () => {
    const enemies = [
      { id: 'keeper-1', name: 'Keeper', ref: 'npc:keeper_marrow' },
      { id: 'specter-1', name: 'Specter', profile_id: 'monster:specter' },
      { id: 'plain-1', name: 'Keeper' },
    ]
    expect(actorTemplateRef('enemy:keeper-1', enemies)).toBe('npc:keeper_marrow')
    expect(actorTemplateRef('enemy:specter-1', enemies)).toBe('monster:specter')
    expect(actorTemplateRef('enemy:plain-1', enemies)).toBe('')
    expect(actorTemplateRef('enemy:missing', enemies)).toBe('')
    expect(actorTemplateRef('player:u1', enemies)).toBe('')
  })

  it('reads GM stat block text and keeps live actor values authoritative', () => {
    const blocks = { 'enemy:keeper-1': { traits: ['Parry'], attacks: ['Staff +4'], actions: ['Multiattack'], reactions: [] } }
    const stat = statBlockFor(blocks, 'enemy:keeper-1')
    expect(hasStatBlockText(stat)).toBe(true)
    expect(stat.attacks).toEqual(['Staff +4'])
    expect(hasStatBlockText(statBlockFor(blocks, 'enemy:none'))).toBe(false)
    expect(statBlockFor(null, 'enemy:keeper-1')).toEqual({ traits: [], attacks: [], actions: [], reactions: [] })
    expect(liveActorValues({ hp: 9, max_hp: 30, armor_class: 14, conditions: ['covered'] }))
      .toEqual({ hp: 9, max_hp: 30, armor_class: 14, conditions: ['covered'] })
    expect(liveActorValues(null)).toEqual({ hp: '?', max_hp: '?', armor_class: undefined, conditions: [] })
  })

  it('projects encounter resolution from the bound graph projection without combat state', () => {
    const projection = {
      nodes: [{
        id: 'lighthouse_duel', name: 'Lighthouse Duel',
        gm_notes: 'Keeper uses the lantern as cover.',
        description: 'A fight in the tower.',
        source_refs: ['source_block:keeper_truth'],
        on_complete: [{ type: 'world_op' }, { type: 'currency_reward' }],
        on_close: [{ type: 'world_op' }],
      }],
    }
    expect(encounterResolution(projection, 'lighthouse_duel')).toEqual({
      node_id: 'lighthouse_duel', name: 'Lighthouse Duel',
      gm_notes: 'Keeper uses the lantern as cover.', description: 'A fight in the tower.',
      source_refs: ['source_block:keeper_truth'],
      resolution_types: ['world_op', 'currency_reward', 'world_op'],
    })
    expect(encounterResolution(projection, 'unknown')).toBeNull()
    expect(encounterResolution(null, 'lighthouse_duel')).toBeNull()
  })
})
