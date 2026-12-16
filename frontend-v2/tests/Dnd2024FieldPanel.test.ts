import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const fetchActions = vi.hoisted(() => vi.fn())
const submit = vi.hoisted(() => vi.fn())
vi.mock('../src/api/rulesets', () => ({
  fetchRulesetAvailableActions: fetchActions,
  submitRulesetIntent: submit,
}))

import { ApiError } from '../src/api/client'
import { i18n } from '../src/i18n'
import Dnd2024FieldPanel from '../src/features/rulesets/dnd2024/field/Dnd2024FieldPanel.vue'

function actions() {
  return {
    gameplay: { state_version: 7 },
    available_actions: [
      {
        type: 'exploration.cast_spell', label: 'Old exploration spell',
        actor_id: 'player:gm', expected_version: 7,
        spells: [{
          spell_ref: 'spell:legacy_only', name: 'Legacy only', level: 0,
          casting_time: 'Action', range: 0, mode: 'narrative',
          available_slot_levels: [0], target_count: 1,
        }],
      },
      {
        type: 'cast_spell', label: 'Cast a spell', actor_id: 'player:gm',
        expected_version: 7,
        spells: [
          {
            spell_ref: 'spell:guidance', name: 'Guidance', level: 0,
            casting_time: 'Action', range: 0, mode: 'narrative',
            available_slot_levels: [0], target_count: 1,
          },
          {
            spell_ref: 'spell:cure_wounds', name: 'Cure Wounds', level: 1,
            casting_time: 'Action', range: 5, mode: 'healing',
            available_slot_levels: [1], target_count: 1,
          },
        ],
        targets: [{ actor_id: 'player:gm', name: 'GM' }],
      },
      {
        type: 'activate_item', label: 'Use an item', actor_id: 'player:gm',
        expected_version: 7,
        items: [{ item_ref: 'item:potion', name: 'Potion', cost: 'action', target: 'self' }],
        targets: [],
      },
      {
        type: 'class_capability', actor_id: 'player:gm', capability_id: 'lay_on_hands',
        label: 'Lay On Hands', expected_version: 7, requires_target: true,
        targets: [{ actor_id: 'player:gm', name: 'GM' }],
      },
    ],
  }
}

function panel() {
  return mount(Dnd2024FieldPanel, {
    props: { gameKey: 'web|field|bot', actorId: 'gm', isGm: false, refreshKey: 1 },
    global: { plugins: [i18n] },
  })
}

describe('Dnd2024FieldPanel', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    fetchActions.mockReset().mockResolvedValue(actions())
    submit.mockReset().mockResolvedValue({ ok: true })
  })

  it('uses only the server-projected field actions and keeps their target authority', async () => {
    const wrapper = panel()
    await flushPromises()

    expect(wrapper.get('[data-testid="field-actions"]').attributes('data-action-count')).toBe('3')
    const spellOptions = wrapper.get('[data-testid="field-spell-select"]').findAll('option')
    expect(spellOptions.map(option => option.attributes('value'))).toEqual([
      'spell:guidance', 'spell:cure_wounds',
    ])
    await wrapper.get('[data-testid="field-target-select"]').setValue('player:gm')
    await wrapper.get('[data-testid="field-spell-submit"]').trigger('click')
    await flushPromises()

    expect(submit).toHaveBeenCalledOnce()
    const intent = submit.mock.calls[0][1]
    expect(intent).toMatchObject({
      type: 'cast_spell', actor_id: 'player:gm', spell_ref: 'spell:guidance',
      slot_level: 0, target_ids: ['player:gm'], expected_version: 7,
    })
    expect(intent).not.toHaveProperty('dice')
  })

  it('submits a field item without inventing target data', async () => {
    const wrapper = panel()
    await flushPromises()
    await wrapper.findAll('.field-actions__modes button')[1]!.trigger('click')
    await wrapper.get('[data-testid="field-item-submit"]').trigger('click')
    await flushPromises()

    expect(submit.mock.calls[0][1]).toMatchObject({
      type: 'activate_item', actor_id: 'player:gm',
      item_ref: 'item:potion', expected_version: 7,
    })
    expect(submit.mock.calls[0][1]).not.toHaveProperty('target_id')
  })

  it('turns a hostile refusal into encounter guidance', async () => {
    submit.mockRejectedValue(new ApiError('blocked', 422, 'hostile_action_requires_combat'))
    const wrapper = panel()
    await flushPromises()
    await wrapper.get('[data-testid="field-target-select"]').setValue('player:gm')
    await wrapper.get('[data-testid="field-spell-submit"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[data-testid="field-error"]').text()).toBe(
      i18n.global.t('fieldHostileNeedsEncounter'),
    )
    await wrapper.get('[data-testid="field-open-encounter"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['campaign']])
  })
})
