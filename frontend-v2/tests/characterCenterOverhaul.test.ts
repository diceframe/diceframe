import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ api: vi.fn(), confirm: vi.fn() }))

vi.mock('../src/api/client', () => ({
  api: mocks.api,
  errorMessage: (cause: unknown) => String((cause as Error)?.message || cause),
}))

vi.mock('../src/composables/useConfirm', () => ({
  useConfirm: () => ({ confirm: mocks.confirm }),
}))

import ProfessionalCharacterCenter from '../src/features/rulesets/ProfessionalCharacterCenter.vue'

const fighterSheet = {
  character_name: '莱因哈特',
  portrait: {},
  hp: 18,
  max_hp: 24,
  attributes: { str: 16, dex: 14, con: 14, int: 10, wis: 12, cha: 8 },
  equipment: [
    { name: '长剑', item_ref: 'item:longsword' },
    { name: '链甲', item_ref: 'item:chain_mail' },
  ],
  ruleset_character: {
    rule_binding: { runtime_id: 'core:dnd2024', content_version: 'srd-5.2' },
    identity: { name: '莱因哈特', species_ref: 'species:human', background_ref: 'background:soldier', alignment: 'lawful_good', size: 'medium' },
    build: { level: 3, class_levels: [{ class_ref: 'class:fighter', level: 3 }] },
    abilities: { str: 16, dex: 14, con: 14, int: 10, wis: 12, cha: 8 },
    resources: { hp: 18, max_hp: 24, hit_dice: { d10: 3 } },
    derived: { armor_class: 18, proficiency_bonus: 2, speed: 30, initiative: 2 },
    proficiencies: {
      saving_throw_refs: ['str', 'con'],
      skill_refs: ['skill:athletics', 'skill:perception'],
      skill_values: { athletics: 7, perception: 3, acrobatics: 3 },
      skill_parts: {
        athletics: { ability: 'str', ability_modifier: 3, contribution: 4 },
        perception: { ability: 'wis', ability_modifier: 1, contribution: 2 },
        acrobatics: { ability: 'dex', ability_modifier: 2, contribution: 1 },
      },
    },
    equipment: { item_refs: ['item:longsword', 'item:chain_mail'] },
    progression: { mode: 'single_class' },
  },
}

describe('PR-7 Professional Character Center overhaul', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    mocks.confirm.mockReset().mockResolvedValue(true)
    mocks.api.mockReset().mockImplementation((path: string) => (
      String(path).endsWith('/rest/options')
        ? Promise.resolve({ ok: true, rest_options: { land_terrain: null, free_cast: [], short_recovery: [] } })
        : String(path).endsWith('/ritual/options')
          ? Promise.resolve({ ok: true, ritual_options: [] })
          : Promise.resolve({ ok: true, character: fighterSheet })
    ))
  })

  it('renders Hero stats, 6 saving throws, authoritative skill_values/skill_parts with expertise, live localized equipment, and hides Spells tab for non-casters', async () => {
    const wrapper = mount(ProfessionalCharacterCenter, {
      props: {
        character: fighterSheet,
        target: 'game',
        gameKey: 'web|g1|bot',
        userId: 'u1',
        ruleId: 'dnd2024_srd',
        language: 'zh-CN',
      },
      global: { stubs: { PortraitPicker: true } },
    })
    await flushPromises()

    const hero = wrapper.get('[data-testid="character-hero"]')
    expect(hero.text()).toContain('莱因哈特')
    expect(hero.text()).toContain('HP 18/24')
    expect(hero.text()).toContain('+2')
    expect(hero.text()).toContain('30 尺')

    // Non-caster sees 4 tabs, NO Spells tab
    expect(wrapper.find('[data-tab="spells"]').exists()).toBe(false)
    expect(wrapper.find('[data-tab="rest"]').exists()).toBe(true)

    // Overview projects 6 saves, 18 skills using authoritative skill_values / skill_parts
    expect(wrapper.get('[data-testid="char-saves-grid"]').findAll('.save-chip')).toHaveLength(6)
    const skills = wrapper.get('[data-testid="char-skills-list"]')
    expect(skills.findAll('.skill-row')).toHaveLength(18)
    const athleticsRow = skills.findAll('.skill-row').find(row => row.text().includes('运动'))
    expect(athleticsRow?.classes()).toContain('expertise')
    expect(athleticsRow?.text()).toContain('★')
    expect(athleticsRow?.text()).toContain('+7')
    const acrobaticsRow = skills.findAll('.skill-row').find(row => row.text().includes('体操'))
    expect(acrobaticsRow?.text()).toContain('+3')

    // Live localized equipment takes precedence over canonical item_refs
    const equipmentText = wrapper.get('[data-testid="char-equipment-list"]').text()
    expect(equipmentText).toContain('长剑')
    expect(equipmentText).toContain('链甲')
    expect(equipmentText).not.toContain('longsword')

    // Quick Rest button jumps directly to Rest tab
    await wrapper.get('[data-testid="hero-go-rest"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-tab="rest"]').classes()).toContain('active')
    expect(wrapper.get('.rest-submit').text()).toContain('确认短休 · +1 小时')
  })

  it('preserves speed 0, protects unsaved edits across live HP refreshes, and confirms discard from any tab or Modal close', async () => {
    const grappledSheet = {
      ...fighterSheet,
      ruleset_character: {
        ...fighterSheet.ruleset_character,
        derived: { ...fighterSheet.ruleset_character.derived, speed: 0 },
      },
    }
    const wrapper = mount(ProfessionalCharacterCenter, {
      props: {
        character: grappledSheet,
        target: 'game',
        gameKey: 'web|g1|bot',
        userId: 'u1',
        ruleId: 'dnd2024_srd',
        language: 'zh-CN',
        initialFocus: 'rest',
      },
      global: { stubs: { PortraitPicker: true } },
    })
    await flushPromises()

    expect(wrapper.get('[data-testid="character-hero"]').text()).toContain('0 尺')

    await wrapper.get('[data-testid="hit-die-inc-d10"]').trigger('click')
    await wrapper.get('[data-testid="hit-die-inc-d10"]').trigger('click')
    expect((wrapper.get('.hit-dice-grid input').element as HTMLInputElement).value).toBe('2')
    await wrapper.get('[data-testid="hit-die-dec-d10"]').trigger('click')
    expect((wrapper.get('.hit-dice-grid input').element as HTMLInputElement).value).toBe('1')

    // Switch to Profile, edit name, verify dirty dot survives live HP update
    await wrapper.get('[data-tab="profile"]').trigger('click')
    await wrapper.get('input[required]').setValue('莱因哈特·改')
    expect(wrapper.find('[data-testid="profile-dirty-dot"]').exists()).toBe(true)

    await wrapper.setProps({
      character: {
        ...grappledSheet,
        hp: 10,
        ruleset_character: {
          ...grappledSheet.ruleset_character,
          resources: { ...grappledSheet.ruleset_character.resources, hp: 10 },
        },
      },
    })
    await flushPromises()
    expect((wrapper.get('input[required]').element as HTMLInputElement).value).toBe('莱因哈特·改')
    expect(wrapper.find('[data-testid="profile-dirty-dot"]').exists()).toBe(true)

    // Tab switch guard（主题化 useConfirm，不再走原生 window.confirm）
    mocks.confirm.mockResolvedValueOnce(false)
    await wrapper.get('[data-tab="overview"]').trigger('click')
    await flushPromises()
    expect(mocks.confirm).toHaveBeenCalledOnce()
    expect(wrapper.get('[data-tab="profile"]').classes()).toContain('active')

    // Exposed confirmDiscard guards Modal close even if rest session moved activeTab
    mocks.confirm.mockResolvedValueOnce(false)
    const vm = wrapper.vm as unknown as { confirmDiscard: () => Promise<boolean> }
    expect(await vm.confirmDiscard()).toBe(false)
    mocks.confirm.mockResolvedValueOnce(true)
    expect(await vm.confirmDiscard()).toBe(true)
  })
})
