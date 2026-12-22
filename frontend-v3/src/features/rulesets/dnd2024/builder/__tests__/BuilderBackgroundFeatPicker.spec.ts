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
