import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { WorkbenchRequestError } from '../api'
import { planInputs, type WorkbenchDraft } from '../draft'
import {
  harness,
  makeEvaluation,
  makePlan,
  planIdFor,
  resetPlanIds,
  rejection,
} from './helpers'
import type { CharacterPlan, EvaluateRequest, Evaluation, PlanRequest } from '../types.gen'

describe('character workbench request sequencing', () => {
  beforeEach(() => {
    resetPlanIds()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('drops late evaluate responses whose echo no longer matches', async () => {
    const h = harness()
    await h.store.open()
    const original = h.api.evaluate
    h.api.evaluate = vi.fn(async (req: EvaluateRequest) => makeEvaluation({
      plan_id: req.plan_id,
      draft_revision: req.draft_revision - 1,
    }))
    h.store.setDraftField('name', 'LateRevision')
    await h.store.flushScheduled()
    expect(h.store.evaluationStatus.value).toBe('stale')
    expect(h.store.evaluation.value?.draft_revision).toBe(0)

    h.api.evaluate = vi.fn(async (req: EvaluateRequest) => makeEvaluation({
      plan_id: 'f'.repeat(64),
      draft_revision: req.draft_revision,
    }))
    h.store.setDraftField('name', 'LatePlan')
    await h.store.flushScheduled()
    expect(h.store.evaluationStatus.value).toBe('stale')
    expect(h.store.evaluation.value?.draft_revision).toBe(0)

    h.api.evaluate = original
    h.store.setDraftField('name', 'Fresh')
    await h.store.flushScheduled()
    expect(h.store.evaluationStatus.value).toBe('fresh')
    expect(h.store.evaluation.value?.draft_revision).toBe(3)
  })

  it('aborts the in-flight evaluate when a new draft mutation arrives', async () => {
    const h = harness()
    await h.store.open()
    const original = h.api.evaluate
    let captured: AbortSignal | undefined
    h.api.evaluate = vi.fn((_req: EvaluateRequest, signal?: AbortSignal) => {
      captured = signal
      return new Promise<Evaluation>((_, reject) => {
        signal?.addEventListener('abort', () => {
          const err = new Error('aborted')
          err.name = 'AbortError'
          reject(err)
        })
      })
    })
    h.store.setDraftField('name', 'First')
    const running = h.store.requestEvaluate()
    expect(captured).toBeDefined()
    expect(captured!.aborted).toBe(false)
    h.store.setDraftField('name', 'Second')
    expect(captured!.aborted).toBe(true)
    h.api.evaluate = original
    await running
    await h.store.flushScheduled()
    expect(h.store.evaluationStatus.value).toBe('fresh')
    expect(h.store.evaluation.value?.draft_revision).toBe(2)
  })

  it('refetches the plan only when a plan-affecting field changes', async () => {
    const h = harness()
    await h.store.open()
    expect(h.planCalls).toHaveLength(1)
    h.store.setDraftField('ability_method', 'rolled')
    await h.store.flushScheduled()
    expect(h.planCalls).toHaveLength(1)
    h.store.setPersonaField('flaws', 'Reckless')
    await h.store.flushScheduled()
    expect(h.planCalls).toHaveLength(1)
    h.store.setDraftField('class_skill_refs', ['skill:arcana'])
    await h.store.flushScheduled()
    expect(h.planCalls).toHaveLength(1)
    h.store.setDraftField('class_ref', 'class:wizard')
    await h.store.flushScheduled()
    expect(h.planCalls).toHaveLength(2)
    expect((h.planCalls[1].draft as Record<string, unknown>).class_ref).toBe('class:wizard')
    const lastEval = h.evalCalls[h.evalCalls.length - 1]
    expect(lastEval.plan_id).toBe(h.store.plan.value!.plan_id)
    expect(h.store.evaluationStatus.value).toBe('fresh')
  })

  it('refetches the plan when features.subclass_ref changes in advancement', async () => {
    const target = { kind: 'card' as const, card_id: 'card-1' }
    const h = harness({ mode: 'advancement', target, targetLevel: 4 })
    await h.store.open()
    expect(h.planCalls).toHaveLength(1)
    h.store.setDraftField('features.subclass_ref', 'subclass:champion')
    await h.store.flushScheduled()
    expect(h.planCalls).toHaveLength(2)
    expect(h.store.plan.value?.inputs.subclass_ref).toBe('subclass:champion')
  })

  it('discards an in-flight plan whose inputs no longer match and refetches once', async () => {
    vi.useFakeTimers()
    const h = harness()
    await h.store.open()
    let releaseFirst!: () => void
    let firstDraft: WorkbenchDraft | null = null
    let calls = 0
    h.api.plan = vi.fn((req: PlanRequest) => {
      calls += 1
      const draft = req.draft as WorkbenchDraft
      if (calls === 1) {
        firstDraft = draft
        return new Promise<CharacterPlan>((resolve) => {
          releaseFirst = () => {
            const inputs = { ...planInputs(firstDraft!) } as Record<string, unknown>
            resolve(makePlan({ plan_id: planIdFor(inputs), inputs }))
          }
        })
      }
      const inputs = { ...planInputs(draft) } as Record<string, unknown>
      return Promise.resolve(makePlan({ plan_id: planIdFor(inputs), inputs }))
    })
    h.store.setDraftField('class_ref', 'class:wizard')
    const flushing = h.store.flushScheduled()
    await Promise.resolve()
    expect(calls).toBe(1)
    h.store.setDraftField('species_ref', 'species:elf')
    h.store.setDraftField('class_ref', 'class:fighter')
    expect(calls).toBe(1)
    releaseFirst()
    await flushing
    expect(calls).toBe(2)
    expect(h.store.plan.value?.inputs).toEqual({
      class_ref: 'class:fighter',
      species_ref: 'species:elf',
      background_ref: null,
      subclass_ref: null,
    })
    const wizardPlanId = planIdFor({
      class_ref: 'class:wizard',
      species_ref: null,
      background_ref: null,
      subclass_ref: null,
    })
    expect(h.evalCalls.some((call) => call.plan_id === wizardPlanId)).toBe(false)
    expect(h.evalCalls[h.evalCalls.length - 1].plan_id).toBe(h.store.plan.value!.plan_id)
    expect(h.store.evaluationStatus.value).toBe('fresh')
    h.store.dispose()
  })

  it('auto-recovers from plan_stale by refetching the plan and replaying evaluate once', async () => {
    const h = harness()
    await h.store.open()
    let attempts = 0
    h.api.evaluate = vi.fn(async (req: EvaluateRequest) => {
      attempts += 1
      if (attempts === 1) throw rejection('plan_stale', { httpStatus: 409 })
      return makeEvaluation({ plan_id: req.plan_id, draft_revision: req.draft_revision })
    })
    const plansBefore = h.planCalls.length
    h.store.setDraftField('name', 'Aria')
    await h.store.flushScheduled()
    expect(h.planCalls.length).toBe(plansBefore + 1)
    expect(attempts).toBe(2)
    expect(h.store.evaluationStatus.value).toBe('fresh')
    expect(h.store.lastError.value).toBeNull()
  })

  it('stops after a single plan_stale retry per draftRevision and keeps the draft', async () => {
    const h = harness()
    await h.store.open()
    h.api.evaluate = vi.fn(async () => {
      throw rejection('plan_stale', { httpStatus: 409 })
    })
    const plansBefore = h.planCalls.length
    h.store.setDraftField('name', 'Aria')
    await h.store.flushScheduled()
    expect(h.store.evaluationStatus.value).toBe('error')
    expect(h.store.lastError.value?.code).toBe('plan_stale')
    expect(h.store.lastError.value?.httpStatus).toBe(409)
    expect(h.planCalls.length).toBe(plansBefore + 1)
    expect(h.store.draftRevision.value).toBe(1)
    expect(h.store.draft.value.name).toBe('Aria')
  })

  it('flags requiresReload on content_version_mismatch and forces a fresh plan on refresh', async () => {
    const h = harness()
    await h.store.open()
    const original = h.api.evaluate
    h.api.evaluate = vi.fn(async () => {
      throw rejection('content_version_mismatch', { httpStatus: 409 })
    })
    h.store.setDraftField('name', 'Reload')
    await h.store.flushScheduled()
    expect(h.store.evaluationStatus.value).toBe('error')
    expect(h.store.requiresReload.value).toBe(true)
    expect(h.store.lastError.value?.code).toBe('content_version_mismatch')
    expect(h.planCalls).toHaveLength(1)

    h.api.evaluate = original
    await h.store.refresh()
    expect(h.planCalls).toHaveLength(2)
    expect(h.store.requiresReload.value).toBe(false)
    expect(h.store.evaluationStatus.value).toBe('fresh')
    expect(h.store.lastError.value).toBeNull()
  })

  it('keeps the previous evaluation on network errors and recovers on refresh without refetching the plan', async () => {
    const h = harness()
    await h.store.open()
    const previous = h.store.evaluation.value
    const original = h.api.evaluate
    h.api.evaluate = vi.fn(async () => {
      throw new WorkbenchRequestError({
        code: 'network_error',
        httpStatus: null,
        network: true,
        message: 'offline',
      })
    })
    h.store.setDraftField('name', 'Offline')
    await h.store.flushScheduled()
    expect(h.store.evaluationStatus.value).toBe('error')
    expect(h.store.lastError.value?.code).toBe('network_error')
    expect(h.store.lastError.value?.httpStatus).toBeNull()
    expect(h.store.evaluation.value).toBe(previous)

    h.api.evaluate = original
    await h.store.refresh()
    expect(h.planCalls).toHaveLength(1)
    expect(h.store.evaluationStatus.value).toBe('fresh')
    expect(h.store.lastError.value).toBeNull()
    expect(h.store.evaluation.value?.draft_revision).toBe(1)
  })
})
