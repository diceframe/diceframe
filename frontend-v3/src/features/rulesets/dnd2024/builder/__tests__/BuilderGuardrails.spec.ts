import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { parseBuilderChoicesResponse } from '../builderTypes'
import BuilderFightingStylePicker from '../BuilderFightingStylePicker.vue'
import BuilderInvocationChoices from '../BuilderInvocationChoices.vue'
import BuilderProficienciesStep from '../BuilderProficienciesStep.vue'

const mocks = vi.hoisted(() => ({
  builderChoices: vi.fn(),
  plan: vi.fn(),
  evaluate: vi.fn(),
  commit: vi.fn(),
  sheet: vi.fn(),
  roll: vi.fn(),
}))

vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    charactersApi: {
      ...actual.charactersApi,
      builderChoices: (...args: unknown[]) => mocks.builderChoices(...args),
    },
  }
})

vi.mock('@/features/rulesets/workbench/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/rulesets/workbench/api')>()
  return {
    ...actual,
    createWorkbenchApi: () => ({
      plan: (...args: unknown[]) => mocks.plan(...args),
      evaluate: (...args: unknown[]) => mocks.evaluate(...args),
      commit: (...args: unknown[]) => mocks.commit(...args),
      sheet: (...args: unknown[]) => mocks.sheet(...args),
      roll: (...args: unknown[]) => mocks.roll(...args),
    }),
  }
})

import AuthoritativeCharacterBuilder from '../AuthoritativeCharacterBuilder.vue'

describe('Layer 2 UI dead-end guardrails: selected unavailable options remain clickable to deselect', () => {
  it('keeps an unavailable but already-selected feat sub-choice enabled while disabling unselected unavailable options', async () => {
    const catalog = parseBuilderChoicesResponse({
      choices: {
        feat_choices: [
          {
            feat_ref: 'feat:skilled',
            name: 'Skilled',
            specs: [
              {
                id: 'proficiencies',
                name: 'Proficiencies',
                count: 3,
                options: [
                  { value: 'skill:stealth', name: 'Stealth', available: false },
                  { value: 'skill:arcana', name: 'Arcana', available: false },
                  { value: 'skill:history', name: 'History', available: true },
                ],
              },
            ],
          },
        ],
      },
    })

    const wrapper = mount(BuilderProficienciesStep, {
      props: {
        catalog,
        draft: {
          feat_choice_answers: {
            'feat:skilled': { proficiencies: ['skill:stealth'] },
          },
        },
      },
    })

    const selectedUnavailable = wrapper.find('[data-testid="feat-choice-feat:skilled-proficiencies-skill:stealth"]')
    const unselectedUnavailable = wrapper.find('[data-testid="feat-choice-feat:skilled-proficiencies-skill:arcana"]')
    const available = wrapper.find('[data-testid="feat-choice-feat:skilled-proficiencies-skill:history"]')

    expect(selectedUnavailable.attributes('disabled')).toBeUndefined()
    expect(unselectedUnavailable.attributes('disabled')).toBeDefined()
    expect(available.attributes('disabled')).toBeUndefined()

    await selectedUnavailable.trigger('click')
    expect(wrapper.emitted('set-field')).toEqual([
      ['feat_choice_answers.feat:skilled.proficiencies', []],
    ])
  })

  it('keeps an unavailable but already-selected invocation enabled while disabling unselected unavailable invocations', async () => {
    const slot = {
      id: 'feature_choice:class:warlock:eldritch_invocations:invocation',
      owner: 'class:warlock',
      feature_id: 'eldritch_invocations',
      choice_id: 'invocation',
      name: 'Eldritch Invocations',
      count: 1,
      options: [
        { value: 'feature:agonizing_blast', name: 'Agonizing Blast', available: false },
        { value: 'feature:devils_sight', name: 'Devil Sight', available: false },
        { value: 'feature:pact_of_the_blade', name: 'Pact of the Blade', available: true },
      ],
    }

    const wrapper = mount(BuilderInvocationChoices, {
      props: {
        slots: [slot],
        choices: [
          {
            owner: 'class:warlock',
            feature_id: 'eldritch_invocations',
            choice_id: 'invocation',
            selected_refs: ['feature:agonizing_blast'],
          },
        ],
      },
    })

    const selectedUnavailable = wrapper.find('[data-testid="invocation-opt-feature:agonizing_blast"]')
    const unselectedUnavailable = wrapper.find('[data-testid="invocation-opt-feature:devils_sight"]')
    const available = wrapper.find('[data-testid="invocation-opt-feature:pact_of_the_blade"]')

    expect(selectedUnavailable.attributes('disabled')).toBeUndefined()
    expect(unselectedUnavailable.attributes('disabled')).toBeDefined()
    expect(available.attributes('disabled')).toBeUndefined()

    await selectedUnavailable.trigger('click')
    expect(wrapper.emitted('update:choices')).toEqual([[undefined]])
  })
})

describe('Layer 3 BuilderFightingStylePicker & dirty draft self-healing', () => {
  beforeEach(() => {
    mocks.builderChoices.mockReset()
    mocks.plan.mockReset()
    mocks.evaluate.mockReset()
    mocks.plan.mockImplementation(async (req: { draft?: Record<string, unknown> }) => {
      const d = req?.draft || {}
      return {
        plan_id: `plan-${String(d.class_ref || 'none')}`,
        rule_id: 'dnd2024_srd',
        mode: 'creation',
        target_level: 1,
        current_level: null,
        target: null,
        content_version: 'v1',
        projection_revision: 'p1',
        inputs: {
          class_ref: typeof d.class_ref === 'string' && d.class_ref ? d.class_ref : null,
          species_ref: typeof d.species_ref === 'string' && d.species_ref ? d.species_ref : null,
          background_ref: typeof d.background_ref === 'string' && d.background_ref ? d.background_ref : null,
          subclass_ref: null,
        },
        requirements: [],
      }
    })
    mocks.evaluate.mockImplementation(async (req: { plan_id?: string; draft_revision?: number }) => ({
      rule_id: 'dnd2024_srd',
      plan_id: req?.plan_id || 'plan-none',
      draft_revision: req?.draft_revision ?? 1,
      content_version: 'v1',
      projection_revision: 'p1',
      expected_revision: null,
      sheet: { sections: [] },
      diff: null,
      issues: [],
      readiness: 'incomplete',
      ability_status: 'not_applicable',
    }))
  })

  it('selects and clears a fighting style and never locks an unavailable selected style', async () => {
    const options = [
      { ref: 'feat:defense', name: 'Defense', summary: '+1 AC while wearing armor', available: true },
      { ref: 'feat:archery', name: 'Archery', summary: '+2 to ranged attacks', available: false },
    ]
    const wrapper = mount(BuilderFightingStylePicker, {
      props: { options, selectedRef: '' },
    })

    expect(wrapper.find('[data-testid="fighting-style-feat:archery"]').attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="fighting-style-feat:defense"]').trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['feat:defense'])

    await wrapper.setProps({ selectedRef: 'feat:defense' })
    await wrapper.find('[data-testid="fighting-style-feat:defense"]').trigger('click')
    expect(wrapper.emitted('select')?.[1]).toEqual([undefined])

    await wrapper.setProps({ selectedRef: 'feat:archery' })
    expect(wrapper.find('[data-testid="fighting-style-feat:archery"]').attributes('disabled')).toBeUndefined()
    await wrapper.find('[data-testid="fighting-style-feat:archery"]').trigger('click')
    expect(wrapper.emitted('select')?.[2]).toEqual([undefined])
  })

  it('silently prunes stale class_feature_feat_choices when refreshCatalog returns empty fighting_styles', async () => {
    const sharedPresets = [
      {
        id: 'stalwart_guardian',
        name: 'Stalwart Guardian',
        draft: {
          class_ref: 'class:fighter',
          class_feature_feat_choices: { fighting_style: 'feat:defense' },
        },
      },
      {
        id: 'dirty_paladin',
        name: 'Dirty Paladin',
        draft: {
          class_ref: 'class:paladin',
          class_feature_feat_choices: { fighting_style: 'feat:defense' },
        },
      },
    ]
    const sharedClasses = [
      { ref: 'class:fighter', name: 'Fighter' },
      { ref: 'class:paladin', name: 'Paladin' },
    ]
    mocks.builderChoices.mockImplementation(async (_ruleId: string, draft: Record<string, unknown>) => ({
      choices: {
        classes: sharedClasses,
        quick_presets: sharedPresets,
        fighting_styles: draft.class_ref === 'class:fighter'
          ? [{ ref: 'feat:defense', name: 'Defense', available: true }]
          : [],
      },
    }))

    const wrapper = mount(AuthoritativeCharacterBuilder, {
      props: { ruleId: 'dnd2024_srd', language: 'en' },
      global: {
        stubs: {
          PortraitPickerModal: true,
          VoicePicker: true,
          PortraitImage: true,
        },
      },
    })
    await flushPromises()

    // Apply a fighter preset -> fighting style picker appears with feat:defense selected
    await wrapper.find('[data-testid="quick-preset-stalwart_guardian"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="builder-fighting-style"]').exists()).toBe(true)

    // Apply a dirty preset where class is Paladin (fighting_styles: []) yet stale
    // class_feature_feat_choices leaked in -> refreshCatalog must self-heal it.
    await wrapper.find('[data-testid="quick-preset-dirty_paladin"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="builder-fighting-style"]').exists()).toBe(false)
    // Wait for debounced evaluate and inspect the latest draft sent to evaluate/builderChoices
    await new Promise(resolve => setTimeout(resolve, 160))
    await flushPromises()

    const evalCalls = mocks.evaluate.mock.calls
    expect(evalCalls.length).toBeGreaterThan(0)
    const lastEvaluatedDraft = (evalCalls[evalCalls.length - 1]?.[0] as { draft?: Record<string, unknown> })?.draft
    expect(lastEvaluatedDraft?.class_ref).toBe('class:paladin')
    expect(lastEvaluatedDraft?.class_feature_feat_choices).toBeUndefined()

    wrapper.unmount()
  })
})
