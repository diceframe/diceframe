import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import AdvancementRequirementBlock from '../components/AdvancementRequirementBlock.vue'
import WorkbenchLayout from '../components/WorkbenchLayout.vue'
import WorkbenchWorkspace from '../components/WorkbenchWorkspace.vue'
import { useAppLocale } from '@/lib/i18n'
import { harness, resetPlanIds } from './helpers'
import { featRequirement, hpRequirement } from './advancementFixtures'
import type { Evaluation, Issue, Requirement } from '../types.gen'

const TARGET = { kind: 'card' as const, card_id: 'card-1' }

function advancementHarness(over: {
  requirements?: Requirement[]
  evalOver?: Partial<Evaluation>
  initialDraft?: Record<string, unknown>
} = {}) {
  return harness({
    mode: 'advancement',
    target: TARGET,
    targetLevel: 2,
    planRequirements: over.requirements ?? [hpRequirement(), featRequirement()],
    initialDraft: over.initialDraft,
    evalOver: over.evalOver,
  })
}

describe('advancement workbench integration', () => {
  beforeEach(() => {
    resetPlanIds()
    useAppLocale().locale.value = 'zh-CN'
  })

  it('evaluates draft choices against the same plan and target', async () => {
    const h = advancementHarness()
    await h.store.open()
    const planId = h.store.plan.value!.plan_id
    const calls = h.evalCalls.length
    h.store.setDraftField('choices', { hp_method: 'fixed', feat_ref: 'feat:asi' })
    await h.store.flushScheduled()
    expect(h.evalCalls.length).toBeGreaterThan(calls)
    const last = h.evalCalls[h.evalCalls.length - 1]!
    expect(last.plan_id).toBe(planId)
    expect(last.target).toEqual(TARGET)
    expect((last.draft as Record<string, unknown>).choices).toEqual({ hp_method: 'fixed', feat_ref: 'feat:asi' })
  })

  it('does not refetch the plan when only choices change', async () => {
    const h = advancementHarness()
    await h.store.open()
    const plans = h.planCalls.length
    h.store.setDraftField('choices', { hp_method: 'rolled', hp_roll: 5 })
    await h.store.flushScheduled()
    h.store.setDraftField('choices', { feat_ref: 'feat:resilient' })
    await h.store.flushScheduled()
    expect(h.planCalls.length).toBe(plans)
  })

  it('commits when the evaluation is ready and writes lastCommit', async () => {
    const h = advancementHarness({ evalOver: { readiness: 'ready', expected_revision: 2 } })
    await h.store.open()
    h.store.setDraftField('choices', { hp_method: 'fixed' })
    await h.store.flushScheduled()
    expect(h.store.readiness.value).toBe('ready')
    const result = await h.store.commit()
    expect(result).not.toBeNull()
    const body = (h.api.commit as unknown as { mock: { calls: Array<[Record<string, unknown>]> } }).mock.calls[0]![0]
    expect(body.plan_id).toBe(h.store.plan.value!.plan_id)
    expect(body.target).toEqual(TARGET)
    expect(body.expected_revision).toBe(2)
    expect(typeof body.operation_id).toBe('string')
    expect(h.store.lastCommit.value?.plan_id).toBe(body.plan_id)
  })

  it('refuses commit while the evaluation is incomplete', async () => {
    const h = advancementHarness({ evalOver: { readiness: 'incomplete' } })
    await h.store.open()
    h.store.setDraftField('choices', { hp_method: 'fixed' })
    await h.store.flushScheduled()
    expect(await h.store.commit()).toBeNull()
    expect(h.api.commit).not.toHaveBeenCalled()
  })

  it('renders global draft_invalid issues instead of the old read-only banner', async () => {
    const invalid: Issue = { code: 'draft_invalid', severity: 'error', message: 'hp_roll is only valid when hp_method is rolled' }
    const h = advancementHarness({ evalOver: { issues: [invalid], readiness: 'incomplete' } })
    await h.store.open()
    const wrapper = mount(WorkbenchLayout, {
      props: { workbench: h.store },
      attachTo: document.body,
    })
    await nextTick()
    const issues = wrapper.find('[data-testid="advancement-issues"]')
    expect(issues.exists()).toBe(true)
    expect(issues.text()).toContain('hp_roll is only valid when hp_method is rolled')
    expect(wrapper.find('[data-testid="advancement-readonly"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('renders advancement blocks and focuses a requirement by id', async () => {
    const h = advancementHarness()
    await h.store.open()
    const wrapper = mount(WorkbenchWorkspace, {
      props: { workbench: h.store },
      attachTo: document.body,
    })
    await nextTick()
    expect(wrapper.find('[data-testid="advancement-readonly"]').exists()).toBe(false)
    expect(wrapper.findComponent(AdvancementRequirementBlock).exists()).toBe(true)
    expect(wrapper.find('[data-testid="req-block-hp_method"]').attributes('data-requirement-id')).toBe('hp_method')
    await wrapper.setProps({ focusRequirementId: 'feat_ref' })
    await nextTick()
    await nextTick()
    expect(document.activeElement?.getAttribute('data-requirement-id')).toBe('feat_ref')
    wrapper.unmount()
  })

  it('keeps creation mode on IdentityStep and RequirementBlock', async () => {
    const h = harness({ planRequirements: [featRequirement()] })
    await h.store.open()
    const wrapper = mount(WorkbenchWorkspace, {
      props: { workbench: h.store },
      attachTo: document.body,
    })
    await nextTick()
    expect(wrapper.find('[data-testid="identity-step"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="req-block-feat_ref"]').exists()).toBe(true)
    expect(wrapper.findComponent(AdvancementRequirementBlock).exists()).toBe(false)
    expect(wrapper.find('[data-testid="advancement-issues"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
