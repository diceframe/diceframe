import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { coc7Api } from '@/api/modules/coc7'
import type { PlayerSeat } from '@/api/types'
import { resolveRulesetUi } from '@/features/rulesets/uiRegistry'
import '@/features/rulesets/coc7/registerUi'
import Coc7EncounterDock from '../Coc7EncounterDock.vue'
import Coc7StartCombatModal from '../Coc7StartCombatModal.vue'

vi.mock('@/api/modules/coc7', () => ({
  coc7Api: {
    getStatus: vi.fn(),
    getCarryover: vi.fn(),
    encounterAction: vi.fn(),
  },
}))

enableAutoUnmount(afterEach)
const coc7Mock = vi.mocked(coc7Api)

const PLAYERS: PlayerSeat[] = [
  {
    user_id: 'player_a',
    character_name: '林雾',
    character_sheet: {
      hp: 12,
      max_hp: 12,
      attributes: { DEX: 70, CON: 60 },
      derived: { mov: 8 },
    },
  },
]

describe('Coc7EncounterDock (Issue #1515 Play UI Combat & Chase flows)', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    setActivePinia(createPinia())
    localStorage.clear()
    vi.resetAllMocks()
  })

  it('runs a complete Combat encounter from KP start -> melee -> defender response -> KP end', async () => {
    coc7Mock.getStatus.mockResolvedValueOnce({
      ok: true,
      coc7: { runtime_id: 'coc7:advanced', runtime_version: 1, branch_epoch: 0, sanity: {}, combat: null, chase: null },
    })

    // 1. combat_start returns active combat with player_a acting first
    coc7Mock.encounterAction.mockResolvedValueOnce({
      ok: true,
      coc7: {
        runtime_id: 'coc7:advanced',
        runtime_version: 1,
        branch_epoch: 0,
        sanity: {},
        combat: {
          combat_id: 'cbt_1',
          active: true,
          round: 1,
          turn_order: ['player_a', 'enemy_1'],
          turn_index: 0,
          current_actor_id: 'player_a',
          pending_defense: null,
          outcome: 'ongoing',
          viewer_role: 'gm',
          participants: {
            player_a: { actor_id: 'player_a', name: '林雾', side: 'player', effective_dex: 70, hp: 12, max_hp: 12, ammo: 6, max_ammo: 6, major_wound: false, unconscious: false, dying: false, dead: false },
            enemy_1: { actor_id: 'enemy_1', name: '邪教徒', side: 'enemy', effective_dex: 55, hp: 10, max_hp: 10, ammo: 0, max_ammo: 0, major_wound: false, unconscious: false, dying: false, dead: false },
          },
          available_actions: [
            { action: 'combat_melee', actor_id: 'player_a', targets: ['enemy_1'] },
            { action: 'combat_firearm', actor_id: 'player_a', targets: ['enemy_1'], ammo: 6 },
            { action: 'combat_pass', actor_id: 'player_a' },
          ],
          log: [],
        },
        chase: null,
      },
    })

    // 2. combat_melee opens pending_defense for enemy_1
    coc7Mock.encounterAction.mockResolvedValueOnce({
      ok: true,
      coc7: {
        runtime_id: 'coc7:advanced',
        runtime_version: 1,
        branch_epoch: 0,
        sanity: {},
        combat: {
          combat_id: 'cbt_1',
          active: true,
          round: 1,
          turn_order: ['player_a', 'enemy_1'],
          turn_index: 0,
          current_actor_id: 'player_a',
          pending_defense: {
            attack_id: 'atk_1',
            round: 1,
            attacker_id: 'player_a',
            defender_id: 'enemy_1',
            attacker_roll: 24,
            attacker_verdict: 'hard_success',
          },
          outcome: 'ongoing',
          viewer_role: 'gm',
          participants: {
            player_a: { actor_id: 'player_a', name: '林雾', side: 'player', effective_dex: 70, hp: 12, max_hp: 12, ammo: 6, max_ammo: 6, major_wound: false, unconscious: false, dying: false, dead: false },
            enemy_1: { actor_id: 'enemy_1', name: '邪教徒', side: 'enemy', effective_dex: 55, hp: 10, max_hp: 10, ammo: 0, max_ammo: 0, major_wound: false, unconscious: false, dying: false, dead: false },
          },
          available_actions: [
            { action: 'combat_defend', actor_id: 'enemy_1', attack_id: 'atk_1', attacker_id: 'player_a', modes: ['fight_back', 'dodge'] },
          ],
          log: [],
        },
        chase: null,
      },
    })

    // 3. combat_defend settles attack and advances turn to enemy_1
    coc7Mock.encounterAction.mockResolvedValueOnce({
      ok: true,
      coc7: {
        runtime_id: 'coc7:advanced',
        runtime_version: 1,
        branch_epoch: 0,
        sanity: {},
        combat: {
          combat_id: 'cbt_1',
          active: true,
          round: 1,
          turn_order: ['player_a', 'enemy_1'],
          turn_index: 1,
          current_actor_id: 'enemy_1',
          pending_defense: null,
          outcome: 'ongoing',
          viewer_role: 'gm',
          participants: {
            player_a: { actor_id: 'player_a', name: '林雾', side: 'player', effective_dex: 70, hp: 12, max_hp: 12, ammo: 6, max_ammo: 6, major_wound: false, unconscious: false, dying: false, dead: false },
            enemy_1: { actor_id: 'enemy_1', name: '邪教徒', side: 'enemy', effective_dex: 55, hp: 6, max_hp: 10, ammo: 0, max_ammo: 0, major_wound: false, unconscious: false, dying: false, dead: false },
          },
          available_actions: [
            { action: 'combat_melee', actor_id: 'enemy_1', targets: ['player_a'] },
            { action: 'combat_pass', actor_id: 'enemy_1' },
          ],
          log: [{
            kind: 'melee',
            round: 1,
            attacker_id: 'player_a',
            defender_id: 'enemy_1',
            defense_mode: 'dodge',
            attacker_roll: 24,
            defender_roll: 88,
            winner: 'attacker',
            damage_report: { target_id: 'enemy_1', damage: 4, before_hp: 10, after_hp: 6 },
          }],
        },
        chase: null,
      },
    })

    // 4. combat_end finishes encounter
    coc7Mock.encounterAction.mockResolvedValueOnce({
      ok: true,
      coc7: {
        runtime_id: 'coc7:advanced',
        runtime_version: 1,
        branch_epoch: 0,
        sanity: {},
        combat: {
          combat_id: 'cbt_1',
          active: false,
          round: 1,
          turn_order: ['player_a', 'enemy_1'],
          turn_index: 1,
          current_actor_id: null,
          pending_defense: null,
          outcome: 'ended_manually',
          participants: {
            player_a: { actor_id: 'player_a', name: '林雾', side: 'player', hp: 12, max_hp: 12, major_wound: false, unconscious: false, dying: false, dead: false },
            enemy_1: { actor_id: 'enemy_1', name: '邪教徒', side: 'enemy', hp: 6, max_hp: 10, major_wound: false, unconscious: false, dying: false, dead: false },
          },
          available_actions: [],
          log: [],
        },
        chase: null,
      },
    })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(Coc7EncounterDock, {
      props: { gameKey: 'arkham', players: PLAYERS, activeUserId: 'player_a', isGm: true, roundNumber: 3 },
      global: { plugins: [pinia, i18n] },
    })
    await flushPromises()

    // Idle state renders zero visible encounter dock (start actions live in PlayComposerToolsMenu)
    expect(wrapper.find('[data-testid="coc7-encounter-dock"]').exists()).toBe(false)

    // Opening via ruleset tool menu command opens Start Combat modal
    await wrapper.setProps({ command: { id: 'open_combat', seq: 1 } })
    const startModal = wrapper.findComponent({ name: 'Coc7StartCombatModal' })
    expect(startModal.props('open')).toBe(true)

    // Submit start combat via modal event
    startModal.vm.$emit('submit', [
      { actor_id: 'player_a', name: '林雾', side: 'player', dex: 70 },
      { actor_id: 'enemy_1', name: '邪教徒', side: 'enemy', dex: 55, hp: 10, max_hp: 10 },
    ])
    await flushPromises()

    expect(coc7Mock.encounterAction).toHaveBeenNthCalledWith(1, 'arkham', 'combat_start', expect.any(Object), undefined)
    expect(wrapper.find('[data-testid="coc7-combat-panel"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('林雾')

    // Click Melee Attack
    await wrapper.get('[data-testid="coc7-action-melee"]').trigger('click')
    await flushPromises()
    expect(coc7Mock.encounterAction).toHaveBeenNthCalledWith(2, 'arkham', 'combat_melee', { attacker_id: 'player_a', defender_id: 'enemy_1' }, undefined)
    expect(wrapper.find('[data-testid="coc7-defense-prompt"]').exists()).toBe(true)

    // Click Dodge defense response
    await wrapper.get('[data-testid="coc7-defend-dodge"]').trigger('click')
    await flushPromises()
    expect(coc7Mock.encounterAction).toHaveBeenNthCalledWith(3, 'arkham', 'combat_defend', { defender_id: 'enemy_1', defense_mode: 'dodge' }, undefined)
    expect(wrapper.find('[data-testid="coc7-combat-log"]').text()).toContain('4')

    // KP ends combat -> shows ended summary, clicking X dismisses it completely
    await wrapper.get('[data-testid="coc7-end-encounter-btn"]').trigger('click')
    await flushPromises()
    useToastStore().settleConfirm(true)
    await flushPromises()
    expect(coc7Mock.encounterAction).toHaveBeenNthCalledWith(4, 'arkham', 'combat_end', {}, undefined)
    expect(wrapper.text()).toContain(i18n.global.t('coc7CombatEndedHeadline'))

    await wrapper.get('[data-testid="coc7-dismiss-summary"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="coc7-encounter-dock"]').exists()).toBe(false)
    expect(localStorage.getItem('diceframe:coc7:dismissed:arkham')).toContain('cbt_1')
  })

  it('runs a complete Chase encounter with AP display, move, hazard resolution, and escape outcome', async () => {
    coc7Mock.getStatus.mockResolvedValueOnce({
      ok: true,
      coc7: { runtime_id: 'coc7:advanced', runtime_version: 1, branch_epoch: 0, sanity: {}, combat: null, chase: null },
    })

    // 1. chase_start
    coc7Mock.encounterAction.mockResolvedValueOnce({
      ok: true,
      coc7: {
        runtime_id: 'coc7:advanced',
        runtime_version: 1,
        branch_epoch: 0,
        sanity: {},
        combat: null,
        chase: {
          chase_id: 'chs_1',
          active: true,
          mode: 'on_foot',
          track_length: 4,
          round: 1,
          turn_order: ['player_a', 'pursuer_1'],
          turn_index: 0,
          current_actor_id: 'player_a',
          outcome: 'ongoing',
          viewer_role: 'gm',
          participants: {
            player_a: { actor_id: 'player_a', name: '林雾', role: 'quarry', position: 3, action_points: 1, max_action_points: 1, status: 'active' },
            pursuer_1: { actor_id: 'pursuer_1', name: '深潜者', role: 'pursuer', position: 0, action_points: 2, max_action_points: 2, status: 'active' },
          },
          hazards: { '4': { label: '码头铁门', skill_key: 'climb', difficulty: 'regular', delay_steps: 1 } },
          available_actions: [
            { action: 'chase_move', actor_id: 'player_a', max_steps: 1, action_points: 1 },
            { action: 'chase_pass', actor_id: 'player_a' },
          ],
          log: [],
        },
      },
    })

    // 2. chase_move clears hazard & reaches slot 4 -> quarry_escaped!
    coc7Mock.encounterAction.mockResolvedValueOnce({
      ok: true,
      coc7: {
        runtime_id: 'coc7:advanced',
        runtime_version: 1,
        branch_epoch: 0,
        sanity: {},
        combat: null,
        chase: {
          chase_id: 'chs_1',
          active: false,
          mode: 'on_foot',
          track_length: 4,
          round: 1,
          turn_order: ['player_a', 'pursuer_1'],
          turn_index: 0,
          current_actor_id: null,
          outcome: 'quarry_escaped',
          viewer_role: 'gm',
          participants: {
            player_a: { actor_id: 'player_a', name: '林雾', role: 'quarry', position: 4, action_points: 0, max_action_points: 1, status: 'escaped' },
            pursuer_1: { actor_id: 'pursuer_1', name: '深潜者', role: 'pursuer', position: 0, action_points: 2, max_action_points: 2, status: 'active' },
          },
          hazards: { '4': { label: '码头铁门', skill_key: 'climb', difficulty: 'regular', delay_steps: 1 } },
          available_actions: [],
          log: [{
            kind: 'move',
            round: 1,
            actor_id: 'player_a',
            from_position: 3,
            new_position: 4,
            ap_spent: 1,
            hazard: { slot: 4, label: '码头铁门', roll: 18, verdict: 'hard_success', passed: true },
            outcome: 'quarry_escaped',
            active: false,
          }],
        },
      },
    })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(Coc7EncounterDock, {
      props: { gameKey: 'arkham', players: PLAYERS, activeUserId: 'player_a', isGm: true, roundNumber: 3 },
      global: { plugins: [pinia, i18n] },
    })
    await flushPromises()

    await wrapper.setProps({ command: { id: 'open_chase', seq: 1 } })
    const chaseModal = wrapper.findComponent({ name: 'Coc7StartChaseModal' })
    expect(chaseModal.props('open')).toBe(true)
    chaseModal.vm.$emit('submit', {
      mode: 'on_foot',
      track_length: 4,
      participants: [
        { actor_id: 'player_a', role: 'quarry', position: 3, mov: 8, dex: 70 },
        { actor_id: 'pursuer_1', role: 'pursuer', position: 0, mov: 9, dex: 50 },
      ],
      hazards: { '4': { label: '码头铁门', skill_key: 'climb', difficulty: 'regular' } },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="coc7-chase-panel"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('码头铁门')
    expect(wrapper.text()).toContain('行动点 1/1')

    await wrapper.get('[data-testid="coc7-action-chase-move"]').trigger('click')
    await flushPromises()
    expect(coc7Mock.encounterAction).toHaveBeenNthCalledWith(2, 'arkham', 'chase_move', { actor_id: 'player_a', steps: 1 }, undefined)
    expect(wrapper.text()).toContain(i18n.global.t('coc7ChaseOutcomeEscaped'))
    expect(wrapper.find('[data-testid="coc7-chase-log"]').text()).toContain('码头铁门')

    // Advancing to the next story round auto-dismisses the ended summary completely
    await wrapper.setProps({ roundNumber: 4 })
    await flushPromises()
    expect(wrapper.find('[data-testid="coc7-encounter-dock"]').exists()).toBe(false)
  })

  it('registers CoC 7e start tools in uiRegistry and ignores tool commands for non-GM or readonly viewers', async () => {
    const reg = resolveRulesetUi('coc7:advanced')
    expect(reg?.playToolsActions?.map(a => a.id)).toEqual(['open_combat', 'open_chase'])

    coc7Mock.getStatus.mockResolvedValueOnce({
      ok: true,
      coc7: { runtime_id: 'coc7:advanced', runtime_version: 1, branch_epoch: 0, sanity: {}, combat: null, chase: null },
    })
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(Coc7EncounterDock, {
      props: { gameKey: 'arkham', players: PLAYERS, activeUserId: 'player_a', isGm: false, command: { id: 'open_combat', seq: 1 } },
      global: { plugins: [pinia, i18n] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="coc7-encounter-dock"]').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'Coc7StartCombatModal' }).props('open')).toBe(false)
  })

  it('syncs enemy max_hp with edited hp in Coc7StartCombatModal while preserving player max_hp', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const players: PlayerSeat[] = [{
      user_id: 'player_a',
      character_name: '林雾',
      character_sheet: { hp: 8, max_hp: 12, attributes: { DEX: 70 } },
    }]
    const wrapper = mount(Coc7StartCombatModal, {
      props: { open: true, players, submitting: false },
      global: {
        plugins: [pinia, i18n],
        stubs: {
          DfModal: {
            props: ['open'],
            template: '<div v-if="open"><slot /><slot name="footer" /></div>',
          },
        },
      },
    })
    await flushPromises()

    // Find enemy HP input (the enabled number input whose current value is 10)
    const numInputs = wrapper.findAll('input[type="number"]')
    const enemyHpInput = numInputs.find(el => !(el.element as HTMLInputElement).disabled && (el.element as HTMLInputElement).value === '10')
    expect(enemyHpInput).toBeTruthy()
    await enemyHpInput!.setValue('24')
    await flushPromises()

    await wrapper.get('[data-testid="coc7-confirm-start-combat"]').trigger('click')
    await flushPromises()

    const emitted = wrapper.emitted('submit')
    expect(emitted).toBeTruthy()
    const participants = emitted![0]![0] as Array<Record<string, unknown>>
    const playerRow = participants.find(p => p.actor_id === 'player_a')
    const enemyRow = participants.find(p => p.side === 'enemy')
    expect(playerRow).toMatchObject({ hp: 8, max_hp: 12 })
    expect(enemyRow).toMatchObject({ hp: 24, max_hp: 24 })
  })

  it('resets lastHandledCommandSeq across gameKey switches and drops stale in-flight runAction responses', async () => {
    coc7Mock.getStatus.mockResolvedValue({
      ok: true,
      coc7: { runtime_id: 'coc7:advanced', runtime_version: 1, branch_epoch: 0, sanity: {}, combat: null, chase: null },
    })

    type EncounterResp = Awaited<ReturnType<typeof coc7Api.encounterAction>>
    let resolveAction!: (val: EncounterResp) => void
    coc7Mock.encounterAction.mockImplementationOnce(() => new Promise<EncounterResp>((resolve) => {
      resolveAction = resolve
    }))

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(Coc7EncounterDock, {
      props: { gameKey: 'game-a', players: PLAYERS, activeUserId: 'player_a', isGm: true, command: null },
      global: { plugins: [pinia, i18n] },
    })
    await flushPromises()

    // Open start combat modal via command seq=1 in game-a
    await wrapper.setProps({ command: { id: 'open_combat', seq: 1 } })
    const startModal = wrapper.findComponent({ name: 'Coc7StartCombatModal' })
    expect(startModal.props('open')).toBe(true)

    // Kick off an in-flight encounterAction for game-a
    startModal.vm.$emit('submit', [
      { actor_id: 'player_a', name: '林雾', side: 'player', dex: 70 },
      { actor_id: 'enemy_1', name: '邪教徒', side: 'enemy', dex: 55, hp: 10, max_hp: 10 },
    ])
    await flushPromises()

    // Switch room to game-b while game-a's action is still pending
    await wrapper.setProps({ gameKey: 'game-b', command: null })
    await flushPromises()

    // Stale game-a response arrives -> MUST be ignored (no combat panel rendered in game-b)
    resolveAction({
      ok: true,
      coc7: {
        runtime_id: 'coc7:advanced',
        runtime_version: 1,
        branch_epoch: 0,
        sanity: {},
        combat: {
          combat_id: 'cbt_stale',
          active: true,
          round: 1,
          turn_order: ['player_a', 'enemy_1'],
          turn_index: 0,
          current_actor_id: 'player_a',
          pending_defense: null,
          outcome: 'ongoing',
          participants: {
            player_a: { actor_id: 'player_a', name: '林雾', side: 'player', hp: 12, max_hp: 12, major_wound: false, unconscious: false, dying: false, dead: false },
            enemy_1: { actor_id: 'enemy_1', name: '邪教徒', side: 'enemy', hp: 10, max_hp: 10, major_wound: false, unconscious: false, dying: false, dead: false },
          },
          available_actions: [],
          log: [],
        },
        chase: null,
      },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="coc7-combat-panel"]').exists()).toBe(false)

    // Clicking tool menu in game-b emits seq=1 again -> MUST open modal instead of being swallowed!
    await wrapper.setProps({ command: { id: 'open_combat', seq: 1 } })
    await flushPromises()
    expect(wrapper.findComponent({ name: 'Coc7StartCombatModal' }).props('open')).toBe(true)
  })
})
