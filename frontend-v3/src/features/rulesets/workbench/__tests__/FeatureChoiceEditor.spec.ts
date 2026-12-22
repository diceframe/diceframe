import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import FeatureChoiceEditor from '../components/FeatureChoiceEditor.vue'
import { useAppLocale } from '@/lib/i18n'
import { harness } from './helpers'
import { featureRequirement, poolRequirement } from './advancementFixtures'
import type { Requirement } from '../types.gen'

async function mountEditor(requirement: Requirement, initialDraft?: Record<string, unknown>) {
  const h = harness({
    mode: 'advancement',
    target: { kind: 'card', card_id: 'card-1' },
    targetLevel: 3,
    planRequirements: [requirement],
    initialDraft,
  })
  await h.store.open()
  const wrapper = mount(FeatureChoiceEditor, {
    props: { workbench: h.store, requirement },
    attachTo: document.body,
  })
  return { h, wrapper }
}

describe('FeatureChoiceEditor', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('writes plain picks immediately and blocks further picks at the limit', async () => {
    const { h, wrapper } = await mountEditor(featureRequirement())
    await wrapper.find('[data-testid="feature-option-feature:archery"]').trigger('click')
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choices).toEqual([
      { owner: 'class', feature_id: 'fighting_style', choice_id: 'style', selected_refs: ['feature:archery'] },
    ])
    expect(wrapper.find('[data-testid="feature-at-max"]').exists()).toBe(true)
    const defense = wrapper.find('[data-testid="feature-option-feature:defense"]')
    expect(defense.attributes('disabled')).toBeDefined()
    await defense.trigger('click')
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choices).toHaveLength(1)
    await wrapper.find('[data-testid="feature-pick-remove-feature:archery"]').trigger('click')
    await nextTick()
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choices).toBeUndefined()
    wrapper.unmount()
  })

  it('shows the bind selector only for bound options and writes {ref, object_ref}', async () => {
    const { h, wrapper } = await mountEditor(poolRequirement())
    await wrapper.find('[data-testid="feature-option-feature:repelling_blast"]').trigger('click')
    expect(wrapper.find('[data-testid="feature-bind-feature:repelling_blast"]').exists()).toBe(false)
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choices).toEqual([
      { owner: 'class', feature_id: 'invocations', choice_id: 'invocation', selected_refs: ['feature:repelling_blast'] },
    ])
    await wrapper.find('[data-testid="feature-pick-remove-feature:repelling_blast"]').trigger('click')
    await wrapper.find('[data-testid="feature-option-feature:pact_tome"]').trigger('click')
    expect(wrapper.find('[data-testid="feature-bind-feature:pact_tome"]').exists()).toBe(true)
    await wrapper.find('[data-testid="feature-bind-feature:pact_tome"] select').setValue('spell:guidance')
    await nextTick()
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choices).toEqual([
      {
        owner: 'class',
        feature_id: 'invocations',
        choice_id: 'invocation',
        selected_refs: [{ ref: 'feature:pact_tome', object_ref: 'spell:guidance' }],
      },
    ])
    wrapper.unmount()
  })

  it('shows pool owned/total and shortfall counters', async () => {
    const { wrapper } = await mountEditor(poolRequirement())
    expect(wrapper.find('[data-testid="feature-owned"]').text()).toContain('1 / 3')
    expect(wrapper.find('[data-testid="feature-shortfall"]').text()).toContain('1')
    expect(wrapper.find('[data-testid="feature-pick-count"]').text()).toContain('0 / 1')
    wrapper.unmount()
  })

  it('labels replace options with server names and shows binding names', async () => {
    const { wrapper } = await mountEditor(poolRequirement())
    const section = wrapper.find('[data-testid="feature-replace"]')
    expect(section.exists()).toBe(true)
    const dropText = wrapper.find('[data-testid="feature-replace-drop"]').text()
    expect(dropText).toContain('Armor of Shadows')
    expect(dropText).toContain('Pact of the Blade · Hex')
    expect(dropText).not.toContain('feature:')
    const addText = wrapper.find('[data-testid="feature-replace-add"]').text()
    expect(addText).toContain('Agonizing Blast')
    expect(addText).not.toContain('feature:')
    wrapper.unmount()
  })

  it('requires the add binding and clears partial replacements', async () => {
    const { h, wrapper } = await mountEditor(poolRequirement())
    const choicesOf = () => h.store.draft.value.choices as Record<string, unknown>
    await wrapper.find('[data-testid="feature-replace-drop"] select').setValue(
      JSON.stringify(['feature:pact_blade', 'spell:hex']),
    )
    await wrapper.find('[data-testid="feature-replace-add"] select').setValue(
      JSON.stringify(['feature:agonizing_blast', '']),
    )
    expect(choicesOf().feature_choice_replace).toBeUndefined()
    expect(wrapper.find('[data-testid="feature-replace-bind"]').exists()).toBe(true)
    await wrapper.find('[data-testid="feature-replace-bind"] select').setValue('spell:eldritch_blast')
    await nextTick()
    expect(choicesOf().feature_choice_replace).toEqual({
      drop: { ref: 'feature:pact_blade', object_ref: 'spell:hex' },
      add: { ref: 'feature:agonizing_blast', object_ref: 'spell:eldritch_blast' },
    })
    await wrapper.find('[data-testid="feature-replace-clear"]').trigger('click')
    await nextTick()
    expect(choicesOf().feature_choice_replace).toBeUndefined()
    wrapper.unmount()
  })

  it('resets replacement selectors when the draft pair is cleared externally', async () => {
    const { h, wrapper } = await mountEditor(poolRequirement())
    await wrapper.find('[data-testid="feature-replace-drop"] select').setValue(
      JSON.stringify(['feature:armor_of_shadows', '']),
    )
    await wrapper.find('[data-testid="feature-replace-add"] select').setValue(
      JSON.stringify(['feature:agonizing_blast', '']),
    )
    await wrapper.find('[data-testid="feature-replace-bind"] select').setValue('spell:eldritch_blast')
    await nextTick()
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choice_replace).toBeDefined()
    h.store.setDraftField('choices', {})
    await nextTick()
    const drop = wrapper.find('[data-testid="feature-replace-drop"] select').element as HTMLSelectElement
    const add = wrapper.find('[data-testid="feature-replace-add"] select').element as HTMLSelectElement
    expect(drop.value).toBe('')
    expect(add.value).toBe('')
    expect(wrapper.find('[data-testid="feature-replace-bind"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps legacy pools editable and emits inspect events', async () => {
    const legacy = poolRequirement({
      required: false,
      payload: { ...poolRequirement().payload, legacy: true, shortfall: 0 },
    })
    const { h, wrapper } = await mountEditor(legacy)
    expect(wrapper.find('[data-testid="feature-shortfall"]').exists()).toBe(false)
    await wrapper.find('[data-testid="feature-option-feature:repelling_blast"]').trigger('click')
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choices).toHaveLength(1)
    await wrapper.find('[data-testid="feature-inspect-feature:repelling_blast"]').trigger('click')
    expect(wrapper.emitted('inspect-option')).toHaveLength(1)
    wrapper.unmount()
  })
})
