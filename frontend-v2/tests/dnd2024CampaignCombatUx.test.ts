import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'

const mocks = vi.hoisted(() => ({
  fetch: vi.fn(),
  submit: vi.fn(),
  decide: vi.fn(),
  plan: vi.fn(),
  api: vi.fn(),
  locale: 'zh-CN',
}))

vi.mock('../src/api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../src/api/client')>()),
  api: mocks.api,
}))
vi.mock('../src/features/rulesets/dnd2024/api', () => ({
  fetchRulesetAvailableActions: mocks.fetch,
  submitRulesetIntent: mocks.submit,
  resolveRulesetDecision: mocks.decide,
  planRulesetTemporaryEncounter: mocks.plan,
}))
vi.mock('../src/composables/useLocale', () => ({
  useLocale: () => ({
    locale: ref(mocks.locale),
    t: (key: string) => i18n.global.t(key as never),
  }),
}))

import Dnd2024CampaignPanel from '../src/features/rulesets/dnd2024/campaign/Dnd2024CampaignPanel.vue'
import Dnd2024CombatPanel from '../src/features/rulesets/dnd2024/combat/Dnd2024CombatPanel.vue'

function lockedCampaignPayload() {
  const defaults = {
    tone: 'Heroic adventure', difficulty: 'standard', content_rating: 'teen',
    session_length_minutes: 120, pvp_policy: 'consent', safety_tool: 'pause_and_check',
    lines: [], veils: [], table_rules: [], coach_enabled: true,
  }
  return {
    ok: true, game_key: 'web|c1|bot', rule_id: 'dnd2024_srd',
    ruleset_runtime: { id: 'core:dnd2024', version: 1, requested_minimum_version: 1, capabilities: {} },
    gameplay: {
      state_schema_version: 1, state_version: 2,
      combat: { status: 'none', round: 0, turn_index: 0, current_actor_id: '', initiative: [], position_mode: 'theater', economy: {}, reactions: {}, pending_decisions: [], actors: [] },
      encounter_presets: [],
      campaign: {
        automation: { mode: 'assist' },
        session_zero_defaults: defaults,
        session_zero: { status: 'locked', revision: 1, agreement: defaults, pending_agreement: null, responses: {} },
        proposals: [],
        entities: { task: [], clue: [], fact: [], item: [], relationship: [] },
        chapter_summaries: [],
        tutorial: { status: 'unavailable', coach_enabled: false, adventure: { id: '', name: '', summary: '', estimated_minutes: 0, chapter_count: 0 }, requirement_met: true, history: [], hints_used: {}, current_step: null },
      },
    },
    available_actions: [
      { type: 'campaign.propose', label: 'Propose', expected_version: 2 },
      { type: 'automation.set', label: 'Automation', expected_version: 2 },
    ],
  }
}

function activeCombatPayload() {
  return {
    ok: true, game_key: 'web|c2|bot', rule_id: 'dnd2024_srd',
    ruleset_runtime: { id: 'core:dnd2024', version: 1, requested_minimum_version: 1, capabilities: {} },
    gameplay: {
      state_schema_version: 1, state_version: 4,
      encounter_presets: [],
      combat: {
        status: 'active', round: 1, turn_index: 0, current_actor_id: 'player:gm',
        initiative: ['player:gm', 'enemy:g1', 'enemy:g2'],
        position_mode: 'theater',
        economy: { action: 1, bonus_action: 1, movement: 30, reaction: 1 },
        reactions: { 'player:gm': 1 },
        pending_decisions: [],
        actors: [
          { actor_id: 'player:gm', kind: 'player', name: '英雄', hp: 20, max_hp: 20, position: 0, armor_class: 15, conditions: {} },
          { actor_id: 'enemy:g1', kind: 'enemy', name: '哥布林甲', hp: 7, max_hp: 7, position: 5, armor_class: 12, conditions: {} },
          { actor_id: 'enemy:g2', kind: 'enemy', name: '哥布林乙', hp: 7, max_hp: 7, position: 10, armor_class: 12, conditions: {} },
        ],
      },
    },
    available_actions: [
      {
        type: 'attack', label: 'Attack', actor_id: 'player:gm', expected_version: 4,
        weapons: [
          { id: 'longsword', name: '长剑', weapon_ref: 'item:longsword', damage: '1d8', damage_type: 'slashing', range: 5 },
          { id: 'shortbow', name: '短弓', weapon_ref: 'item:shortbow', damage: '1d6', damage_type: 'piercing', range: 80, long_range: 320 },
        ],
        targets: [
          { actor_id: 'enemy:g1', kind: 'enemy', name: '哥布林甲', hp: 7, max_hp: 7, position: 5 },
          { actor_id: 'enemy:g2', kind: 'enemy', name: '哥布林乙', hp: 7, max_hp: 7, position: 10 },
        ],
      },
      {
        type: 'cast_spell', label: 'Cast', actor_id: 'player:gm', expected_version: 4,
        spells: [
          { spell_ref: 'spell:fire_bolt', name: '火焰箭', level: 0, casting_time: 'action', available_slot_levels: [0] },
          { spell_ref: 'spell:magic_missile', name: '魔法飞弹', level: 1, casting_time: 'action', available_slot_levels: [1] },
        ],
        targets: [
          { actor_id: 'enemy:g1', kind: 'enemy', name: '哥布林甲', hp: 7, max_hp: 7, position: 5 },
        ],
      },
      { type: 'end_turn', label: 'End Turn', actor_id: 'player:gm', expected_version: 4 },
    ],
  }
}

describe('PR-5 D&D 2024 Campaign & Combat UX', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    localStorage.clear()
    mocks.locale = 'zh-CN'
    i18n.global.locale.value = 'zh-CN'
    mocks.fetch.mockReset()
    mocks.submit.mockReset()
    mocks.decide.mockReset()
    mocks.api.mockReset().mockRejectedValue(new Error('offline'))
  })

  it('renders 3-tab campaign layout and submits GM record with auto_confirm in one click', async () => {
    mocks.fetch.mockResolvedValue(lockedCampaignPayload())
    mocks.submit.mockResolvedValue(lockedCampaignPayload())
    const wrapper = mount(Dnd2024CampaignPanel, {
      props: { gameKey: 'web|c1|bot', actorId: 'gm', isGm: true },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="campaign-tabs"]').exists()).toBe(true)
    await wrapper.get('[data-campaign-tab="records"]').trigger('click')
    await wrapper.get('.record-form input').setValue('护送商队')
    await wrapper.get('.record-form textarea').setValue('安全抵达北门')
    await wrapper.get('[data-testid="campaign-record-commit"]').trigger('click')
    await flushPromises()

    expect(mocks.submit).toHaveBeenCalledWith('web|c1|bot', expect.objectContaining({
      type: 'campaign.propose',
      title: '护送商队',
      auto_confirm: true,
    }))
    wrapper.unmount()
  })

  it('supports quick-execute mode for routine attacks while preserving confirm card for leveled spells', async () => {
    const payload = activeCombatPayload()
    mocks.fetch.mockResolvedValue(payload)
    mocks.submit.mockResolvedValue(payload)
    const wrapper = mount(Dnd2024CombatPanel, {
      props: { gameKey: 'web|c2|bot', actorId: 'gm', isGm: true },
    })
    await flushPromises()

    // Enable Quick Execute mode
    await wrapper.get('[data-testid="combat-quick-mode"]').trigger('click')
    expect(localStorage.getItem('df.dnd2024.combatQuickMode')).toBe('1')

    // Click Attack tile, pick weapon & target via quick cards, execute in 1 click without confirmCard
    await wrapper.get('[data-tile="attack"]').trigger('click')
    expect(wrapper.find('[data-testid="combat-weapon-cards"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="combat-target-chips"]').exists()).toBe(true)
    await wrapper.findAll('[data-testid="combat-target-chips"] button')[1].trigger('click')
    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()

    expect(mocks.submit).toHaveBeenCalledOnce()
    expect(mocks.submit.mock.calls[0][1]).toMatchObject({ type: 'attack', target_id: 'enemy:g2' })
    expect(wrapper.find('.confirm-card').exists()).toBe(false)

    // Leveled spell STILL requires confirmCard even in Quick mode
    mocks.submit.mockClear()
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.findAll('[data-testid="combat-spell-cards"] button')[1].trigger('click')
    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    expect(mocks.submit).not.toHaveBeenCalled()
    expect(wrapper.find('.confirm-card').exists()).toBe(true)
    wrapper.unmount()
  })

  it('shows human-readable reaction outcome_preview pill for hit_reaction_spell', async () => {
    const payload = activeCombatPayload() as any
    payload.gameplay.combat.pending_decisions = [{
      decision_id: 'react-1',
      kind: 'hit_reaction_spell',
      actor_id: 'player:gm',
      attacker_id: 'enemy:g1',
      assigned_to: 'gm',
      options: ['cast', 'decline'],
      attack_total: 16,
      armor_class: 13,
      critical: false,
      outcome_preview: {
        attack_total: 16,
        armor_class: 13,
        critical: false,
        damage_amount: 8,
        spells: [{ spell_ref: 'spell:shield', new_ac: 18, blocks_hit: true }],
        features: [],
      },
      spells: [{ spell_ref: 'spell:shield', name: '护盾术', armor_class_bonus: 5, available_slot_levels: [1] }],
      features: [],
    }]
    mocks.fetch.mockResolvedValue(payload)
    const wrapper = mount(Dnd2024CombatPanel, {
      props: { gameKey: 'web|c2|bot', actorId: 'gm', isGm: true },
    })
    await flushPromises()

    const pill = wrapper.get('[data-testid="reaction-outcome-preview"]')
    expect(pill.classes()).toContain('is-blocks')
    expect(pill.text()).toContain('AC 13 → 18')
    expect(pill.text()).toContain('可挡下本次 16 命中')
    wrapper.unmount()
  })
})
