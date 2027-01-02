import { describe, expect, it } from 'vitest'
import {
  B04_TURN_INTENT_TYPES,
  canControlCurrentTurn,
  extractTurnControl,
  filterDockActions,
  isEnemyTurnActor,
  receiptDamageTotal,
  receiptLabelKey,
  resolveIsOwnTurn,
  sequenceProgressOf,
  withTurnFences,
} from '../turnControlBridge'

const ENEMY = 'enemy:goblin-1'
const HERO = 'player:p1'

function controlledTc(overrides: Record<string, unknown> = {}) {
  return {
    actor_ref: ENEMY,
    decision_session_id: 'sess-1',
    combat_revision: 7,
    controller_epoch: 3,
    controller_mode: 'human',
    can_control: true,
    outcome_receipt: null,
    latest_receipt: null,
    ...overrides,
  }
}

const BASE_INPUT = {
  isGm: true,
  actorId: 'player:gm',
  currentActorId: ENEMY,
  currentActor: { kind: 'enemy', side: 'enemy' },
  actions: [] as Array<{ type: string; actor_id?: string }>,
}

describe('turnControlBridge', () => {
  it('extracts turn_control only when declared on the gameplay view', () => {
    expect(extractTurnControl({})).toBeUndefined()
    expect(extractTurnControl(null)).toBeUndefined()
    const bad = extractTurnControl({ turn_control: 'nope' })
    expect(bad).toBeNull()
    const tc = extractTurnControl({ turn_control: controlledTc() })
    expect(tc?.decision_session_id).toBe('sess-1')
    expect(tc?.combat_revision).toBe(7)
  })

  it('detects enemy turn actors from id, kind or side', () => {
    expect(isEnemyTurnActor(ENEMY, { kind: 'enemy' })).toBe(true)
    expect(isEnemyTurnActor('monster-1', { kind: 'enemy', side: 'enemy' })).toBe(true)
    expect(isEnemyTurnActor('monster-2', { kind: 'npc', side: 'enemy' })).toBe(true)
    expect(isEnemyTurnActor(HERO, { kind: 'player', side: 'party' })).toBe(false)
    expect(isEnemyTurnActor('player:gm', { kind: 'player' })).toBe(false)
  })

  it('requires both server can_control and a live decision session for current actor', () => {
    expect(canControlCurrentTurn(controlledTc(), ENEMY)).toBe(true)
    expect(canControlCurrentTurn(controlledTc({ can_control: false }), ENEMY)).toBe(false)
    expect(canControlCurrentTurn(controlledTc({ decision_session_id: '' }), ENEMY)).toBe(false)
    expect(canControlCurrentTurn(controlledTc({ decision_session_id: null }), ENEMY)).toBe(false)
    expect(canControlCurrentTurn(controlledTc({ actor_ref: 'enemy:other' }), ENEMY)).toBe(false)
    expect(canControlCurrentTurn(null, ENEMY)).toBe(false)
  })

  it('resolves isOwnTurn from server can_control instead of broad isGm', () => {
    expect(resolveIsOwnTurn({
      ...BASE_INPUT,
      turnControl: controlledTc({ can_control: false, decision_session_id: null }),
    })).toBe(false)
    expect(resolveIsOwnTurn({
      ...BASE_INPUT,
      isGm: false,
      turnControl: controlledTc(),
    })).toBe(false)
    expect(resolveIsOwnTurn({
      ...BASE_INPUT,
      turnControl: controlledTc(),
    })).toBe(true)
    // Legacy payload without turn_control still uses actor-scoped fallback, never bare isGm.
    expect(resolveIsOwnTurn({
      ...BASE_INPUT,
      actions: [{ type: 'spellcasting', actor_id: ENEMY }],
    })).toBe(true)
    expect(resolveIsOwnTurn({
      ...BASE_INPUT,
      actions: [{ type: 'attack', actor_id: 'enemy:someone-else' }],
    })).toBe(false)
  })

  it('keeps PC turns own for the owning player and never auto-controlled by bare isGm', () => {
    expect(resolveIsOwnTurn({
      ...BASE_INPUT,
      currentActorId: 'player:gm',
      turnControl: controlledTc({ can_control: false, actor_ref: null }),
    })).toBe(true)
    expect(resolveIsOwnTurn({
      ...BASE_INPUT,
      currentActorId: HERO,
      currentActor: { kind: 'player', side: 'party' },
      turnControl: controlledTc({ can_control: false, actor_ref: null }),
    })).toBe(false)
    expect(resolveIsOwnTurn({
      ...BASE_INPUT,
      isGm: false,
      actorId: 'p1',
      currentActorId: HERO,
      currentActor: { kind: 'player', side: 'party' },
      turnControl: null,
    })).toBe(true)
  })

  it('filters dock actions to the B04 turn catalog only on a controlled enemy turn', () => {
    const actions = [
      { type: 'attack', actor_id: ENEMY },
      { type: 'move', actor_id: ENEMY },
      { type: 'dodge', actor_id: ENEMY },
      { type: 'end_turn', actor_id: ENEMY },
      { type: 'spellcasting', actor_id: ENEMY },
      { type: 'cast_spell', actor_id: ENEMY },
      { type: 'class_capability', actor_id: ENEMY },
      { type: 'combat.end' },
    ]
    const controlled = filterDockActions(actions, {
      currentActorId: ENEMY, isEnemyTurn: true, canControl: true,
    })
    expect(controlled.map(a => a.type).sort()).toEqual(['attack', 'dodge', 'end_turn', 'move', 'spellcasting'].sort())

    const uncontrolled = filterDockActions(actions, {
      currentActorId: ENEMY, isEnemyTurn: true, canControl: false,
    })
    expect(uncontrolled.map(a => a.type)).toEqual(['combat.end'])

    const pcTurn = filterDockActions(actions, {
      currentActorId: HERO, isEnemyTurn: false, canControl: false,
    })
    expect(pcTurn).toBe(actions)
  })

  it('attaches session fences only to B04 turn intents on a controllable turn', () => {
    const tc = controlledTc()
    const attack = withTurnFences({ type: 'attack', target_id: HERO, weapon_ref: 'w1' }, tc, ENEMY)
    expect(attack).toMatchObject({
      type: 'attack', actor_id: ENEMY, target_id: HERO, weapon_ref: 'w1',
      session_id: 'sess-1', combat_revision: 7, controller_epoch: 3,
    })
    for (const type of ['combat.end', 'gm_condition', 'decision.resolve', 'legendary_action', 'cast_spell']) {
      const out = withTurnFences({ type, actor_id: ENEMY }, tc, ENEMY)
      expect(out).not.toHaveProperty('session_id')
      expect(out).not.toHaveProperty('combat_revision')
    }
    expect(withTurnFences({ type: 'move', actor_id: ENEMY }, controlledTc({ can_control: false }), ENEMY))
      .not.toHaveProperty('session_id')
    expect(withTurnFences({ type: 'move' }, undefined, ENEMY)).toEqual({ type: 'move' })

    const cast = withTurnFences({
      type: 'spellcasting', actor_id: ENEMY, action_id: 'spellcasting',
      spell_ref: 'spell:fireball', area_origin: { x: 7.5, y: 2.5 },
    }, tc, ENEMY)
    expect(cast).toMatchObject({
      type: 'spellcasting', actor_id: ENEMY, action_id: 'spellcasting',
      spell_ref: 'spell:fireball', area_origin: { x: 7.5, y: 2.5 },
      session_id: 'sess-1', combat_revision: 7, controller_epoch: 3,
    })
    expect(typeof cast.idempotency_key).toBe('string')
    expect((cast.idempotency_key as string).length).toBeGreaterThan(0)
  })

  it('summarizes real B03 outcome receipt fields without raw JSON', () => {
    const receipt = {
      receipt_ref: 'batch-1',
      intent_type: 'attack',
      checks: [{ natural: 15, total: 20, success: true }],
      damage: [{ amount: 5, damage_type: 'slashing' }, { amount: 3, damage_type: 'fire' }],
      positions: [],
    }
    expect(receiptDamageTotal(receipt)).toBe(8)
    expect(receiptDamageTotal(null)).toBe(0)
    expect(receiptDamageTotal({ damage: 'bad' })).toBe(0)
    expect(receiptLabelKey('attack')).toBe('turnControlAttack')
    expect(receiptLabelKey('move')).toBe('combatMoveBtn')
    expect(receiptLabelKey('end_turn')).toBe('combatEndTurn')
    expect(receiptLabelKey('unknown_thing')).toBe('turnControlIntentGeneric')
    expect(receiptLabelKey('multiattack')).toBe('turnControlMultiattack')
  })

  it('narrows the controlled dock to the active multiattack continuation step', () => {
    expect(B04_TURN_INTENT_TYPES).toContain('multiattack')
    const progress = {
      sequence_id: 'seq_s', actor_id: ENEMY, action_id: 'multiattack-0',
      total_steps: 2, completed_step_ids: ['seq_s:0'],
      current_step: { step_index: 1, step_id: 'seq_s:1', attack_id: 'spear', kind: 'attack' },
      remaining_steps: [{ step_index: 1, step_id: 'seq_s:1', attack_id: 'spear', kind: 'attack' }],
    }
    const tc = controlledTc({ sequence_progress: progress })
    expect(sequenceProgressOf(tc)?.sequence_id).toBe('seq_s')
    expect(sequenceProgressOf(controlledTc())).toBeNull()
    const actions = [
      { type: 'multiattack', actor_id: ENEMY, action_id: 'multiattack-0' },
      {
        type: 'attack', actor_id: ENEMY,
        weapons: [{ id: 'spear', name: 'Spear' }, { id: 'shortbow', name: 'Shortbow' }],
        targets: [
          { actor_id: 'player:gm', name: 'Game Master', hp: 0, is_dead: true },
          { actor_id: HERO, name: 'Hero', hp: 12 },
        ],
      },
      { type: 'end_turn', actor_id: ENEMY },
    ]
    const filtered = filterDockActions(actions, {
      currentActorId: ENEMY, isEnemyTurn: true, canControl: true,
      turnControlDeclared: true, turnControl: tc,
    })
    expect(filtered.map(a => a.type)).toEqual(['attack', 'end_turn'])
    const attack = filtered[0] as unknown as {
      weapons: Array<{ id?: string }>; targets: Array<{ actor_id?: string }>
    }
    expect(attack.weapons.map(w => w.id)).toEqual(['spear'])
    expect(attack.targets.map(tg => tg.actor_id)).toEqual([HERO])
    // Without an open sequence the same catalog keeps multiatack and every option.
    const plain = filterDockActions(actions, {
      currentActorId: ENEMY, isEnemyTurn: true, canControl: true,
      turnControlDeclared: true, turnControl: controlledTc(),
    })
    expect(plain.map(a => a.type)).toEqual(['multiattack', 'attack', 'end_turn'])
  })

  it('stamps continuation sequence fences and fences step-mode multiattack', () => {
    const tc = controlledTc({
      sequence_progress: {
        sequence_id: 'seq_s', actor_id: ENEMY, action_id: 'multiattack-0',
        total_steps: 2, completed_step_ids: ['seq_s:0'],
        current_step: { step_index: 1, step_id: 'seq_s:1', attack_id: 'spear', kind: 'attack' },
        remaining_steps: [{ step_index: 1, step_id: 'seq_s:1', attack_id: 'spear', kind: 'attack' }],
      },
    })
    const step = withTurnFences(
      { type: 'attack', actor_id: ENEMY, target_id: HERO, attack_id: 'spear' }, tc, ENEMY,
    )
    expect(step).toMatchObject({
      type: 'attack', actor_id: ENEMY, target_id: HERO, attack_id: 'spear',
      sequence_id: 'seq_s', step_id: 'seq_s:1', action_id: 'multiattack-0',
      session_id: 'sess-1', combat_revision: 7, controller_epoch: 3,
    })
    const replay = withTurnFences({
      type: 'attack', actor_id: ENEMY, target_id: HERO, attack_id: 'spear',
      sequence_id: 'seq_s', step_id: 'seq_s:1', action_id: 'multiattack-0',
    }, tc, ENEMY)
    expect(replay).toMatchObject({
      sequence_id: 'seq_s', step_id: 'seq_s:1', action_id: 'multiattack-0',
    })
    const fencedMulti = withTurnFences({
      type: 'multiattack', actor_id: ENEMY, action_id: 'multiattack-0',
      target_id: HERO, sequence_mode: 'step',
    }, controlledTc(), ENEMY)
    expect(fencedMulti).toMatchObject({
      type: 'multiattack', sequence_mode: 'step',
      session_id: 'sess-1', combat_revision: 7, controller_epoch: 3,
    })
  })
})
