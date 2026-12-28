import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import CombatDecisionBanner from '../CombatDecisionBanner.vue'
import { i18n } from '@/lib/i18n'

function decision(extra: Record<string, unknown>) {
  return {
    decision_id: 'heroic-dec-1',
    kind: 'check_window',
    window_code: 'heroic_inspiration',
    options: ['spend', 'decline'],
    ...extra,
  }
}

describe('CombatDecisionBanner Heroic Inspiration windows', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('shows every face of a multi-die roll and emits the selected index', async () => {
    const wrapper = mount(CombatDecisionBanner, {
      props: {
        decision: decision({
          rolls: [3, 4], die_sides: [6, 6], selectable_indexes: [0, 1],
        }),
      },
    })
    expect(wrapper.text()).toContain('英雄激励：重掷一颗骰')
    expect(wrapper.text()).toContain('保留原结果')
    expect(wrapper.find('[data-testid="heroic-reroll-die-0"]').text()).toContain('3')
    expect(wrapper.find('[data-testid="heroic-reroll-die-1"]').text()).toContain('4')

    await wrapper.find('[data-testid="heroic-reroll-die-1"]').trigger('click')
    await wrapper.find('[data-testid="heroic-reroll-spend"]').trigger('click')
    expect(wrapper.emitted('decide')?.[0]).toEqual(['spend', { die_index: 1 }])

    await wrapper.find('[data-testid="heroic-reroll-keep"]').trigger('click')
    expect(wrapper.emitted('decide')?.[1]).toEqual(['decline', undefined])
  })

  it('renders Halfling Luck for a natural 1 with only the one die selectable', async () => {
    const wrapper = mount(CombatDecisionBanner, {
      props: {
        decision: decision({
          decision_id: 'luck-dec-1',
          kind: 'check_window',
          window_code: 'halfling_luck',
          source: 'species:halfling:luck',
          rolls: [15, 1], die_sides: [20, 20], selectable_indexes: [1],
        }),
      },
    })
    expect(wrapper.text()).toContain('幸运：重掷自然 1')
    expect(wrapper.text()).toContain('保留原结果')
    expect(wrapper.find('[data-testid="heroic-reroll-die-0"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="heroic-reroll-die-1"]').text()).toContain('1')

    await wrapper.find('[data-testid="luck-reroll-spend"]').trigger('click')
    expect(wrapper.emitted('decide')?.[0]).toEqual(['spend', { die_index: 1 }])
    await wrapper.find('[data-testid="heroic-reroll-keep"]').trigger('click')
    expect(wrapper.emitted('decide')?.[1]).toEqual(['decline', undefined])
  })

  it('renders transfer targets by name plus a do-not-transfer choice', async () => {
    const wrapper = mount(CombatDecisionBanner, {
      props: {
        decision: {
          decision_id: 'transfer-1',
          kind: 'heroic_inspiration_transfer',
          owner_id: 'gm',
          eligible_target_ids: ['ally'],
          source: 'species:human:resourceful',
          options: ['ally', 'decline'],
        },
        actors: [{ actor_id: 'player:ally', name: '布琳', kind: 'player' }],
      },
    })
    expect(wrapper.text()).toContain('英雄激励转赠')
    expect(wrapper.text()).toContain('转赠给 布琳')
    expect(wrapper.text()).toContain('不转赠')

    await wrapper.find('[data-testid="heroic-transfer-target-ally"]').trigger('click')
    expect(wrapper.emitted('decide')?.[0]).toEqual(['ally', undefined])
    await wrapper.find('[data-testid="heroic-transfer-decline"]').trigger('click')
    expect(wrapper.emitted('decide')?.[1]).toEqual(['decline', undefined])
  })
})

describe('CombatDecisionBanner Legendary Resistance windows', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('shows the failed save preview and emits use/decline', async () => {
    const wrapper = mount(CombatDecisionBanner, {
      props: {
        decision: {
          decision_id: 'lr-1',
          kind: 'legendary_resistance',
          actor_id: 'enemy:goblin-1',
          options: ['use', 'decline'],
          check: { total: 11, target: 15 },
          remaining: 2,
          per_day: 3,
        },
        actors: [{ actor_id: 'enemy:goblin-1', name: '古尔', kind: 'enemy' }],
      },
    })
    expect(wrapper.text()).toContain('传奇抗性')
    expect(wrapper.text()).toContain('古尔')
    expect(wrapper.text()).toContain('11')
    expect(wrapper.text()).toContain('15')
    expect(wrapper.text()).toContain('2/3')

    await wrapper.find('[data-testid="legendary-resistance-use"]').trigger('click')
    expect(wrapper.emitted('decide')?.[0]).toEqual(['use'])
    await wrapper.find('[data-testid="legendary-resistance-decline"]').trigger('click')
    expect(wrapper.emitted('decide')?.[1]).toEqual(['decline'])
  })
})


describe('CombatDecisionBanner trigger windows', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('renders feature and spell offers and emits use with offer_id and slot_level', async () => {
    const wrapper = mount(CombatDecisionBanner, {
      props: {
        decision: {
          decision_id: 'trigger-1',
          kind: 'trigger_window',
          trigger: 'after_damage',
          phase: 'after',
          source_actor_id: 'enemy:goblin-1',
          options: ['use', 'decline'],
          max_picks: 1,
          offers: [
            {
              offer_id: 'feature:species:goliath:giant_ancestry_stone:damage_reduction',
              kind: 'feature',
              source_ref: 'species:goliath:giant_ancestry_stone',
              name: "Stone's Endurance",
              cost: { slot: 'reaction', resources: [{ id: 'giant_ancestry', amount: 1 }] },
              preview: { effect_kind: 'damage_reduction', dice: '1d12' },
            },
            {
              offer_id: 'spell:hellish_rebuke',
              kind: 'spell',
              source_ref: 'spell:hellish_rebuke',
              name: 'Hellish Rebuke',
              cost: { slot: 'reaction' },
              slot_options: [
                { slot_level: 0, free_cast: true },
                { slot_level: 2, free_cast: false },
              ],
              preview: { damage: '2d10', damage_type: 'fire' },
            },
          ],
        },
        actors: [{ actor_id: 'enemy:goblin-1', name: '古尔', kind: 'enemy' }],
      },
    })
    expect(wrapper.text()).toContain('受伤后反应窗口')
    expect(wrapper.text()).toContain('古尔')
    expect(wrapper.text()).toContain("Stone's Endurance")
    expect(wrapper.text()).toContain('Hellish Rebuke')
    expect(wrapper.text()).toContain('消耗反应')

    await wrapper.find('[data-testid="trigger-offer-use-feature:species:goliath:giant_ancestry_stone:damage_reduction"]').trigger('click')
    expect(wrapper.emitted('decide')?.[0]).toEqual([
      'use',
      { offer_id: 'feature:species:goliath:giant_ancestry_stone:damage_reduction' },
    ])

    const spellSelect = wrapper.find('[data-offer-id="spell:hellish_rebuke"] select')
    await spellSelect.setValue('2')
    await wrapper.find('[data-testid="trigger-offer-use-spell:hellish_rebuke"]').trigger('click')
    expect(wrapper.emitted('decide')?.[1]).toEqual([
      'use',
      { offer_id: 'spell:hellish_rebuke', slot_level: 2 },
    ])

    await wrapper.find('[data-testid="trigger-window-decline"]').trigger('click')
    expect(wrapper.emitted('decide')?.[2]).toEqual(['decline', undefined])
  })
})

describe('CombatDecisionBanner hit trigger charge rows', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('offers the selectable charge range and sends the chosen count', async () => {
    const wrapper = mount(CombatDecisionBanner, {
      props: {
        decision: {
          decision_id: 'hit-trigger-charge-1',
          kind: 'hit_trigger',
          options: ['choice', 'done'],
          triggers: [{
            trigger_id: 'item:staff_of_striking@inst-1',
            source: 'item',
            name: '打击法杖',
            damage_dice: '1d6',
            damage_types: ['force'],
            charge_cost: { min: 1, max: 3, available: 2 },
          }],
        },
      },
    })
    const row = wrapper.find('[data-trigger-id="item:staff_of_striking@inst-1"]')
    expect(row.exists()).toBe(true)
    const select = row.find('select[aria-label="消耗充能"]')
    expect(select.exists()).toBe(true)
    expect(select.findAll('option').map(option => option.text())).toEqual([
      '1 点充能', '2 点充能',
    ])
    expect((select.element as HTMLSelectElement).value).toBe('1')
    expect(row.text()).toContain('可用 2')

    await select.setValue('2')
    await row.find('button').trigger('click')
    expect(wrapper.emitted('decide')?.[0]).toEqual([
      'choice',
      {
        trigger: {
          trigger_id: 'item:staff_of_striking@inst-1',
          charges: 2,
        },
      },
    ])
  })
})
