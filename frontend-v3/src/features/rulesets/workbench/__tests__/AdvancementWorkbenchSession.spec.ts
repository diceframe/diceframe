import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdvancementWorkbenchSession from '../components/AdvancementWorkbenchSession.vue'
import { useAppLocale } from '@/lib/i18n'
import { harness, makeCommitResult, rejection, resetPlanIds } from './helpers'
import { hpRequirement } from './advancementFixtures'
import type { CommitRequest } from '../types.gen'

const TARGET = { kind: 'seat' as const, game_key: 'g1', user_id: 'u1' }

async function mountSession(over: {
  readiness?: 'incomplete' | 'ready'
  commit?: (req: CommitRequest) => Promise<ReturnType<typeof makeCommitResult>>
  planError?: string
} = {}) {
  const h = harness({
    mode: 'advancement',
    target: TARGET,
    targetLevel: 5,
    planRequirements: [hpRequirement()],
    evalOver: {
      readiness: over.readiness ?? 'ready',
      expected_revision: 7,
      sheet: { sections: [] },
    },
  })
  const planError = over.planError
  if (planError) {
    h.api.plan = vi.fn(async () => {
      throw rejection(planError)
    })
  }
  if (over.commit) {
    h.api.commit = vi.fn(over.commit)
  }
  const wrapper = mount(AdvancementWorkbenchSession, {
    props: {
      ruleId: 'dnd2024_srd',
      contentLocale: 'zh-CN',
      target: TARGET,
      targetLevel: 5,
      api: h.api,
    },
    attachTo: document.body,
  })
  await flushPromises()
  return { h, wrapper }
}

describe('AdvancementWorkbenchSession', () => {
  beforeEach(() => {
    resetPlanIds()
    useAppLocale().locale.value = 'zh-CN'
  })

  it('plans and evaluates against the passed target and target level', async () => {
    const { h, wrapper } = await mountSession()
    expect(h.planCalls).toHaveLength(1)
    expect(h.planCalls[0]).toMatchObject({ mode: 'advancement', target: TARGET, target_level: 5 })
    expect(h.evalCalls).toHaveLength(1)
    expect(h.evalCalls[0]).toMatchObject({ plan_id: expect.any(String), target: TARGET })
    expect(wrapper.find('[data-testid="advancement-workbench-session"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="workbench-layout"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('disables commit until the evaluation is fresh and ready', async () => {
    const incomplete = await mountSession({ readiness: 'incomplete' })
    const blocked = incomplete.wrapper.find('[data-testid="advancement-commit"]')
    expect(blocked.attributes('disabled')).toBeDefined()
    incomplete.wrapper.unmount()

    const ready = await mountSession({ readiness: 'ready' })
    const enabled = ready.wrapper.find('[data-testid="advancement-commit"]')
    expect(enabled.attributes('disabled')).toBeUndefined()
    ready.wrapper.unmount()
  })

  it('commits the evaluated draft and emits the resulting character', async () => {
    const character = { ruleset_character: { build: { level: 5 } }, level: 5 }
    const commitCalls: CommitRequest[] = []
    const { h, wrapper } = await mountSession({
      commit: async (req) => {
        commitCalls.push(req)
        return makeCommitResult(req, { mode: 'advancement', revision: 8, character })
      },
    })
    await wrapper.find('[data-testid="advancement-commit"]').trigger('click')
    await flushPromises()
    expect(commitCalls).toHaveLength(1)
    expect(commitCalls[0]).toMatchObject({
      plan_id: h.evalCalls[0]!.plan_id,
      expected_revision: 7,
      target: TARGET,
    })
    expect(typeof commitCalls[0]!.operation_id).toBe('string')
    expect(wrapper.emitted('applied')?.[0]).toEqual([character])
    wrapper.unmount()
  })

  it('keeps the modal open and shows the localized error when commit is rejected', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountSession({
      commit: async () => {
        throw rejection('stale_revision')
      },
    })
    await wrapper.find('[data-testid="advancement-commit"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('applied')).toBeUndefined()
    expect(wrapper.find('[data-testid="workbench-banner-error"]').text()).toBe(t('workbenchErrors.stale_revision'))
    wrapper.unmount()
  })

  it('shows the localized error and disables commit when planning fails', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountSession({ planError: 'target_not_found' })
    expect(wrapper.find('[data-testid="workbench-banner-error"]').text()).toBe(t('workbenchErrors.target_not_found'))
    expect(wrapper.find('[data-testid="advancement-commit"]').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})
