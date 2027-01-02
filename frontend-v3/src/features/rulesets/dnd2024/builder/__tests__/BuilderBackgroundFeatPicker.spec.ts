import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { parseBuilderChoicesResponse } from '../builderTypes'
import BuilderBackgroundFeatPicker from '../BuilderBackgroundFeatPicker.vue'
import BuilderProficienciesStep from '../BuilderProficienciesStep.vue'

function catalog() {
  return parseBuilderChoicesResponse({
    choices: {
      origin_feats: [
        { ref: 'feat:alert', name: 'Alert' },
        { ref: 'feat:savage_attacker', name: 'Savage Attacker' },
      ],
      default_background_feat_ref: 'feat:savage_attacker',
    },
  })
}

describe('BuilderBackgroundFeatPicker', () => {
  it('marks the background default feat selected and emits an override ref', async () => {
    const wrapper = mount(BuilderBackgroundFeatPicker, {
      props: { catalog: catalog(), draft: { background_ref: 'background:soldier' } },
    })
    expect(wrapper.find('[data-testid="background-feat-feat:savage_attacker"]').classes().join(' '))
      .toContain('font-semibold')

    await wrapper.find('[data-testid="background-feat-feat:alert"]').trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['feat:alert'])
  })

  it('clears the override when the default feat is chosen again', async () => {
    const wrapper = mount(BuilderBackgroundFeatPicker, {
      props: {
        catalog: catalog(),
        draft: { background_ref: 'background:soldier', background_feat_ref: 'feat:alert' },
      },
    })
    await wrapper.find('[data-testid="background-feat-feat:savage_attacker"]').trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual([undefined])
  })
})

describe('BuilderProficienciesStep background feat override', () => {
  it('clears guided answers belonging to the previous background feat', async () => {
    const parsed = catalog()
    const wrapper = mount(BuilderProficienciesStep, {
      props: {
        catalog: parsed,
        draft: {
          background_ref: 'background:soldier',
          background_feat_ref: 'feat:magic_initiate_wizard',
          feat_choice_answers: {
            'feat:magic_initiate_wizard': { spellcasting_ability: ['int'] },
          },
        },
      },
    })
    await wrapper.find('[data-testid="background-feat-feat:alert"]').trigger('click')
    expect(wrapper.emitted('set-field')).toEqual(expect.arrayContaining([
      ['background_feat_ref', 'feat:alert'],
      ['feat_choice_answers', {}],
    ]))
  })
})

function proficienciesCatalog() {
  return parseBuilderChoicesResponse({
    choices: {
      origin_feats: [{ ref: 'feat:alert', name: 'Alert' }],
      default_background_feat_ref: 'feat:alert',
      species_feat_count: 1,
      species_feats: [
        { ref: 'feat:alert', name: 'Alert' },
        { ref: 'feat:magic_initiate_wizard', name: 'Magic Initiate' },
      ],
      class_skill_count: 1,
      class_skills: [
        { ref: 'skill:insight', name: 'Insight' },
        { ref: 'skill:perception', name: 'Perception' },
      ],
      species_skill_count: 1,
      species_skills: [{ ref: 'skill:insight', name: 'Insight' }],
    },
  })
}

describe('BuilderProficienciesStep choice consistency', () => {
  it('drops guided feat answers when a species feat is replaced', async () => {
    const wrapper = mount(BuilderProficienciesStep, {
      props: {
        catalog: proficienciesCatalog(),
        draft: {
          background_ref: 'background:acolyte',
          species_feat_refs: ['feat:magic_initiate_wizard'],
          feat_choice_answers: {
            'feat:magic_initiate_wizard': { spellcasting_ability: ['int'] },
          },
        },
      },
    })
    await wrapper.find('[data-testid="species-feat-feat:alert"]').trigger('click')
    expect(wrapper.emitted('set-field')).toEqual(expect.arrayContaining([
      ['species_feat_refs', ['feat:alert']],
      ['feat_choice_answers', {}],
    ]))
  })

  it('keeps the background feat answers when species feats change', async () => {
    const wrapper = mount(BuilderProficienciesStep, {
      props: {
        catalog: proficienciesCatalog(),
        draft: {
          background_ref: 'background:sage',
          background_feat_ref: 'feat:skilled',
          species_feat_refs: ['feat:magic_initiate_wizard'],
          feat_choice_answers: {
            'feat:magic_initiate_wizard': { spellcasting_ability: ['int'] },
            'feat:skilled': { skills: ['skill:arcana'] },
          },
        },
      },
    })
    await wrapper.find('[data-testid="species-feat-feat:magic_initiate_wizard"]').trigger('click')
    const emitted = wrapper.emitted('set-field') || []
    expect(emitted).toEqual(expect.arrayContaining([
      ['species_feat_refs', []],
      ['feat_choice_answers', { 'feat:skilled': { skills: ['skill:arcana'] } }],
    ]))
  })

  it('removes a duplicate species skill when the same class skill is chosen', async () => {
    const wrapper = mount(BuilderProficienciesStep, {
      props: {
        catalog: proficienciesCatalog(),
        draft: {
          class_skill_refs: ['skill:perception'],
          species_skill_refs: ['skill:insight'],
        },
      },
    })
    await wrapper.find('[data-testid="class-skill-skill:insight"]').trigger('click')
    expect(wrapper.emitted('set-field')).toEqual(expect.arrayContaining([
      ['class_skill_refs', ['skill:insight']],
      ['species_skill_refs', []],
    ]))
  })
})

function creationChoicesCatalog() {
  return parseBuilderChoicesResponse({
    choices: {
      backgrounds: [{
        ref: 'background:soldier',
        name: 'Soldier',
        granted_skills: ['Athletics', 'Intimidation'],
        granted_skill_refs: ['skill:athletics', 'skill:intimidation'],
        granted_tools: ['Gaming Set'],
        granted_tool_refs: ['tool:gaming_set'],
      }],
      feature_option_choices: [{
        id: 'feature_choice:class:cleric:divine_order:divine_order_option',
        owner: 'class:cleric',
        feature_id: 'divine_order',
        choice_id: 'divine_order_option',
        name: 'Divine Order',
        count: 1,
        options: [
          { value: 'feature:divine_order_protector', name: 'Protector', available: true },
          { value: 'feature:divine_order_thaumaturge', name: 'Thaumaturge', available: true },
        ],
      }],
      skill_choices: [{
        id: 'feature_choice:class:rogue:expertise:expertise_skills',
        owner: 'class:rogue',
        feature_id: 'expertise',
        choice_id: 'expertise_skills',
        name: 'Expertise',
        count: 2,
        options: [
          { value: 'skill:stealth', name: 'Stealth', available: true },
          { value: 'skill:arcana', name: 'Arcana', available: false, unavailable_reasons: ['not_proficient'] },
        ],
      }],
      language_choices: [{
        id: 'feature_choice:class:rogue:thieves_cant:thieves_cant_language',
        owner: 'class:rogue',
        feature_id: 'thieves_cant',
        choice_id: 'thieves_cant_language',
        name: "Thieves' Cant",
        count: 1,
        options: [
          { value: 'language:elvish', name: 'Elvish', available: true },
        ],
      }],
    },
  })
}

describe('BuilderProficienciesStep background proficiencies and class choice slots', () => {
  it('shows the selected background granted skills and tools as read-only chips', () => {
    const wrapper = mount(BuilderProficienciesStep, {
      props: {
        catalog: creationChoicesCatalog(),
        draft: { background_ref: 'background:soldier' },
      },
    })
    const section = wrapper.find('[data-testid="background-proficiencies"]')
    expect(section.exists()).toBe(true)
    expect(section.text()).toContain('Soldier')
    expect(section.findAll('[data-testid="background-proficiency-skill"]').map(node => node.text()))
      .toEqual(['Athletics', 'Intimidation'])
    expect(section.findAll('[data-testid="background-proficiency-tool"]').map(node => node.text()))
      .toEqual(['Gaming Set'])
    expect(section.findAll('button')).toHaveLength(0)
  })

  it('hides the background proficiency section when no background is selected', () => {
    const wrapper = mount(BuilderProficienciesStep, {
      props: { catalog: creationChoicesCatalog(), draft: {} },
    })
    expect(wrapper.find('[data-testid="background-proficiencies"]').exists()).toBe(false)
  })

  it('renders feature branch, expertise and language slots and commits the chosen option', async () => {
    const wrapper = mount(BuilderProficienciesStep, {
      props: {
        catalog: creationChoicesCatalog(),
        draft: { background_ref: 'background:soldier' },
      },
    })
    const headings = wrapper.findAll('h4').map(node => node.text())
    expect(headings).toEqual(expect.arrayContaining([
      expect.stringContaining('Divine Order'),
      expect.stringContaining('Expertise'),
      expect.stringContaining("Thieves' Cant"),
    ]))

    const blocked = wrapper.find('[data-testid="invocation-opt-skill:arcana"]')
    expect(blocked.attributes('disabled')).toBeDefined()

    await wrapper.find('[data-testid="invocation-opt-feature:divine_order_protector"]').trigger('click')
    expect(wrapper.emitted('set-field')).toEqual([[
      'feature_choices',
      [{
        owner: 'class:cleric',
        feature_id: 'divine_order',
        choice_id: 'divine_order_option',
        selected_refs: ['feature:divine_order_protector'],
      }],
    ]])
  })
})
