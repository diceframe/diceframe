import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ api: vi.fn() }))

vi.mock('../src/api/client', () => ({
  api: mocks.api,
  errorMessage: (cause: unknown) => String((cause as Error)?.message || cause),
}))

import ProfessionalCharacterCenter from '../src/features/rulesets/ProfessionalCharacterCenter.vue'

const fighterSheet = {
  character_name: '莱因哈特',
  portrait: {},
  hp: 18,
  max_hp: 24,
  attributes: { str: 16, dex: 14, con: 14, int: 10, wis: 12, cha: 8 },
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
      expertise_refs: ['skill:athletics'],
    },
    equipment: { item_refs: ['item:longsword', 'item:chain_mail'] },
    progression: { mode: 'single_class' },
  },
}

describe('PR-7 Professional Character Center overhaul', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    mocks.api.mockReset().mockImplementation((path: string) => (
      String(path).endsWith('/rest/options')
        ? Promise.resolve({ ok: true, rest_options: { land_terrain: null, free_cast: [], short_recovery: [] } })
        : String(path).endsWith('/ritual/options')
          ? Promise.resolve({ ok: true, ritual_options: [] })
          : Promise.resolve({ ok: true, character: fighterSheet })
    ))
  })

  it('renders Hero stats, 6 saving throws, 18 skills, equipped gear, and hides Spells tab for non-casters', async () => {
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

    // Overview projects 6 saves, 18 skills (with expertise), and equipped gear
    expect(wrapper.get('[data-testid="char-saves-grid"]').findAll('.save-chip')).toHaveLength(6)
    const skills = wrapper.get('[data-testid="char-skills-list"]')
    expect(skills.findAll('.skill-row')).toHaveLength(18)
    expect(skills.text()).toContain('运动')
    expect(wrapper.get('[data-testid="char-equipment-list"]').text()).toContain('longsword')

    // Quick Rest button jumps directly to Rest tab
    await wrapper.get('[data-testid="hero-go-rest"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-tab="rest"]').classes()).toContain('active')
    expect(wrapper.get('.rest-submit').text()).toContain('确认短休 · +1 小时')
  })

  it('supports Hit Dice stepper controls and unsaved profile dirty guard', async () => {
    const wrapper = mount(ProfessionalCharacterCenter, {
      props: {
        character: fighterSheet,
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

    await wrapper.get('[data-testid="hit-die-inc-d10"]').trigger('click')
    await wrapper.get('[data-testid="hit-die-inc-d10"]').trigger('click')
    expect((wrapper.get('.hit-dice-grid input').element as HTMLInputElement).value).toBe('2')
    await wrapper.get('[data-testid="hit-die-dec-d10"]').trigger('click')
    expect((wrapper.get('.hit-dice-grid input').element as HTMLInputElement).value).toBe('1')

    // Switch to Profile, edit name, verify dirty dot and confirm guard
    await wrapper.get('[data-tab="profile"]').trigger('click')
    await wrapper.get('input[required]').setValue('莱因哈特·改')
    expect(wrapper.find('[data-testid="profile-dirty-dot"]').exists()).toBe(true)

    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    await wrapper.get('[data-tab="overview"]').trigger('click')
    expect(confirmSpy).toHaveBeenCalledOnce()
    expect(wrapper.get('[data-tab="profile"]').classes()).toContain('active')
  })
})
