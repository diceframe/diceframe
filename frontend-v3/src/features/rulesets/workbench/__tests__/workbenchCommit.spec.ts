import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { WorkbenchRequestError } from '../api'
import { draftStorageKey, seenStorageKey } from '../storage'
import {
  harness,
  makeCommitResult,
  makeEvaluation,
  rejection,
  resetPlanIds,
  RULE,
} from './helpers'
import type {
  CommitRequest,
  EvaluateRequest,
  Evaluation,
  Issue,
  SheetResult,
} from '../types.gen'

describe('character workbench commit, sheet and lifecycle', () => {
  beforeEach(() => {
    resetPlanIds()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('blocks commit unless evaluation is fresh and ready, then sends the contract body', async () => {
    const h = harness()
    await h.store.open()
    expect(await h.store.commit()).toBeNull()
    expect(vi.mocked(h.api.commit)).not.toHaveBeenCalled()

    h.api.evaluate = vi.fn(async (req: EvaluateRequest) => makeEvaluation({
      plan_id: req.plan_id,
      draft_revision: req.draft_revision,
      readiness: 'ready',
    }))
    h.store.setDraftField('name', 'Ready')
    await h.store.flushScheduled()
    expect(h.store.readiness.value).toBe('ready')
    expect(h.store.evaluationStatus.value).toBe('fresh')

    const result = await h.store.commit()
    expect(result).not.toBeNull()
    const calls = vi.mocked(h.api.commit).mock.calls
    expect(calls).toHaveLength(1)
    const body = calls[0][0]
    expect(body.plan_id).toBe(h.store.plan.value!.plan_id)
    expect(body.operation_id).toMatch(/^wb_[0-9a-f]+$/)
    expect(body.expected_revision).toBeNull()
    expect(body.draft_revision).toBe(1)
    expect((body.draft as Record<string, unknown>).name).toBe('Ready')
    expect('target' in body).toBe(false)
    expect(h.store.commitStatus.value).toBe('committed')
    expect(h.store.lastCommit.value?.plan_id).toBe(body.plan_id)
    expect(h.store.lastError.value).toBeNull()
    expect(h.store.draftRevision.value).toBe(1)

    h.store.setDraftField('name', 'Changed')
    expect(await h.store.commit()).toBeNull()
    expect(vi.mocked(h.api.commit)).toHaveBeenCalledTimes(1)
  })

  it('sends target and expected_revision for advancement commits', async () => {
    const target = { kind: 'card' as const, card_id: 'card-1' }
    const h = harness({
      mode: 'advancement',
      target,
      targetLevel: 4,
      evalOver: { readiness: 'ready', expected_revision: 3 },
    })
    await h.store.open()
    const result = await h.store.commit()
    expect(result).not.toBeNull()
    const body = vi.mocked(h.api.commit).mock.calls[0][0]
    expect(body.expected_revision).toBe(3)
    expect(body.target).toEqual(target)
    expect(body.plan_id).toBe(h.store.plan.value!.plan_id)
  })

  it('reuses the operation id across retries of the same revision and renews it afterwards', async () => {
    const h = harness({ evalOver: { readiness: 'ready' } })
    await h.store.open()
    const originalCommit = h.api.commit
    const offline = vi.fn(async (_req: CommitRequest) => {
      throw new WorkbenchRequestError({
        code: 'network_error',
        httpStatus: null,
        network: true,
        message: 'offline',
      })
    })
    h.api.commit = offline
    expect(await h.store.commit()).toBeNull()
    expect(h.store.commitStatus.value).toBe('error')
    expect(h.store.lastError.value?.code).toBe('network_error')
    const firstOp = offline.mock.calls[0][0].operation_id

    h.api.commit = originalCommit
    expect(await h.store.commit()).not.toBeNull()
    const okMock = vi.mocked(originalCommit)
    expect(okMock.mock.calls[0][0].operation_id).toBe(firstOp)

    h.store.setDraftField('name', 'Next')
    await h.store.flushScheduled()
    expect(await h.store.commit()).not.toBeNull()
    expect(okMock.mock.calls[1][0].operation_id).not.toBe(firstOp)
  })

  it('drops a reused operation id so the next commit gets a fresh one', async () => {
    const h = harness({ evalOver: { readiness: 'ready' } })
    await h.store.open()
    const reused = vi.fn(async (_req: CommitRequest) => {
      throw rejection('operation_id_reused', { httpStatus: 409 })
    })
    h.api.commit = reused
    expect(await h.store.commit()).toBeNull()
    expect(h.store.lastError.value?.code).toBe('operation_id_reused')
    const firstOp = reused.mock.calls[0][0].operation_id

    const retry = vi.fn(async (req: CommitRequest) => makeCommitResult(req))
    h.api.commit = retry
    expect(await h.store.commit()).not.toBeNull()
    expect(retry.mock.calls[0][0].operation_id).not.toBe(firstOp)
  })

  it('maps commit failures to status and keeps issues for draft_not_ready', async () => {
    const stale = harness({ evalOver: { readiness: 'ready' } })
    await stale.store.open()
    stale.api.commit = vi.fn(async () => {
      throw rejection('stale_revision', { httpStatus: 409 })
    })
    expect(await stale.store.commit()).toBeNull()
    expect(stale.store.commitStatus.value).toBe('error')
    expect(stale.store.lastError.value?.code).toBe('stale_revision')

    const issue: Issue = { code: 'draft_invalid', severity: 'error', field: 'class_ref', message: 'bad' }
    const notReady = harness({ evalOver: { readiness: 'ready' } })
    await notReady.store.open()
    notReady.api.commit = vi.fn(async () => {
      throw rejection('draft_not_ready', { httpStatus: 422, issues: [issue] })
    })
    expect(await notReady.store.commit()).toBeNull()
    expect(notReady.store.commitStatus.value).toBe('error')
    expect(notReady.store.lastError.value?.code).toBe('draft_not_ready')
    expect(notReady.store.lastError.value?.issues).toHaveLength(1)
    expect(notReady.store.lastError.value?.issues[0].field).toBe('class_ref')
  })

  it('auto-recovers a plan_stale commit by refetching the plan and replaying evaluate', async () => {
    const h = harness({ evalOver: { readiness: 'ready' } })
    await h.store.open()
    h.api.commit = vi.fn(async () => {
      throw rejection('plan_stale', { httpStatus: 409 })
    })
    const plansBefore = h.planCalls.length
    expect(await h.store.commit()).toBeNull()
    expect(h.planCalls.length).toBe(plansBefore + 1)
    expect(h.store.lastError.value).toBeNull()
    expect(h.store.evaluationStatus.value).toBe('fresh')
    expect(h.store.commitStatus.value).toBe('idle')
  })

  it('proxies sheet reads and lets request errors keep their issues', async () => {
    const h = harness()
    const sheetResult: SheetResult = {
      rule_id: RULE,
      content_version: 'srd-5.2.1+r5',
      projection_revision: 'rev1',
      ability_status: 'not_applicable',
      sheet: { sections: [] },
    }
    const sheetMock = vi.fn(async (): Promise<SheetResult> => sheetResult)
    h.api.sheet = sheetMock
    const character = { ruleset_character: { id: 'x' } }
    expect(await h.store.loadSheet(character)).toEqual(sheetResult)
    expect(sheetMock).toHaveBeenCalledWith({ character })

    const failure = rejection('draft_not_ready', { httpStatus: 422, issues: [{ code: 'draft_invalid', message: 'bad' }] })
    h.api.sheet = vi.fn(async () => {
      throw failure
    })
    const caught = await h.store.loadSheet({}).catch((err) => err) as WorkbenchRequestError
    expect(caught).toBe(failure)
    expect(caught).toBeInstanceOf(WorkbenchRequestError)
    expect(caught.issues).toHaveLength(1)
  })

  it('flushes persistence on dispose, blocks later mutations and tracks seen flags', async () => {
    const h = harness({ debounceMs: 150 })
    await h.store.open()
    h.store.setDraftField('name', 'Persist')
    h.store.dispose()
    const key = draftStorageKey({ ruleId: RULE, contentLocale: 'zh-CN', scope: 'new' })
    const stored = JSON.parse(h.storage.data.get(key)!) as { draft: Record<string, unknown> }
    expect(stored.draft.name).toBe('Persist')
    expect(h.store.setDraftField('name', 'After')).toBe(false)
    expect(await h.store.commit()).toBeNull()

    expect(h.store.isSeen('card-1')).toBe(false)
    h.store.markSeen('card-1')
    expect(h.store.isSeen('card-1')).toBe(true)
    expect(h.storage.data.get(seenStorageKey('card-1'))).toBe('1')
  })

  it('aborts an in-flight evaluate when disposed', async () => {
    const h = harness()
    await h.store.open()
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
    const running = h.store.requestEvaluate()
    expect(captured).toBeDefined()
    expect(captured!.aborted).toBe(false)
    h.store.dispose()
    expect(captured!.aborted).toBe(true)
    await running
  })
})
