import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import RequirementBlock from '../components/RequirementBlock.vue'
import { useAppLocale } from '@/lib/i18n'
import { formatWorkbenchIssue } from '../errors'
import { harness, type HarnessOptions } from './helpers'
import {
  abilitiesRequirement,
  abilityErrorIssue,
  cantripsRequirement,
  classSkillsRequirement,
  equipmentRequirement,
  nameRequirement,
  personaRequirement,
  personaWarningIssue,
  readonlyRequirement,
  speciesChoiceRequirement,
} from './fixtures'
import type { Requirement } from '../types.gen'

async function mountBlock(
  requirement: Requirement,
  over: HarnessOptions = {},
  expanded = false,
) {
  const h = harness({ planRequirements: [requirement], ...over })
  await h.store.open()
  if (expanded) h.store.setDepth('full')
  const wrapper = mount(RequirementBlock, {
    props: { workbench: h.store, requirement },
    attachTo: document.body,
  })
  return { h, wrapper }
}

describe('RequirementBlock', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders title, description, guidance and the required/optional badge', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountBlock(cantripsRequirement())
    const root = wrapper.find('[data-testid="req-block-cantrips"]')
    expect(root.text()).toContain('Cantrips')
    expect(root.text()).toContain('Choose your cantrips.')
    expect(root.text()).toContain('Pick at least one.')
    expect(wrapper.find('[data-testid="req-required"]').text()).toBe(t('workbenchWorkspace.required'))
    wrapper.unmount()

    const optional = await mountBlock({ ...cantripsRequirement(), id: 'cantrips_optional', required: false })
    expect(optional.wrapper.find('[data-testid="req-required"]').text()).toBe(t('workbenchWorkspace.optional'))
    optional.wrapper.unmount()
  })

  it('derives complete/incomplete from the draft rather than server issues', async () => {
    const { t } = useAppLocale()
    const empty = await mountBlock(equipmentRequirement())
    const emptyStatus = empty.wrapper.find('[data-testid="req-status-equipment"]')
    expect(emptyStatus.attributes('data-state')).toBe('incomplete')
    expect(emptyStatus.text()).toBe(t('workbenchWorkspace.incomplete'))
    empty.wrapper.unmount()

    const filled = await mountBlock(equipmentRequirement(), {
      initialDraft: { locale: 'zh-CN', equipment_package_ref: 'equipment_package:scholar' },
    })
    const filledStatus = filled.wrapper.find('[data-testid="req-status-equipment"]')
    expect(filledStatus.attributes('data-state')).toBe('complete')
    expect(filledStatus.text()).toBe(t('workbenchWorkspace.complete'))
    filled.wrapper.unmount()

    const partial = await mountBlock(classSkillsRequirement(), {
      initialDraft: { locale: 'zh-CN', class_skill_refs: ['skill:arcana'] },
    })
    expect(partial.wrapper.find('[data-testid="req-status-class_skills"]').attributes('data-state')).toBe('incomplete')
    partial.wrapper.unmount()
  })

  it('shows the first matching issue as error or warning status text', async () => {
    const { t } = useAppLocale()
    const errored = await mountBlock(abilitiesRequirement(), { evalOver: { issues: [abilityErrorIssue] } })
    const errorStatus = errored.wrapper.find('[data-testid="req-status-abilities"]')
    expect(errorStatus.attributes('data-state')).toBe('error')
    expect(errorStatus.text()).toBe(formatWorkbenchIssue(t, abilityErrorIssue))
    errored.wrapper.unmount()

    const warningIssue = { ...personaWarningIssue, requirement_id: 'persona' }
    const warned = await mountBlock(personaRequirement(), { evalOver: { issues: [warningIssue] } })
    const warningStatus = warned.wrapper.find('[data-testid="req-status-persona"]')
    expect(warningStatus.attributes('data-state')).toBe('warning')
    expect(warningStatus.text()).toBe(formatWorkbenchIssue(t, warningIssue))
    warned.wrapper.unmount()
  })

  it('keeps the guided layer collapsed to recommended plus selected options', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountBlock(cantripsRequirement())
    expect(wrapper.find('[data-testid="option-spell:fire_bolt"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="option-spell:mage_hand"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="option-spell:light"]').exists()).toBe(false)
    const toggle = wrapper.find('[data-testid="req-toggle-cantrips"]')
    expect(toggle.exists()).toBe(true)
    expect(toggle.text()).toBe(t('workbenchPicker.expandAll', { count: 3 }))
    wrapper.unmount()

    const selected = await mountBlock(cantripsRequirement(), {
      initialDraft: { locale: 'zh-CN', class_spell_choices: { cantrip_refs: ['spell:light'] } },
    })
    expect(selected.wrapper.find('[data-testid="option-spell:fire_bolt"]').exists()).toBe(true)
    expect(selected.wrapper.find('[data-testid="option-spell:light"]').exists()).toBe(true)
    expect(selected.wrapper.find('[data-testid="option-spell:mage_hand"]').exists()).toBe(false)
    selected.wrapper.unmount()
  })

  it('toggles the expansion override through the store and swaps the button label', async () => {
    const { t } = useAppLocale()
    const { h, wrapper } = await mountBlock(cantripsRequirement())
    await wrapper.find('[data-testid="req-toggle-cantrips"]').trigger('click')
    expect(h.store.ui.value.overrides.cantrips).toBe(true)
    await nextTick()
    expect(wrapper.find('[data-testid="option-spell:mage_hand"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="option-spell:light"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="req-toggle-cantrips"]').text()).toBe(
      t('workbenchPicker.collapseToRecommended'),
    )
    await wrapper.find('[data-testid="req-toggle-cantrips"]').trigger('click')
    expect(h.store.ui.value.overrides.cantrips).toBe(false)
    await nextTick()
    expect(wrapper.find('[data-testid="option-spell:mage_hand"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('writes a selected spell to its draft path and follows the requirement page', async () => {
    const { h, wrapper } = await mountBlock(cantripsRequirement())
    await wrapper.find('[data-testid="option-spell:fire_bolt"]').trigger('click')
    expect((h.store.draft.value.class_spell_choices as Record<string, unknown>).cantrip_refs).toEqual([
      'spell:fire_bolt',
    ])
    expect(h.store.ui.value.page).toBe('spells')
    wrapper.unmount()
  })

  it('writes single selections as strings and honours choice_id draft paths', async () => {
    const { t } = useAppLocale()
    const single = await mountBlock(equipmentRequirement(), {}, true)
    await single.wrapper.find('[data-testid="option-equipment_package:explorer"]').trigger('click')
    expect(single.h.store.draft.value.equipment_package_ref).toBe('equipment_package:explorer')
    single.wrapper.unmount()

    const choice = await mountBlock(speciesChoiceRequirement())
    expect(choice.wrapper.find('[data-testid="req-guided-hint"]').text()).toBe(t('workbenchPicker.guidedHint'))
    expect(choice.wrapper.find('[data-testid="option-language:elvish"]').exists()).toBe(false)
    await choice.wrapper.find('[data-testid="req-toggle-species_choice:elf_language"]').trigger('click')
    await nextTick()
    await choice.wrapper.find('[data-testid="option-language:elvish"]').trigger('click')
    expect(choice.h.store.draft.value.species_choice_answers).toEqual({ elf_language: 'language:elvish' })
    choice.wrapper.unmount()
  })

  it('does not write past the maximum selection count', async () => {
    const { h, wrapper } = await mountBlock(
      classSkillsRequirement(),
      { initialDraft: { locale: 'zh-CN', class_skill_refs: ['skill:arcana', 'skill:history'] } },
      true,
    )
    const revision = h.store.draftRevision.value
    const blocked = wrapper.find('[data-testid="option-skill:investigation"]')
    expect(blocked.attributes('disabled')).toBeDefined()
    await blocked.trigger('click')
    expect(h.store.draftRevision.value).toBe(revision)
    expect(h.store.draft.value.class_skill_refs).toEqual(['skill:arcana', 'skill:history'])

    await wrapper.find('[data-testid="option-skill:arcana"]').trigger('click')
    expect(h.store.draft.value.class_skill_refs).toEqual(['skill:history'])
    wrapper.unmount()
  })

  it('dispatches abilities, persona, spell and text requirements to their editors', async () => {
    const abilities = await mountBlock(abilitiesRequirement())
    expect(abilities.wrapper.find('[data-testid="ability-generation"]').exists()).toBe(true)
    abilities.wrapper.unmount()

    const persona = await mountBlock(personaRequirement())
    expect(persona.wrapper.find('[data-testid="persona-editor"]').exists()).toBe(true)
    persona.wrapper.unmount()

    const spell = await mountBlock(cantripsRequirement())
    expect(spell.wrapper.find('[data-testid="option-search"]').exists()).toBe(true)
    expect(spell.wrapper.find('[data-testid="option-picker"]').attributes('data-multiple')).toBe('true')
    spell.wrapper.unmount()

    const text = await mountBlock(nameRequirement())
    await text.wrapper.find('[data-testid="req-text-character_name"]').setValue('Mira')
    expect(text.h.store.draft.value.name).toBe('Mira')
    text.wrapper.unmount()
  })

  it('renders read-only previews without write controls when there is no draft path or in advancement mode', async () => {
    const { t } = useAppLocale()
    const readonly = await mountBlock(readonlyRequirement())
    expect(readonly.wrapper.find('[data-testid="req-readonly"]').text()).toBe(
      t('workbenchWorkspace.advancementReadOnly'),
    )
    expect(readonly.wrapper.text()).toContain('Strength +2')
    expect(readonly.wrapper.find('[data-testid="option-picker"]').exists()).toBe(false)
    expect(readonly.wrapper.find('[data-testid="req-toggle-asi_readonly"]').exists()).toBe(false)
    readonly.wrapper.unmount()

    const advancement = await mountBlock(cantripsRequirement(), {
      mode: 'advancement',
      target: { kind: 'card', card_id: 'card-1' },
      targetLevel: 2,
    })
    expect(advancement.wrapper.find('[data-testid="req-readonly"]').exists()).toBe(true)
    expect(advancement.wrapper.text()).toContain('Fire Bolt')
    expect(advancement.wrapper.find('[data-testid="option-search"]').exists()).toBe(false)
    expect(advancement.wrapper.find('[data-testid="option-picker"]').exists()).toBe(false)
    advancement.wrapper.unmount()
  })
})
