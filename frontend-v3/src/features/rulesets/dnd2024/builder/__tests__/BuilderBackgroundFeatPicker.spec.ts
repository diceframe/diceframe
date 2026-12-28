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
