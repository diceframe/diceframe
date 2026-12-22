import { mount, type VueWrapper } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import PendingSpellRepair from '../components/PendingSpellRepair.vue'
import { useAppLocale } from '@/lib/i18n'
import { pendingSpellRows } from '../advancementHost'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'

function spellRows(): JsonRecord[] {
  return [
    {
      id: 'prepared_spell_count',
      kind: 'spell_selection',
      level: 5,
      expected: 2,
      actual: 1,
      list_key: 'prepared_spell_refs',
      selected_refs: ['spell:sleep'],
      options: [
        { value: 'spell:sleep', name: 'Sleep', level: 1 },
        { value: 'spell:shield', name: 'Shield', level: 1 },
        { value: 'spell:mage_armor', name: 'Mage Armor', level: 1 },
      ],
      reason: 'level 5 expects two prepared spells',
    },
    {
      id: 'spellbook_minimum',
      kind: 'spell_selection',
      level: 5,
      expected: 2,
      actual: 1,
      list_key: 'spellbook_refs',
      selected_refs: ['spell:sleep'],
      options: [
        { value: 'spell:sleep', name: 'Sleep', level: 1 },
        { value: 'spell:shield', name: 'Shield', level: 1 },
        { value: 'spell:mage_armor', name: 'Mage Armor', level: 1 },
      ],
      reason: 'level 5 expects a larger spellbook',
    },
  ]
}

function mountRepair(rows: JsonRecord[] = spellRows(), disabled = false) {
  const holder: { wrapper?: VueWrapper } = {}
  const wrapper = mount(PendingSpellRepair, {
    props: {
      rows: pendingSpellRows(rows),
      disabled,
      modelValue: {} as Record<string, string[]>,
      'onUpdate:modelValue': (value: Record<string, string[]>) => {
        holder.wrapper?.setProps({ modelValue: value })
      },
    },
  })
  holder.wrapper = wrapper
  return wrapper
}

function section(wrapper: VueWrapper, listKey: string) {
  return wrapper.find(`[data-testid="advancement-pending-spell-${listKey}"]`)
}

function option(wrapper: VueWrapper, listKey: string, ref: string) {
  return section(wrapper, listKey).find(`[data-testid="option-${ref}"]`)
}

function lastPicks(wrapper: VueWrapper): Record<string, string[]> {
  const emitted = wrapper.emitted('update:modelValue') ?? []
  return (emitted[emitted.length - 1]?.[0] ?? {}) as Record<string, string[]>
}

describe('PendingSpellRepair', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('shows the recorded spells and the pick counter per list', () => {
    const wrapper = mountRepair()
    expect(section(wrapper, 'prepared_spell_refs').text()).toContain('Sleep')
    expect(section(wrapper, 'prepared_spell_refs').text()).toContain(
      useAppLocale().t('workbenchAdvancement.spellCount', { count: 1, limit: 2 }),
    )
    expect(section(wrapper, 'prepared_spell_refs').find('[data-testid="option-spell:sleep"]').exists()).toBe(false)
    expect(option(wrapper, 'spellbook_refs', 'spell:shield').exists()).toBe(true)
    wrapper.unmount()
  })

  it('narrows prepared picks to the spellbook and prunes them when the book drops a spell', async () => {
    const wrapper = mountRepair()
    expect(option(wrapper, 'prepared_spell_refs', 'spell:shield').exists()).toBe(false)

    await option(wrapper, 'spellbook_refs', 'spell:shield').trigger('click')
    expect(lastPicks(wrapper)).toEqual({ spellbook_refs: ['spell:shield'] })
    expect(option(wrapper, 'prepared_spell_refs', 'spell:shield').exists()).toBe(true)
    expect(option(wrapper, 'prepared_spell_refs', 'spell:mage_armor').exists()).toBe(false)

    await option(wrapper, 'prepared_spell_refs', 'spell:shield').trigger('click')
    expect(lastPicks(wrapper)).toEqual({
      spellbook_refs: ['spell:shield'],
      prepared_spell_refs: ['spell:shield'],
    })

    await option(wrapper, 'spellbook_refs', 'spell:shield').trigger('click')
    expect(lastPicks(wrapper)).toEqual({
      spellbook_refs: [],
      prepared_spell_refs: [],
    })
    wrapper.unmount()
  })

  it('without a pending spellbook row it offers every served option', () => {
    const wrapper = mountRepair(spellRows().slice(0, 1))
    expect(option(wrapper, 'prepared_spell_refs', 'spell:shield').exists()).toBe(true)
    expect(option(wrapper, 'prepared_spell_refs', 'spell:mage_armor').exists()).toBe(true)
    wrapper.unmount()
  })

  it('disables the picker while a repair is in flight', () => {
    const wrapper = mountRepair(spellRows(), true)
    const button = option(wrapper, 'spellbook_refs', 'spell:shield')
    expect(button.attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})
