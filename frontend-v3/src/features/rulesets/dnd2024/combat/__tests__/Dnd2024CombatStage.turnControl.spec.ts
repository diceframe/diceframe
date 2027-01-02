import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent } from 'vue'
import Dnd2024CombatStage from '../Dnd2024CombatStage.vue'
import CombatActionDock from '../CombatActionDock.vue'
import CombatMoveDock from '../CombatMoveDock.vue'
import CombatTurnControlPanel from '../CombatTurnControlPanel.vue'

const submitTurnControlMock = vi.fn()

vi.mock('@/api/modules/rulesetGameplay', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/modules/rulesetGameplay')>()
  return {
    ...original,
    rulesetGameplayApi: {
      ...original.rulesetGameplayApi,
      submitTurnControl: (...args: unknown[]) => submitTurnControlMock(...args),
    },
  }
})

const HERO = 'player:hero-1'
const ENEMY = 'enemy:goblin-1'
const ENEMY_2 = 'enemy:goblin-2'
const ACTORS = [
  { actor_id: HERO, name: 'Arden', kind: 'player', side: 'party', hp: 20, max_hp: 20 },
  { actor_id: ENEMY, name: 'Goblin 1', kind: 'enemy', side: 'enemy', hp: 12, max_hp: 12, coord: { x: 1, y: 1 } },
  { actor_id: ENEMY_2, name: 'Goblin 2', kind: 'enemy', side: 'enemy', hp: 12, max_hp: 12, coord: { x: 3, y: 3 } },
]

const GridBoardStub = defineComponent({
  name: 'GridBoardStub',
  props: {
    canMove: { type: Boolean, default: false },
    reachable: { type: Set, default: () => new Set() },
    placement: { type: Object, default: null },
  },
  emits: ['choose-cell', 'select-token'],
  template: '<div data-testid="grid-board-stub" />',
})

function baseActions() {
  return [
    { type: 'attack', actor_id: ENEMY, targets: [ACTORS[0]], weapons: [{ weapon_ref: 'w_shortsword', name: 'Shortsword', reach_ft: 5, range_normal: 5, damage: '1d6' }] },
    { type: 'move', actor_id: ENEMY, movement_remaining: 30 },
    { type: 'dodge', actor_id: ENEMY },
    { type: 'end_turn', actor_id: ENEMY },
    { type: 'spellcasting', actor_id: ENEMY },
  ]
}

function receipt(overrides: Record<string, unknown> = {}) {
  return {
    receipt_ref: 'batch-1',
    batch_id: 'batch-1',
    ledger_confirmed: true,
    intent_type: 'attack',
    actor_id: ENEMY,
    segment: { type: 'attack', actor_id: ENEMY, target_ids: [HERO] },
    revision: 11,
    checks: [{ kind: 'attack', actor_id: ENEMY, target_id: HERO, natural: 14, modifier: 5, total: 19, target_number: 15, success: true }],
    damage: [{ amount: 8, damage_type: 'slashing', target_id: HERO }],
    healing: 0,
    positions: [],
    ...overrides,
  }
}

function turnControl(overrides: Record<string, unknown> = {}) {
  return {
    actor_ref: ENEMY,
    decision_session_id: 'sess-1',
    combat_revision: 11,
    controller_epoch: 2,
    controller_mode: 'human',
    can_control: true,
    session_state: 'awaiting_human',
    configured: true,
    outcome_receipt: receipt(),
    latest_receipt: receipt(),
    legal_choice_types: ['attack', 'dodge', 'end_turn', 'move'],
    ...overrides,
  }
}

function gameplayRes(options: {
  version?: number
  currentActorId?: string
  initiative?: string[]
  turnControl?: Record<string, unknown> | null
  includeTurnControl?: boolean
  actions?: Array<Record<string, unknown>>
} = {}) {
  const currentActorId = options.currentActorId ?? ENEMY
  const tc = options.turnControl === null
    ? null
    : (options.turnControl ?? turnControl())
  const gameplay: Record<string, unknown> = {
    state_version: options.version ?? 11,
    combat: {
      status: 'active',
      position_mode: 'grid',
      round: 2,
      current_actor_id: currentActorId,
      board: { width: 8, height: 8, cell_size: 5 },
      actors: ACTORS,
      initiative: options.initiative ?? [ENEMY, HERO],
      economy: { action: true, bonus_action: true, reaction: true, movement: 30 },
      reachable: { cells: { '2,1': 5, '2,2': 10 } },
    },
    available_actions: options.actions ?? baseActions(),
    recent_combat_events: [],
  }
  if (options.includeTurnControl !== false) gameplay.turn_control = tc
  return {
    ok: true,
    version: options.version ?? 11,
    gameplay,
    combat: gameplay.combat,
    available_actions: gameplay.available_actions,
  }
}

function mountStage(res: ReturnType<typeof gameplayRes>, overrides: Record<string, unknown> = {}) {
  return mount(Dnd2024CombatStage, {
    props: {
      gameKey: 'camp/game-1',
      actorId: 'player:gm',
      isGm: true,
      gameplayRes: res as never,
      ...overrides,
    },
    global: {
      plugins: [createPinia()],
      stubs: {
        GridCombatBoard: GridBoardStub,
        CombatTheaterArena: true,
        CombatInitiativeStrip: true,
        CombatTargetContextCard: true,
        CombatDecisionBanner: true,
        CombatAdjudicationsPanel: true,
        CombatRecentEvents: true,
      },
    },
  })
}

describe('Dnd2024CombatStage B04 GM manual control', () => {
  beforeEach(() => {
    submitTurnControlMock.mockReset()
  })

  it('hides enemy control authority from GM until takeover and applies takeover response immediately', async () => {
    const controlledRes = gameplayRes({ version: 12 })
    submitTurnControlMock.mockResolvedValueOnce(controlledRes)
    const wrapper = mountStage(gameplayRes({
      version: 11,
      turnControl: turnControl({ can_control: false, decision_session_id: null, controller_mode: 'rules_auto' }),
    }))
    await flushPromises()

    expect(wrapper.findComponent(CombatTurnControlPanel).exists()).toBe(true)
    const board = wrapper.findComponent(GridBoardStub)
    expect(board.props('canMove')).toBe(false)
    // Enemy attack/dodge buttons are not offered while rules_auto still owns the turn.
    expect(wrapper.findComponent(CombatActionDock).props('actions').map((a: { type: string }) => a.type))
      .not.toContain('attack')
    // Clicking a reachable cell cannot select or stage a move without can_control.
    board.vm.$emit('choose-cell', { x: 2, y: 2 })
    await flushPromises()
    expect(wrapper.emitted('submit')).toBeUndefined()

    await wrapper.find('[data-testid="turn-control-takeover"]').trigger('click')
    await flushPromises()
    expect(submitTurnControlMock).toHaveBeenCalledWith('camp/game-1', { action: 'takeover', actor_ref: ENEMY })
    expect(board.props('canMove')).toBe(true)
    expect(wrapper.find('[data-testid="turn-control-restore-turn"]').exists()).toBe(true)
  })

  it('lets GM move via map cell selection, attack/dodge/end_turn via normal intents with session fences', async () => {
    const wrapper = mountStage(gameplayRes())
    await flushPromises()

    const board = wrapper.findComponent(GridBoardStub)
    expect(board.props('canMove')).toBe(true)
    board.vm.$emit('choose-cell', { x: 2, y: 1 })
    await flushPromises()

    const dock = wrapper.findComponent(CombatActionDock)
    dock.vm.$emit('update:tab', 'move')
    await flushPromises()
    const moveDock = wrapper.findComponent(CombatMoveDock)
    expect(moveDock.exists()).toBe(true)
    await moveDock.find('button').trigger('click')
    await flushPromises()

    dock.vm.$emit('stage', { type: 'dodge', actor_id: ENEMY })
    dock.vm.$emit('stage', { type: 'attack', actor_id: ENEMY, target_id: HERO, attack_id: 'longsword' })
    dock.vm.$emit('stage', { type: 'end_turn', actor_id: ENEMY })
    await flushPromises()

    const submitted = (wrapper.emitted('submit') || []).map(call => call[0] as Record<string, unknown>)
    expect(submitted.map(p => p.type)).toEqual(['move', 'dodge', 'attack', 'end_turn'])
    for (const payload of submitted) {
      expect(payload).toMatchObject({
        actor_id: ENEMY,
        session_id: 'sess-1',
        combat_revision: 11,
        controller_epoch: 2,
      })
    }
    expect(submitted[0].target_cell).toEqual({ x: 2, y: 1 })
    expect(submitted[2].target_id).toBe(HERO)
    // C01: manual enemy spellcasting is a controlled turn-catalog action.
    expect(dock.props('actions').map((a: { type: string }) => a.type)).toContain('spellcasting')
  })

  it('stages manual enemy spellcasting from the existing spellcasting pane with session fences', async () => {
    const spellcastingAction = {
      type: 'spellcasting',
      actor_id: ENEMY,
      action_id: 'spellcasting',
      label: 'Spellcasting',
      save_dc: 13,
      targets: [ACTORS[0], ACTORS[2]],
      spells: [{
        spell_ref: 'spell:fireball',
        spell_id: 'fireball',
        name: 'Fireball',
        level: 3,
        slot_level: 3,
        available: true,
        blocked_reason: '',
        mode: 'area',
        target_side: 'enemy',
        target_count: 1,
        repeat_targets: false,
        shape: 'sphere',
        origin_mode: 'center',
        size_ft: 20,
        range: 150,
        area_anchor: 'target',
        area_aim: 'point',
        chosen_subject: false,
      }],
    }
    const wrapper = mountStage(gameplayRes({
      actions: [...baseActions().filter(a => a.type !== 'spellcasting'), spellcastingAction],
    }))
    await flushPromises()
    const dock = wrapper.findComponent(CombatActionDock)
    expect(dock.props('actions').map((a: { type: string }) => a.type)).toContain('spellcasting')

    dock.vm.$emit('update:tab', 'enemy_spellcasting')
    await flushPromises()
    const pane = wrapper.find('[data-testid="enemy-spellcasting-pane"]')
    expect(pane.exists()).toBe(true)
    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    await flushPromises()

    const submitted = (wrapper.emitted('submit') || []).map(call => call[0] as Record<string, unknown>)
    const cast = submitted.find(payload => payload.type === 'spellcasting')
    expect(cast).toBeTruthy()
    expect(cast).toMatchObject({
      type: 'spellcasting',
      actor_id: ENEMY,
      action_id: 'spellcasting',
      spell_ref: 'spell:fireball',
      session_id: 'sess-1',
      combat_revision: 11,
      controller_epoch: 2,
    })
    expect(Array.isArray(cast?.target_ids)).toBe(true)
  })

  it('sends restore_for_turn and restore_persistent to the B02 endpoint with current actor_ref', async () => {
    submitTurnControlMock
      .mockResolvedValueOnce(gameplayRes({ version: 12, turnControl: turnControl({ can_control: false, decision_session_id: null }) }))
      .mockResolvedValueOnce(gameplayRes({ version: 13 }))
    const wrapper = mountStage(gameplayRes({ version: 11 }))
    await flushPromises()

    await wrapper.find('[data-testid="turn-control-restore-turn"]').trigger('click')
    await flushPromises()
    expect(submitTurnControlMock).toHaveBeenNthCalledWith(1, 'camp/game-1', {
      action: 'restore_for_turn', actor_ref: ENEMY,
    })
    // Uncontrolled override applies immediately even before parent SSE refresh.
    expect(wrapper.find('[data-testid="turn-control-takeover"]').exists()).toBe(true)
    expect(wrapper.findComponent(GridBoardStub).props('canMove')).toBe(false)

    // Re-takeover locally to test persistent restore too.
    submitTurnControlMock.mockResolvedValueOnce(gameplayRes({ version: 14 }))
    await wrapper.find('[data-testid="turn-control-takeover"]').trigger('click')
    await flushPromises()
    submitTurnControlMock.mockResolvedValueOnce(gameplayRes({ version: 15, turnControl: turnControl({ can_control: false }) }))
    await wrapper.find('[data-testid="turn-control-restore-persistent"]').trigger('click')
    await flushPromises()
    expect(submitTurnControlMock).toHaveBeenLastCalledWith('camp/game-1', {
      action: 'restore_persistent', actor_ref: ENEMY,
    })
  })

  it('renders B03 outcome receipts inline and updates continuously without dialogs', async () => {
    const wrapper = mountStage(gameplayRes())
    await flushPromises()
    const box = wrapper.find('[data-testid="combat-turn-receipt"]')
    expect(box.exists()).toBe(true)
    expect(box.text()).toContain('8')
    expect(box.text()).not.toContain('batch-1')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)

    await wrapper.setProps({
      gameplayRes: gameplayRes({
        version: 12,
        turnControl: turnControl({
          decision_session_id: 'sess-2',
          combat_revision: 12,
          latest_receipt: receipt({
            receipt_ref: 'batch-2', intent_type: 'move',
            checks: [], damage: [], positions: [{ actor_id: ENEMY, from: { x: 1, y: 1 }, to: { x: 2, y: 1 } }],
          }),
        }),
      }) as never,
    })
    await flushPromises()
    const boxes = wrapper.findAll('[data-testid="combat-turn-receipt"]')
    expect(boxes.length).toBe(1)
    expect(boxes[0].text()).not.toContain('batch-2')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.findComponent(CombatTurnControlPanel).exists()).toBe(true)
  })

  it('never renders control panel or receipt to players or spectators and blocks board movement', async () => {
    for (const actorId of ['player:hero-1', 'spectator-7']) {
      const wrapper = mountStage(gameplayRes({
        turnControl: turnControl({
          can_control: false, decision_session_id: null, outcome_receipt: null, latest_receipt: null,
        }),
      }), { isGm: false, actorId })
      await flushPromises()
      expect(wrapper.findComponent(CombatTurnControlPanel).exists()).toBe(false)
      expect(wrapper.find('[data-testid="combat-turn-receipt"]').exists()).toBe(false)
      expect(wrapper.findComponent(GridBoardStub).props('canMove')).toBe(false)
      wrapper.findComponent(GridBoardStub).vm.$emit('choose-cell', { x: 2, y: 1 })
      await flushPromises()
      expect(wrapper.emitted('submit')).toBeUndefined()
    }
  })

  it('handles both initiative orders and switches sessions on turn handoff', async () => {
    // Order A: enemy -> hero. GM must NOT retain control on hero's turn despite isGm.
    const orderA = mountStage(gameplayRes({ initiative: [ENEMY, HERO], currentActorId: ENEMY }))
    await flushPromises()
    expect(orderA.findComponent(GridBoardStub).props('canMove')).toBe(true)
    await orderA.setProps({
      gameplayRes: gameplayRes({
        version: 12,
        initiative: [ENEMY, HERO],
        currentActorId: HERO,
        turnControl: turnControl({ can_control: false, actor_ref: null, decision_session_id: null, outcome_receipt: null, latest_receipt: null }),
      }) as never,
    })
    await flushPromises()
    expect(orderA.findComponent(GridBoardStub).props('canMove')).toBe(false)
    expect(orderA.findComponent(CombatTurnControlPanel).exists()).toBe(false)

    // Order B: hero -> enemy. GM starts locked out, gains control with the new session on handoff.
    const orderB = mountStage(gameplayRes({
      initiative: [HERO, ENEMY],
      currentActorId: HERO,
      turnControl: turnControl({ can_control: false, actor_ref: null, decision_session_id: null, outcome_receipt: null, latest_receipt: null }),
    }))
    await flushPromises()
    expect(orderB.findComponent(GridBoardStub).props('canMove')).toBe(false)
    expect(orderB.findComponent(CombatTurnControlPanel).exists()).toBe(false)
    await orderB.setProps({
      gameplayRes: gameplayRes({
        version: 13,
        initiative: [HERO, ENEMY],
        currentActorId: ENEMY,
        turnControl: turnControl({ decision_session_id: 'sess-after-handoff', combat_revision: 13 }),
      }) as never,
    })
    await flushPromises()
    expect(orderB.findComponent(GridBoardStub).props('canMove')).toBe(true)
    orderB.findComponent(CombatActionDock).vm.$emit('stage', { type: 'dodge', actor_id: ENEMY })
    await flushPromises()
    const last = (orderB.emitted('submit') || []).at(-1)?.[0] as Record<string, unknown>
    expect(last.session_id).toBe('sess-after-handoff')
    expect(last.combat_revision).toBe(13)
  })

  it('keeps legacy non-turn GM tools without session fences and supports legacy payload fallback', async () => {
    const legacy = gameplayRes({ includeTurnControl: false })
    const wrapper = mountStage(legacy)
    await flushPromises()
    // Legacy fixture without turn_control still allows dock actions for current actor.
    expect(wrapper.findComponent(GridBoardStub).props('canMove')).toBe(true)
    wrapper.findComponent(CombatActionDock).vm.$emit('stage', { type: 'dodge', actor_id: ENEMY })
    await flushPromises()
    const payload = (wrapper.emitted('submit') || [])[0]?.[0] as Record<string, unknown>
    expect(payload).toMatchObject({ type: 'dodge' })
    expect(payload).not.toHaveProperty('session_id')
  })

  it('projects multiattack sequence progress and stages the narrowed continuation step', async () => {
    const progress = {
      sequence_id: 'seq_s', actor_id: ENEMY, action_id: 'multiattack-0',
      total_steps: 2, completed_step_ids: ['seq_s:0'],
      current_step: { step_index: 1, step_id: 'seq_s:1', attack_id: 'spear', kind: 'attack' },
      remaining_steps: [{ step_index: 1, step_id: 'seq_s:1', attack_id: 'spear', kind: 'attack' }],
      receipt_refs: ['batch-1'], last_receipt_ref: 'batch-1',
    }
    const baseAttack = baseActions()[0]
    const wrapper = mountStage(gameplayRes({
      actions: [
        { type: 'multiattack', actor_id: ENEMY, action_id: 'multiattack-0', label: 'Multiattack', targets: [ACTORS[0]] },
        {
          ...baseAttack,
          weapons: [
            { id: 'spear', name: 'Spear', range: 5, damage: '1d6' },
            { id: 'shortbow', name: 'Shortbow', range: 80, damage: '1d6' },
          ],
          targets: [ACTORS[0], { actor_id: 'player:downed', name: 'Downed', hp: 0, max_hp: 10, is_dead: true }],
        },
        ...baseActions().slice(1),
      ],
      turnControl: turnControl({ sequence_progress: progress }),
    }))
    await flushPromises()

    const dock = wrapper.findComponent(CombatActionDock)
    const dockTypes = dock.props('actions').map((a: { type: string }) => a.type)
    expect(dockTypes).not.toContain('multiattack')
    const attackRow = dock.props('actions').find((a: { type: string }) => a.type === 'attack') as unknown as {
      weapons?: Array<{ id?: string }>
      targets?: Array<{ actor_id?: string }>
    }
    expect((attackRow.weapons || []).map(w => w.id)).toEqual(['spear'])
    expect((attackRow.targets || []).map(tg => tg.actor_id)).toEqual([HERO])

    const panel = wrapper.find('[data-testid="combat-turn-sequence-progress"]')
    expect(panel.exists()).toBe(true)
    expect(panel.text()).toContain('2')

    dock.vm.$emit('stage', { type: 'attack', actor_id: ENEMY, target_id: HERO, attack_id: 'spear' })
    await flushPromises()
    const submitted = (wrapper.emitted('submit') || []).map(call => call[0] as Record<string, unknown>)
    const step = submitted.find(payload => payload.type === 'attack')
    expect(step).toMatchObject({
      type: 'attack', actor_id: ENEMY, target_id: HERO, attack_id: 'spear',
      sequence_id: 'seq_s', step_id: 'seq_s:1', action_id: 'multiattack-0',
      session_id: 'sess-1', combat_revision: 11, controller_epoch: 2,
    })
  })
})
