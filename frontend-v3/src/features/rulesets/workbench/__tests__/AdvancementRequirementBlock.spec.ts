import { defineComponent, h as createVNode, nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import AdvancementRequirementBlock from '../components/AdvancementRequirementBlock.vue'
import { useAppLocale } from '@/lib/i18n'
import { harness, type HarnessOptions } from './helpers'
import {
  asiRequirement,
  featRequirement,
  freeCastSpellRequirement,
  hpRequirement,
  metamagicReplaceRequirement,
  poolRequirement,
  spellRequirement,
  unsupportedRequirement,
} from './advancementFixtures'
import type { Requirement } from '../types.gen'

async function mountBlock(
  requirement: Requirement,
  over: HarnessOptions & { extraRequirements?: Requirement[] } = {},
) {
  const { extraRequirements, ...rest } = over
  const h = harness({
    mode: 'advancement',
    target: { kind: 'card', card_id: 'card-1' },
    targetLevel: 2,
    planRequirements: [requirement, ...(extraRequirements ?? [])],
    ...rest,
  })
  await h.store.open()
  const wrapper = mount(AdvancementRequirementBlock, {
    props: { workbench: h.store, requirement },
    attachTo: document.body,
  })
  return { h, wrapper }
}

async function mountStack(requirements: Requirement[], over: HarnessOptions = {}) {
  const h = harness({
    mode: 'advancement',
    target: { kind: 'card', card_id: 'card-1' },
    targetLevel: 2,
    planRequirements: requirements,
    ...over,
  })
  await h.store.open()
  const Stack = defineComponent({
    setup() {
      return () => createVNode('div', requirements.map((requirement) => createVNode(
        AdvancementRequirementBlock,
        { key: requirement.id, workbench: h.store, requirement },
      )))
    },
  })
  const wrapper = mount(Stack, { attachTo: document.body })
  return { h, wrapper }
}

describe('AdvancementRequirementBlock', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders the header, required badge, status and toggles override', async () => {
    const { t } = useAppLocale()
    const { h, wrapper } = await mountBlock(featRequirement())
    const root = wrapper.find('[data-testid="req-block-feat_ref"]')
    expect(root.text()).toContain('Feat')
    expect(wrapper.find('[data-testid="req-required"]').text()).toBe(t('workbenchWorkspace.required'))
    expect(wrapper.find('[data-testid="req-status-feat_ref"]').attributes('data-state')).toBe('incomplete')
    await wrapper.find('[data-testid="req-toggle-feat_ref"]').trigger('click')
    expect(h.store.ui.value.overrides.feat_ref).toBe(true)
    wrapper.unmount()
  })

  it('selects a single feat, rolls evaluate, and refuses unavailable options', async () => {
    const { h, wrapper } = await mountBlock(featRequirement())
    const before = wrapper.find('[data-testid="option-feat:locked"]')
    expect(before.attributes('disabled')).toBeDefined()
    expect(before.text()).toContain('Already owned')
    await wrapper.find('[data-testid="option-feat:asi"]').trigger('click')
    await nextTick()
    expect(h.store.draft.value.choices).toMatchObject({ feat_ref: 'feat:asi' })
    await h.store.flushScheduled()
    expect(h.evalCalls.length).toBeGreaterThan(0)
    expect(wrapper.find('[data-testid="req-status-feat_ref"]').attributes('data-state')).toBe('complete')
    wrapper.unmount()
  })

  it('writes auto ability increases on feat pick and clears them for no-grant feats', async () => {
    const feat = featRequirement()
    const { h, wrapper } = await mountBlock(feat, { extraRequirements: [asiRequirement()] })
    await wrapper.find('[data-testid="option-feat:resilient"]').trigger('click')
    await nextTick()
    expect(h.store.draft.value.choices).toMatchObject({
      feat_ref: 'feat:resilient',
      ability_score_increases: { con: 1 },
    })
    await wrapper.find('[data-testid="option-feat:grappler"]').trigger('click')
    await nextTick()
    const choices = h.store.draft.value.choices as Record<string, unknown>
    expect(choices.feat_ref).toBe('feat:grappler')
    expect(choices.ability_score_increases).toBeUndefined()
    wrapper.unmount()
  })

  it('edits ability score increases and respects the point budget', async () => {
    const { h, wrapper } = await mountBlock(asiRequirement())
    expect(wrapper.find('[data-testid="ability-increase"]').exists()).toBe(true)
    await wrapper.find('[data-testid="asi-str"] select').setValue('2')
    expect(h.store.draft.value.choices).toMatchObject({ ability_score_increases: { str: 2 } })
    const revision = h.store.draftRevision.value
    await wrapper.find('[data-testid="asi-dex"] select').setValue('1')
    expect(h.store.draftRevision.value).toBe(revision)
    expect((h.store.draft.value.choices as Record<string, unknown>).ability_score_increases).toEqual({ str: 2 })
    wrapper.unmount()
  })

  it('renders auto ASI read-only and the hint when a feat grants no increase', async () => {
    const auto = await mountStack([featRequirement(), asiRequirement()])
    await auto.wrapper.find('[data-testid="option-feat:resilient"]').trigger('click')
    await nextTick()
    expect(auto.wrapper.find('[data-testid="asi-auto"]').exists()).toBe(true)
    expect(auto.wrapper.find('[data-testid="asi-str"]').exists()).toBe(false)
    auto.wrapper.unmount()

    const none = await mountStack([featRequirement(), asiRequirement()])
    await none.wrapper.find('[data-testid="option-feat:grappler"]').trigger('click')
    await nextTick()
    expect(none.wrapper.find('[data-testid="asi-none"]').exists()).toBe(true)
    expect(none.wrapper.find('[data-testid="asi-str"]').exists()).toBe(false)
    none.wrapper.unmount()
  })

  it('edits spells with group counts and cascades spellbook removals', async () => {
    const initialDraft = {
      locale: 'zh-CN',
      choices: {
        class_spell_choices: {
          cantrip_refs: ['spell:fire_bolt', 'spell:mage_hand', 'spell:light'],
          prepared_spell_refs: ['spell:magic_missile', 'spell:detect_magic'],
          spellbook_refs: ['spell:magic_missile', 'spell:shield', 'spell:detect_magic'],
        },
      },
    }
    const { h, wrapper } = await mountBlock(spellRequirement(), { initialDraft })
    expect(wrapper.find('[data-testid="spell-count-cantrip"]').text()).toContain('3 / 3')
    expect(wrapper.find('[data-testid="spell-count-prepared"]').text()).toContain('2 / 2')
    expect(wrapper.find('[data-testid="spell-book-hint"]').text()).toContain('1')
    await wrapper.find('[data-testid="spell-spellbook"] [data-testid="option-spell:detect_magic"]').trigger('click')
    await nextTick()
    const block = (h.store.draft.value.choices as Record<string, unknown>).class_spell_choices as Record<string, unknown>
    expect(block.spellbook_refs).toEqual(['spell:magic_missile', 'spell:shield'])
    expect(block.prepared_spell_refs).toEqual(['spell:magic_missile'])
    wrapper.unmount()
  })

  it('writes and clears free-cast slot choices', async () => {
    const { h, wrapper } = await mountBlock(freeCastSpellRequirement())
    expect(wrapper.find('[data-testid="spell-free-cast"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="free-cast-slot_fixed"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="spell-grants"]').exists()).toBe(true)
    const select = wrapper.find('[data-testid="free-cast-slot_1"] select')
    expect((select.element as HTMLSelectElement).value).toBe('')
    expect(wrapper.find('[data-testid="free-cast-label-slot_1"]').text()).toContain('Ray of Frost')
    await select.setValue('spell:light')
    let choices = h.store.draft.value.choices as Record<string, unknown>
    expect((choices.class_spell_choices as Record<string, unknown>).free_cast).toEqual({ slot_1: { spell: 'spell:light' } })
    expect((select.element as HTMLSelectElement).value).toBe('spell:light')
    await select.setValue('')
    choices = h.store.draft.value.choices as Record<string, unknown>
    expect((choices.class_spell_choices as Record<string, unknown>).free_cast).toBeUndefined()
    expect((select.element as HTMLSelectElement).value).toBe('')
    expect(wrapper.find('[data-testid="free-cast-label-slot_1"]').text()).toContain('Ray of Frost')
    wrapper.unmount()
  })

  it('requires a bind selection before writing bound feature picks', async () => {
    const { h, wrapper } = await mountBlock(poolRequirement())
    const option = wrapper.find('[data-testid="feature-option-feature:agonizing_blast"]')
    await option.trigger('click')
    expect(wrapper.find('[data-testid="feature-bind-feature:agonizing_blast"]').exists()).toBe(true)
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choices).toBeUndefined()
    expect(wrapper.find('[data-testid="feature-bind-reason-feature:agonizing_blast"]').text()).toContain('Already bound')
    await wrapper.find('[data-testid="feature-bind-feature:agonizing_blast"] select').setValue('spell:eldritch_blast')
    await nextTick()
    expect((h.store.draft.value.choices as Record<string, unknown>).feature_choices).toEqual([
      {
        owner: 'class',
        feature_id: 'invocations',
        choice_id: 'invocation',
        selected_refs: [{ ref: 'feature:agonizing_blast', object_ref: 'spell:eldritch_blast' }],
      },
    ])
    wrapper.unmount()
  })

  it('writes pool replacement only after both sides and binding are chosen', async () => {
    const { h, wrapper } = await mountBlock(poolRequirement())
    const choicesOf = () => h.store.draft.value.choices as Record<string, unknown>
    await wrapper.find('[data-testid="feature-replace-drop"] select').setValue(
      JSON.stringify(['feature:armor_of_shadows', '']),
    )
    expect(choicesOf().feature_choice_replace).toBeUndefined()
    await wrapper.find('[data-testid="feature-replace-add"] select').setValue(
      JSON.stringify(['feature:agonizing_blast', '']),
    )
    expect(choicesOf().feature_choice_replace).toBeUndefined()
    expect(wrapper.find('[data-testid="feature-replace-bind"]').exists()).toBe(true)
    await wrapper.find('[data-testid="feature-replace-bind"] select').setValue('spell:eldritch_blast')
    await nextTick()
    expect(choicesOf().feature_choice_replace).toEqual({
      drop: 'feature:armor_of_shadows',
      add: { ref: 'feature:agonizing_blast', object_ref: 'spell:eldritch_blast' },
    })
    await wrapper.find('[data-testid="feature-replace-clear"]').trigger('click')
    await nextTick()
    expect(choicesOf().feature_choice_replace).toBeUndefined()
    wrapper.unmount()
  })

  it('stores metamagic replacement only once both sides are selected', async () => {
    const { h, wrapper } = await mountBlock(metamagicReplaceRequirement())
    const choicesOf = () => h.store.draft.value.choices as Record<string, unknown>
    await wrapper.find('[data-testid="metamagic-replace-drop"] select').setValue('careful_spell')
    expect(choicesOf().metamagic_replace).toBeUndefined()
    await wrapper.find('[data-testid="metamagic-replace-add"] select').setValue('empowered_spell')
    await nextTick()
    expect(choicesOf().metamagic_replace).toEqual({ drop: 'careful_spell', add: 'empowered_spell' })
    wrapper.unmount()
  })

  it('resets metamagic replacement selectors when the draft pair is cleared externally', async () => {
    const { h, wrapper } = await mountBlock(metamagicReplaceRequirement())
    await wrapper.find('[data-testid="metamagic-replace-drop"] select').setValue('careful_spell')
    await wrapper.find('[data-testid="metamagic-replace-add"] select').setValue('empowered_spell')
    await nextTick()
    h.store.setDraftField('choices', {})
    await nextTick()
    const drop = wrapper.find('[data-testid="metamagic-replace-drop"] select').element as HTMLSelectElement
    const add = wrapper.find('[data-testid="metamagic-replace-add"] select').element as HTMLSelectElement
    expect(drop.value).toBe('')
    expect(add.value).toBe('')
    wrapper.unmount()
  })

  it('edits HP method, rejects invalid rolls and clears hp_roll for fixed', async () => {
    const { h, wrapper } = await mountBlock(hpRequirement())
    const choicesOf = () => h.store.draft.value.choices as Record<string, unknown>
    expect(wrapper.find('[data-testid="hp-fixed-value"]').text()).toContain('6')
    expect(wrapper.find('[data-testid="hp-roll"]').exists()).toBe(false)
    await wrapper.find('[data-testid="hp-method-rolled"]').trigger('click')
    expect(choicesOf().hp_method).toBe('rolled')
    const roll = wrapper.find('[data-testid="hp-roll"]')
    await roll.setValue('12')
    expect(choicesOf().hp_roll).toBeUndefined()
    expect(wrapper.find('[data-testid="hp-roll-invalid"]').exists()).toBe(true)
    await roll.setValue('7')
    await nextTick()
    expect(choicesOf().hp_roll).toBe(7)
    expect(wrapper.find('[data-testid="hp-roll-invalid"]').exists()).toBe(false)
    await wrapper.find('[data-testid="hp-method-fixed"]').trigger('click')
    expect(choicesOf()).toEqual({ hp_method: 'fixed' })
    wrapper.unmount()
  })

  it('visually collapses requirement details while keeping the editor usable', async () => {
    const requirement = featRequirement()
    requirement.description = 'Pick a feat you qualify for.'
    requirement.guidance = 'You gain its benefits immediately.'
    const { h, wrapper } = await mountBlock(requirement)
    const toggle = wrapper.find('[data-testid="req-toggle-feat_ref"]')
    const details = wrapper.find('[data-testid="req-details-feat_ref"]')
    expect(toggle.element.tagName).toBe('BUTTON')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(toggle.attributes('aria-controls')).toBe('req-details-feat_ref')
    expect(wrapper.find('[data-testid="req-block-feat_ref"]').attributes('data-expanded')).toBe('false')
    expect((details.element as HTMLElement).style.display).toBe('none')
    expect(wrapper.find('[data-testid="option-feat:asi"]').exists()).toBe(true)

    const element = toggle.element as HTMLElement
    element.focus()
    expect(document.activeElement).toBe(element)
    await toggle.trigger('click')
    expect(h.store.ui.value.overrides.feat_ref).toBe(true)
    expect(toggle.attributes('aria-expanded')).toBe('true')
    expect(wrapper.find('[data-testid="req-block-feat_ref"]').attributes('data-expanded')).toBe('true')
    expect((details.element as HTMLElement).style.display).not.toBe('none')
    expect(details.text()).toContain('Pick a feat')
    expect(wrapper.find('[data-testid="option-feat:asi"]').exists()).toBe(true)
    expect(document.activeElement).toBe(element)

    await toggle.trigger('click')
    expect(h.store.ui.value.overrides.feat_ref).toBe(false)
    wrapper.unmount()
  })

  it('renders unknown requirements read-only without write controls', async () => {
    const unknown = await mountBlock(unsupportedRequirement())
    expect(unknown.wrapper.find('[data-testid="req-unsupported"]').exists()).toBe(true)
    const revision = unknown.h.store.draftRevision.value
    expect(unknown.wrapper.find('[data-testid="option-a"]').exists()).toBe(false)
    expect(unknown.h.store.draftRevision.value).toBe(revision)
    expect(unknown.wrapper.find('[data-testid="req-status-mystery"]').attributes('data-state')).toBe('incomplete')
    unknown.wrapper.unmount()
  })
})
