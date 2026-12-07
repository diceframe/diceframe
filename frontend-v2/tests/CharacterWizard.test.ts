import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import CharacterWizard from '../src/components/admin/CharacterWizard.vue'
import { i18n } from '../src/i18n'
import type { RuleAttr } from '../src/utils/ruleSchema'

vi.mock('../src/composables/useToast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }),
}))

describe('CharacterWizard equipment damage contract', () => {
  it('keeps a dnd5e damage formula alongside its fixed fallback when submitted', async () => {
    const wrapper = mount(CharacterWizard, {
      global: {
        plugins: [i18n],
        stubs: { PortraitPicker: true, SkillEditor: true, HelpButton: true, GeneratedImageThumbnail: true },
      },
      props: {
        ruleMeta: { rule_id: 'dnd5e', mechanics: 'dnd5e_core' },
        ruleAttrs: [{ key: 'str', name: '力量', min: 3, max: 18 }],
        attrTotal: 60,
      },
    })
    await wrapper.get('input[placeholder]').setValue('骰式角色')
    await wrapper.get('.wizard-actions .primary').trigger('click')
    await wrapper.get('.wizard-actions .primary').trigger('click')
    await wrapper.get('.wizard-actions .primary').trigger('click')
    await wrapper.get('.add-item').trigger('click')
    const row = wrapper.get('.item-row')
    await row.get('.item-name').setValue('长剑')
    await row.get('.item-num').setValue('7')
    await row.get('.item-dice').setValue('1d8')
    await wrapper.get('.wizard-actions .primary').trigger('click')

    const submitted = wrapper.emitted('submit')?.[0]?.[0] as { equipment: Array<Record<string, unknown>> }
    expect(submitted.equipment).toEqual([expect.objectContaining({ damage: 7, damage_dice: '1d8' })])
  })
})

describe('CharacterWizard attribute rules and edge cases', () => {
  const stubs = { PortraitPicker: true, SkillEditor: true, HelpButton: true, GeneratedImageThumbnail: true, VoicePicker: true }

  it('does not block attributeless rules when an imported card carries legacy attributes', async () => {
    const wrapper = mount(CharacterWizard, {
      global: { plugins: [i18n], stubs },
      props: {
        ruleMeta: { rule_id: 'tavern_free', attr_hint: '酒馆模式不需要属性点分配' },
        ruleAttrs: [],
        attrTotal: 0,
        initial: {
          character_name: '旧卡角色',
          attributes: { str: 15, dex: 15, con: 15, int: 10, wis: 10, cha: 10 },
          skills: [],
        },
      },
    })
    await wrapper.get('.wizard-actions .primary').trigger('click')
    expect(wrapper.find('.attr-points').exists()).toBe(false)
    expect(wrapper.find('[data-testid="wizard-roll-attrs"]').exists()).toBe(false)
    expect(wrapper.get('.wizard-actions .primary').attributes('disabled')).toBeUndefined()

    await wrapper.get('.wizard-actions .primary').trigger('click')
    await wrapper.get('.wizard-actions .primary').trigger('click')
    await wrapper.get('.wizard-actions .primary').trigger('click')
    const submitted = wrapper.emitted('submit')?.[0]?.[0] as { attributes: Record<string, number> }
    expect(submitted.attributes).toEqual({})
  })

  it('keeps an imported card\'s attributes when the rule schema never arrives', async () => {
    const attributes = { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 }
    const wrapper = mount(CharacterWizard, {
      global: { plugins: [i18n], stubs },
      props: {
        // 请求失败或还没返回：规则详情是空的，但这不是"规则没有属性"。
        ruleMeta: null,
        ruleAttrs: [],
        attrTotal: 60,
        initial: { character_name: '旧卡角色', attributes, skills: [] },
      },
    })
    for (let step = 0; step < 4; step += 1) await wrapper.get('.wizard-actions .primary').trigger('click')

    const submitted = wrapper.emitted('submit')?.[0]?.[0] as { attributes: Record<string, number> }
    expect(submitted.attributes).toEqual(attributes)
  })

  it('clears stashed imported attributes when an attributeless rule detail arrives', async () => {
    // ruleAttrs 保持同一个空数组引用，只有 ruleMeta 从 null 变成已加载的无属性规则。
    const emptyRuleAttrs: RuleAttr[] = []
    const wrapper = mount(CharacterWizard, {
      global: { plugins: [i18n], stubs },
      props: {
        ruleMeta: null,
        ruleAttrs: emptyRuleAttrs,
        attrTotal: 60,
        initial: {
          character_name: '旧卡角色',
          attributes: { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 },
          skills: [],
        },
      },
    })
    await wrapper.setProps({ ruleMeta: { rule_id: 'tavern_free' }, ruleAttrs: emptyRuleAttrs })

    for (let step = 0; step < 4; step += 1) await wrapper.get('.wizard-actions .primary').trigger('click')
    const submitted = wrapper.emitted('submit')?.[0]?.[0] as { attributes: Record<string, number> }
    expect(submitted.attributes).toEqual({})
  })

  it('treats an empty ruleMeta object as not-yet-loaded and preserves imported attributes', async () => {
    const attributes = { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 }
    const wrapper = mount(CharacterWizard, {
      global: { plugins: [i18n], stubs },
      props: {
        // CharactersView 的初始值就是 {}，不能当作"已加载的无属性规则"。
        ruleMeta: {},
        ruleAttrs: [],
        attrTotal: 60,
        initial: { character_name: '旧卡角色', attributes, skills: [] },
      },
    })

    for (let step = 0; step < 4; step += 1) await wrapper.get('.wizard-actions .primary').trigger('click')
    const submitted = wrapper.emitted('submit')?.[0]?.[0] as { attributes: Record<string, number> }
    expect(submitted.attributes).toEqual(attributes)
  })

  it('recovers cleanly when ruleAttrs arrive asynchronously and allows random legal distribution', async () => {
    const wrapper = mount(CharacterWizard, {
      global: { plugins: [i18n], stubs },
      props: {
        ruleMeta: null,
        ruleAttrs: [],
        attrTotal: 60,
        initial: {
          character_name: '异步规则角色',
          attributes: { str: 15, dex: 15, con: 15, int: 10, wis: 10, cha: 10, legacy_extra: 99 },
          skills: [],
        },
      },
    })
    await wrapper.setProps({
      ruleMeta: { rule_id: 'dnd5e', attribute_points: 72 },
      ruleAttrs: [
        { key: 'str', name: '力量', min: 3, max: 20 },
        { key: 'dex', name: '敏捷', min: 3, max: 20 },
        { key: 'con', name: '体质', min: 3, max: 20 },
        { key: 'int', name: '智力', min: 3, max: 20 },
        { key: 'wis', name: '感知', min: 3, max: 20 },
        { key: 'cha', name: '魅力', min: 3, max: 20 },
      ],
      attrTotal: 72,
    })

    // Step 1 -> Step 2
    await wrapper.get('.wizard-actions .primary').trigger('click')
    expect(wrapper.findAll('.attr-row')).toHaveLength(6)
    expect(wrapper.find('.attr-points.over').exists()).toBe(true)
    expect(wrapper.get('.wizard-actions .primary').attributes('disabled')).toBeDefined()

    // Clicking random legal distribution brings sum within budget and unlocks Next
    await wrapper.get('[data-testid="wizard-roll-attrs"]').trigger('click')
    expect(wrapper.find('.attr-points.over').exists()).toBe(false)
    expect(wrapper.get('.wizard-actions .primary').attributes('disabled')).toBeUndefined()

    await wrapper.get('.wizard-actions .primary').trigger('click')
    await wrapper.get('.wizard-actions .primary').trigger('click')
    await wrapper.get('.wizard-actions .primary').trigger('click')
    const submitted = wrapper.emitted('submit')?.[0]?.[0] as { attributes: Record<string, number> }
    expect(submitted.attributes).not.toHaveProperty('legacy_extra')
    const sum = Object.values(submitted.attributes).reduce((acc, v) => acc + v, 0)
    expect(sum).toBeLessThanOrEqual(72)
  })
})
