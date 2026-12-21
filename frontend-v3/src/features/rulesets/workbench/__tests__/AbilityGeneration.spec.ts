import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import AbilityGenerationPanel from '../components/AbilityGenerationPanel.vue'
import { useAppLocale } from '@/lib/i18n'
import { harness, type HarnessOptions } from './helpers'
import { abilitiesRequirement, POINT_BUY_COSTS } from './fixtures'
import type { Requirement } from '../types.gen'

async function mountPanel(requirement: Requirement, over: HarnessOptions = {}) {
  const h = harness({ planRequirements: [requirement], ...over })
  await h.store.open()
  const wrapper = mount(AbilityGenerationPanel, {
    props: { workbench: h.store, requirement },
    attachTo: document.body,
  })
  return { h, wrapper }
}

describe('AbilityGenerationPanel', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders exactly the method buttons declared by the requirement', async () => {
    const requirement = abilitiesRequirement()
    requirement.abilities = {
      methods: [
        { id: 'point_buy', automation_level: 'guided', budget: 20, costs: { ...POINT_BUY_COSTS } },
        { id: 'rolled', automation_level: 'guided', roll: { formula: '4d6kh3', count: 6, modes: ['roll', 'manual'] } },
      ],
    }
    const { h, wrapper } = await mountPanel(requirement)
    const buttons = wrapper.findAll('[role="radio"][data-testid^="ability-method-"]')
    expect(buttons).toHaveLength(2)
    expect(wrapper.find('[data-testid="ability-method-point_buy"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="ability-method-rolled"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="ability-method-standard_array"]').exists()).toBe(false)
    expect(buttons.map((button) => button.attributes('aria-checked'))).toEqual(['false', 'false'])

    await wrapper.find('[data-testid="ability-method-point_buy"]').trigger('click')
    expect(h.store.draft.value.ability_method).toBe('point_buy')
    expect(wrapper.find('[data-testid="ability-method-point_buy"]').attributes('aria-checked')).toBe('true')
    wrapper.unmount()
  })

  it('changes ability_method without resetting base_abilities', async () => {
    const base = { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 }
    const { h, wrapper } = await mountPanel(abilitiesRequirement(), {
      initialDraft: { locale: 'zh-CN', ability_method: 'standard_array', base_abilities: base },
    })
    await wrapper.find('[data-testid="ability-method-point_buy"]').trigger('click')
    expect(h.store.draft.value.ability_method).toBe('point_buy')
    expect(h.store.draft.value.base_abilities).toEqual(base)
    wrapper.unmount()
  })

  it('excludes values used by other abilities from the standard array options and refreshes on change', async () => {
    const { h, wrapper } = await mountPanel(abilitiesRequirement(), {
      initialDraft: {
        locale: 'zh-CN',
        ability_method: 'standard_array',
        base_abilities: { str: 15, dex: 14 },
      },
    })
    const optionValues = (selector: string): Array<string | undefined> => wrapper
      .find(selector)
      .findAll('option')
      .map((option) => option.attributes('value'))
    const strSelect = '[data-testid="ability-value-str"] select'
    expect(optionValues(strSelect)).toEqual(['8', '10', '12', '13', '15'])
    expect(optionValues('[data-testid="ability-value-dex"] select')).toEqual(['8', '10', '12', '13', '14'])
    expect(optionValues('[data-testid="ability-value-con"] select')).toEqual(['8', '10', '12', '13'])

    h.store.setBaseAbility('dex', 10)
    await nextTick()
    expect(optionValues(strSelect)).toEqual(['8', '12', '13', '14', '15'])
    wrapper.unmount()
  })

  it('writes the picked standard-array value to base_abilities and keeps out-of-array current values visible', async () => {
    const { h, wrapper } = await mountPanel(abilitiesRequirement(), {
      initialDraft: { locale: 'zh-CN', ability_method: 'standard_array' },
    })
    await wrapper.find('[data-testid="ability-value-str"] select').setValue('14')
    expect(h.store.draft.value.base_abilities).toEqual({ str: 14 })
    wrapper.unmount()

    const custom = await mountPanel(abilitiesRequirement(), {
      initialDraft: {
        locale: 'zh-CN',
        ability_method: 'standard_array',
        base_abilities: { str: 16 },
      },
    })
    const options = custom.wrapper
      .find('[data-testid="ability-value-str"] select')
      .findAll('option')
      .map((option) => option.attributes('value'))
    expect(options).toContain('16')
    custom.wrapper.unmount()
  })

  it('computes point-buy remaining from the requirement budget and costs and flags overspend', async () => {
    const { t } = useAppLocale()
    const requirement = abilitiesRequirement()
    requirement.abilities = {
      methods: [
        { id: 'point_buy', automation_level: 'guided', budget: 20, costs: { ...POINT_BUY_COSTS } },
        { id: 'rolled', automation_level: 'guided', roll: { formula: '4d6kh3', count: 6, modes: ['roll', 'manual'] } },
      ],
      manual_min: 3,
      manual_max: 18,
    }
    const { h, wrapper } = await mountPanel(requirement, {
      initialDraft: {
        locale: 'zh-CN',
        ability_method: 'point_buy',
        base_abilities: { str: 15, dex: 13, con: 12, int: 10, wis: 8, cha: 8 },
      },
    })
    expect(wrapper.find('[data-testid="ability-point-buy"]').text()).toContain(
      t('workbenchAbility.pointBuyRemaining', { remaining: 0, budget: 20 }),
    )
    expect(wrapper.find('[data-testid="ability-over-budget"]').exists()).toBe(false)

    h.store.setBaseAbility('cha', 15)
    await nextTick()
    expect(wrapper.find('[data-testid="ability-point-buy"]').text()).toContain(
      t('workbenchAbility.pointBuyRemaining', { remaining: -9, budget: 20 }),
    )
    expect(wrapper.find('[data-testid="ability-over-budget"]').text()).toBe(t('workbenchAbility.overBudget'))
    wrapper.unmount()
  })

  it('shows the recommended-assign button only when recommended_values are present', async () => {
    const withRecommended = await mountPanel(abilitiesRequirement())
    expect(withRecommended.wrapper.find('[data-testid="ability-recommended"]').exists()).toBe(true)
    await withRecommended.wrapper.find('[data-testid="ability-recommended"]').trigger('click')
    expect(withRecommended.h.store.draft.value.base_abilities).toEqual({
      str: 15,
      dex: 14,
      con: 13,
      int: 12,
      wis: 10,
      cha: 8,
    })
    withRecommended.wrapper.unmount()

    const requirement = abilitiesRequirement()
    requirement.abilities = { ...requirement.abilities!, recommended_values: undefined }
    const withoutRecommended = await mountPanel(requirement)
    expect(withoutRecommended.wrapper.find('[data-testid="ability-recommended"]').exists()).toBe(false)
    withoutRecommended.wrapper.unmount()
  })

  it('renders the roll panel when the rolled method is active', async () => {
    const requirement = abilitiesRequirement()
    requirement.abilities = {
      methods: [
        { id: 'standard_array', automation_level: 'deterministic', values: [15, 14, 13, 12, 10, 8] },
        { id: 'rolled', automation_level: 'guided', roll: { formula: '4d6kh3', count: 6, modes: ['roll', 'manual'] } },
      ],
      recommended_values: requirement.abilities!.recommended_values,
    }
    const { wrapper } = await mountPanel(requirement, {
      initialDraft: { locale: 'zh-CN', ability_method: 'rolled' },
    })
    expect(wrapper.find('[data-testid="ability-roll-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="ability-roll"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('does not write the draft when no method is chosen', async () => {
    const requirement = abilitiesRequirement()
    requirement.abilities = {
      methods: [
        { id: 'point_buy', automation_level: 'guided', budget: 20, costs: { ...POINT_BUY_COSTS } },
      ],
    }
    const h = harness({ planRequirements: [requirement] })
    await h.store.open()
    const before = JSON.stringify(h.store.draft.value)
    const revision = h.store.draftRevision.value
    const wrapper = mount(AbilityGenerationPanel, {
      props: { workbench: h.store, requirement },
      attachTo: document.body,
    })
    await nextTick()
    expect(JSON.stringify(h.store.draft.value)).toBe(before)
    expect(h.store.draftRevision.value).toBe(revision)
    expect(wrapper.find('[data-testid="ability-value-str"]').exists()).toBe(false)
    expect(wrapper.findAll('[role="radio"]').every((button) => button.attributes('aria-checked') === 'false')).toBe(true)
    wrapper.unmount()
  })
})
