import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import CharacterOverviewTab from '../src/features/rulesets/character-center/CharacterOverviewTab.vue'

const baseProps = {
  level: 4,
  classLabel: '战士',
  hp: 30,
  maxHp: 30,
  armorClass: 18,
  proficiencyBonus: 2,
  abilities: [],
  saves: [],
  skills: [],
  equipmentItems: [],
  classFeatures: [],
  permanentModifiers: [],
  featureValueText: () => '',
  zh: true,
}

const modifiers = [{
  id: 'pm-1',
  kind: 'item',
  source_ref: 'item:manual_of_bodily_health',
  name: '强身手册（体质）',
  effects: [{
    op: 'modify_ability',
    ability: 'con',
    ability_name: '体质',
    bonus: 2,
    maximum: 30,
    before: 14,
    after: 16,
  }],
  applied_revision: 3,
}]

describe('CharacterOverviewTab permanent modifiers', () => {
  it('renders the source name and localized effect text from the server projection', () => {
    const wrapper = mount(CharacterOverviewTab, {
      props: { ...baseProps, permanentModifiers: modifiers },
    })
    const section = wrapper.get('[data-testid="char-permanent-modifiers"]')
    expect(section.text()).toContain('永久修正')
    expect(section.text()).toContain('强身手册（体质）')
    expect(section.text()).toContain('体质 +2（上限 30）')
  })

  it('renders English effect text and hides the section when there are no modifiers', () => {
    const wrapper = mount(CharacterOverviewTab, {
      props: {
        ...baseProps,
        zh: false,
        permanentModifiers: [{
          ...modifiers[0],
          name: 'Manual of Bodily Health',
          effects: [{ ...modifiers[0].effects[0], ability_name: 'Constitution' }],
        }],
      },
    })
    expect(wrapper.get('[data-testid="char-permanent-modifiers"]').text())
      .toContain('Constitution +2 (max 30)')

    const empty = mount(CharacterOverviewTab, {
      props: { ...baseProps, permanentModifiers: [] },
    })
    expect(empty.find('[data-testid="char-permanent-modifiers"]').exists()).toBe(false)
  })
})
