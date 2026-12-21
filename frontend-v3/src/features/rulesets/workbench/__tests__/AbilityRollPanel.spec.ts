import { nextTick } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AbilityRollPanel from '../components/AbilityRollPanel.vue'
import { useAppLocale } from '@/lib/i18n'
import { WorkbenchRequestError } from '../api'
import { assignPoolValue, rollPoolOptions } from '../abilityView'
import { harness, makeRoll, type HarnessOptions } from './helpers'
import { abilitiesRequirement } from './fixtures'
import type { AbilityRoll, Requirement } from '../types.gen'

function rollDraft(over: Record<string, unknown> = {}): Record<string, unknown> {
  return { locale: 'zh-CN', ability_method: 'rolled', ...over }
}

function adjustedDraft(): Record<string, unknown> {
  return rollDraft({
    ability_roll: makeRoll(1, [16, 14, 13, 12, 10, 8]),
    base_abilities: { str: 18, dex: 14, con: 13, int: 12, wis: 10, cha: 8 },
  })
}

async function mountRoll(
  over: HarnessOptions = {},
  requirement: Requirement = abilitiesRequirement(),
) {
  const h = harness({ planRequirements: [requirement], ...over })
  await h.store.open()
  const wrapper = mount(AbilityRollPanel, {
    props: { workbench: h.store, requirement },
    attachTo: document.body,
  })
  return { h, wrapper }
}

describe('AbilityRollPanel', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('rolls through the api and disables the button while a roll is in flight', async () => {
    const { t } = useAppLocale()
    const requirement = abilitiesRequirement()
    const h = harness({ planRequirements: [requirement], initialDraft: rollDraft() })
    await h.store.open()
    let release!: (roll: AbilityRoll) => void
    h.api.roll = vi.fn(() => new Promise<AbilityRoll>((resolve) => {
      release = resolve
    }))
    const wrapper = mount(AbilityRollPanel, {
      props: { workbench: h.store, requirement },
      attachTo: document.body,
    })
    await wrapper.find('[data-testid="ability-roll"]').trigger('click')
    await nextTick()
    const button = wrapper.find('[data-testid="ability-roll"]')
    expect(button.attributes('disabled')).toBeDefined()
    expect(button.text()).toBe(t('workbenchAbility.rolling'))

    const roll = makeRoll(1)
    release(roll)
    await flushPromises()
    expect(vi.mocked(h.api.roll)).toHaveBeenCalledTimes(1)
    expect(h.store.draft.value.ability_roll).toEqual(roll)
    expect(wrapper.find('[data-testid="ability-roll"]').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('writes a fresh roll into ability_roll without touching base_abilities', async () => {
    const { t } = useAppLocale()
    const requirement = abilitiesRequirement()
    const h = harness({
      planRequirements: [requirement],
      initialDraft: rollDraft({ base_abilities: { str: 15 } }),
    })
    await h.store.open()
    const roll = makeRoll(1)
    h.rollResults.push(roll)
    const wrapper = mount(AbilityRollPanel, {
      props: { workbench: h.store, requirement },
      attachTo: document.body,
    })
    await wrapper.find('[data-testid="ability-roll"]').trigger('click')
    await flushPromises()
    expect(h.store.draft.value.ability_roll).toEqual(roll)
    expect(h.store.draft.value.base_abilities).toEqual({ str: 15 })
    const poolOptions = wrapper
      .find('[data-testid="ability-pool-str"] select')
      .findAll('option')
      .map((option) => option.attributes('value'))
    expect(poolOptions).toEqual(['8', '10', '12', '13', '14', '15', '16'])
    expect(wrapper.find('[data-testid="ability-pool-hint"]').text()).toBe(t('workbenchAbility.poolHint'))
    wrapper.unmount()
  })

  it('asks for confirmation before rerolling an adjusted assignment without sending a request', async () => {
    const { h, wrapper } = await mountRoll({ initialDraft: adjustedDraft() })
    expect(h.store.abilityRollState.value).toBe('adjusted')
    await wrapper.find('[data-testid="ability-roll"]').trigger('click')
    await flushPromises()
    await nextTick()
    expect(vi.mocked(h.api.roll)).not.toHaveBeenCalled()
    expect(document.querySelector('[data-testid="ability-reroll-confirm"]')).not.toBeNull()
    expect(h.store.draft.value.ability_roll).toEqual(makeRoll(1, [16, 14, 13, 12, 10, 8]))
    wrapper.unmount()
  })

  it('replaces the adjusted assignment only after the confirmation is accepted', async () => {
    const requirement = abilitiesRequirement()
    const h = harness({ planRequirements: [requirement], initialDraft: adjustedDraft() })
    await h.store.open()
    const rollTwo = makeRoll(2, [15, 14, 13, 12, 10, 9])
    h.rollResults.push(rollTwo)
    const wrapper = mount(AbilityRollPanel, {
      props: { workbench: h.store, requirement },
      attachTo: document.body,
    })
    await wrapper.find('[data-testid="ability-roll"]').trigger('click')
    await flushPromises()
    await nextTick()
    const accept = document.querySelector('[data-testid="ability-reroll-confirm-accept"]') as HTMLButtonElement | null
    expect(accept).not.toBeNull()
    accept!.click()
    await flushPromises()
    await nextTick()
    expect(vi.mocked(h.api.roll)).toHaveBeenCalledTimes(1)
    expect(h.store.draft.value.ability_roll).toEqual(rollTwo)
    expect(h.store.draft.value.base_abilities).toMatchObject({ str: 18 })
    expect(h.store.draft.value.ability_roll_history).toEqual([makeRoll(1, [16, 14, 13, 12, 10, 8])])
    wrapper.unmount()
  })

  it('shows the mapped error message when the roll request fails', async () => {
    const { t } = useAppLocale()
    const requirement = abilitiesRequirement()
    const h = harness({ planRequirements: [requirement], initialDraft: rollDraft() })
    await h.store.open()
    h.api.roll = vi.fn(async () => {
      throw new WorkbenchRequestError({
        code: 'network_error',
        httpStatus: null,
        network: true,
        message: 'offline',
      })
    })
    const wrapper = mount(AbilityRollPanel, {
      props: { workbench: h.store, requirement },
      attachTo: document.body,
    })
    await wrapper.find('[data-testid="ability-roll"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="ability-roll-error"]').text()).toBe(t('workbenchErrors.network_error'))
    expect(h.store.lastError.value?.code).toBe('network_error')
    wrapper.unmount()
  })

  it('shows the ability_status badge only when it is applicable', async () => {
    const { t } = useAppLocale()
    const manual = await mountRoll({ initialDraft: rollDraft(), evalOver: { ability_status: 'manual' } })
    expect(manual.wrapper.find('[data-testid="ability-status"]').text()).toBe(t('workbenchAbility.status.manual'))
    manual.wrapper.unmount()

    const verified = await mountRoll({ initialDraft: rollDraft(), evalOver: { ability_status: 'verified' } })
    expect(verified.wrapper.find('[data-testid="ability-status"]').text()).toBe(
      t('workbenchAbility.status.verified'),
    )
    verified.wrapper.unmount()

    const none = await mountRoll({ initialDraft: rollDraft(), evalOver: { ability_status: 'not_applicable' } })
    expect(none.wrapper.find('[data-testid="ability-status"]').exists()).toBe(false)
    none.wrapper.unmount()
  })

  it('swaps pool values when a value already used by another ability is picked', async () => {
    const values = [16, 14, 13, 12, 10, 8]
    expect(assignPoolValue(values, {}, 'str', 16)).toEqual({ str: 16 })
    expect(assignPoolValue(values, { str: 16, dex: 14 }, 'dex', 16)).toEqual({ dex: 16, str: 14 })
    expect(assignPoolValue(values, { str: 16, dex: 'bad' }, 'dex', 16)).toBeNull()
    expect(assignPoolValue(values, { str: 16, dex: 14 }, 'dex', 18)).toBeNull()
    expect(assignPoolValue(values, { str: 16 }, 'dex', 16)).toBeNull()
    expect(assignPoolValue(values, { str: 15 }, 'str', 15)).toBeNull()
    expect(assignPoolValue([16, 14], {}, 'str', 16)).toBeNull()
    expect(rollPoolOptions(values, { str: 15 }, 'str')).toEqual([8, 10, 12, 13, 14, 15, 16])

    const requirement = abilitiesRequirement()
    const h = harness({
      planRequirements: [requirement],
      initialDraft: rollDraft({
        ability_roll: makeRoll(1, values),
        base_abilities: { str: 16, dex: 14 },
      }),
    })
    await h.store.open()
    const wrapper = mount(AbilityRollPanel, {
      props: { workbench: h.store, requirement },
      attachTo: document.body,
    })
    await wrapper.find('[data-testid="ability-pool-dex"] select').setValue('16')
    expect(h.store.draft.value.base_abilities).toEqual({ dex: 16, str: 14 })
    wrapper.unmount()
  })

  it('validates manual entry locally and writes a manual record', async () => {
    const { t } = useAppLocale()
    const requirement = abilitiesRequirement()
    const h = harness({ planRequirements: [requirement], initialDraft: rollDraft() })
    await h.store.open()
    const wrapper = mount(AbilityRollPanel, {
      props: { workbench: h.store, requirement },
      attachTo: document.body,
    })
    await wrapper.find('[data-testid="ability-manual-toggle"]').trigger('click')
    for (const [key, value] of Object.entries({ str: '16', dex: '14', con: '13', int: '12', wis: '10' })) {
      await wrapper.find(`[data-testid="ability-manual-${key}"]`).setValue(value)
    }
    const revision = h.store.draftRevision.value
    await wrapper.find('[data-testid="ability-manual-save"]').trigger('click')
    expect(wrapper.find('[data-testid="ability-manual-error"]').text()).toBe(t('workbenchAbility.manualInvalid'))
    expect(h.store.draft.value.ability_roll).toBeUndefined()
    expect(h.store.draftRevision.value).toBe(revision)

    await wrapper.find('[data-testid="ability-manual-cha"]').setValue('8')
    await wrapper.find('[data-testid="ability-manual-save"]').trigger('click')
    expect(h.store.draft.value.ability_roll).toMatchObject({
      mode: 'manual',
      values: [16, 14, 13, 12, 10, 8],
    })
    expect(h.store.draft.value.base_abilities).toEqual({
      str: 16,
      dex: 14,
      con: 13,
      int: 12,
      wis: 10,
      cha: 8,
    })
    expect(wrapper.find('[data-testid="ability-manual-error"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('lists roll history and abandons the record as a manual entry', async () => {
    const { t } = useAppLocale()
    const requirement = abilitiesRequirement()
    const rollOne = makeRoll(1, [15, 14, 13, 12, 10, 8])
    const rollTwo = makeRoll(2, [16, 14, 13, 12, 10, 8])
    const h = harness({
      planRequirements: [requirement],
      initialDraft: rollDraft({
        ability_roll: rollTwo,
        ability_roll_history: [rollOne],
        base_abilities: { str: 16, dex: 14, con: 13, int: 12, wis: 10, cha: 8 },
      }),
    })
    await h.store.open()
    const wrapper = mount(AbilityRollPanel, {
      props: { workbench: h.store, requirement },
      attachTo: document.body,
    })
    const rows = wrapper.findAll('[data-testid="ability-history-row"]')
    expect(rows).toHaveLength(1)
    expect(rows[0]!.text()).toContain('15, 14, 13, 12, 10, 8')
    expect(wrapper.find('[data-testid="ability-history-count"]').text()).toBe(
      t('workbenchAbility.historyCount', { count: 1 }),
    )
    await wrapper.find('[data-testid="ability-abandon"]').trigger('click')
    expect(h.store.draft.value.ability_roll).toMatchObject({
      mode: 'manual',
      values: [16, 14, 13, 12, 10, 8],
    })
    await nextTick()
    expect(wrapper.findAll('[data-testid="ability-history-row"]')).toHaveLength(2)
    wrapper.unmount()
  })

  it('shows the adjusted hint when the assigned scores differ from the roll', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountRoll({ initialDraft: adjustedDraft() })
    expect(wrapper.find('[data-testid="ability-adjusted-hint"]').text()).toBe(t('workbenchAbility.adjustedHint'))
    wrapper.unmount()
  })
})
