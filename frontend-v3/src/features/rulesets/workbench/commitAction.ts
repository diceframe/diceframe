import type { Ref } from 'vue'
import type { WorkbenchApi } from './api'
import { cloneDraft, type WorkbenchDraft } from './draft'
import type { WorkbenchFailure } from './errors'
import { isAbortedError, workbenchFailureOf } from './requestController'
import type { CharacterPlan, CommitRequest, CommitResult, Evaluation, PlanMode, WorkbenchTarget } from './types.gen'
import type { CommitStatus, EvaluationStatus } from './workbenchTypes'

export interface CommitActionContext {
  api: WorkbenchApi
  mode: PlanMode
  target: WorkbenchTarget | null
  draft: Ref<WorkbenchDraft>
  draftRevision: Ref<number>
  plan: Ref<CharacterPlan | null>
  evaluation: Ref<Evaluation | null>
  evaluationStatus: Ref<EvaluationStatus>
  requiresReload: Ref<boolean>
  lastCommit: Ref<CommitResult | null>
  commitStatus: Ref<CommitStatus>
  lastError: Ref<WorkbenchFailure | null>
  now: () => number
  isDisposed: () => boolean
  handlePlanStale: (revision: number, failure: WorkbenchFailure) => Promise<void>
}

function newOperationId(now: () => number): string {
  try {
    const cryptoObj = globalThis.crypto as Crypto | undefined
    if (cryptoObj && typeof cryptoObj.randomUUID === 'function') {
      return `wb_${cryptoObj.randomUUID().replace(/-/g, '')}`
    }
  } catch {
    /* fall through */
  }
  return `wb_${now().toString(16)}${Math.random().toString(16).slice(2, 14)}`
}

/**
 * Commit with the idempotency key reused across retries of the same revision.
 * A successful commit (or a rejected key) clears it so the next submit gets a
 * fresh `operation_id`.
 */
export function createCommitAction(ctx: CommitActionContext): () => Promise<CommitResult | null> {
  const {
    api,
    mode,
    target,
    draft,
    draftRevision,
    plan,
    evaluation,
    evaluationStatus,
    requiresReload,
    lastCommit,
    commitStatus,
    lastError,
    now,
    isDisposed,
    handlePlanStale,
  } = ctx
  let operationId: string | null = null

  return async function commit(): Promise<CommitResult | null> {
    if (isDisposed() || commitStatus.value === 'committing') return null
    const currentPlan = plan.value
    const currentEval = evaluation.value
    if (!currentPlan || !currentEval) return null
    if (evaluationStatus.value !== 'fresh' || requiresReload.value) return null
    if (currentEval.readiness !== 'ready' || currentEval.plan_id !== currentPlan.plan_id) return null
    if (currentEval.draft_revision !== draftRevision.value) return null
    const opId = operationId ?? (operationId = newOperationId(now))
    const request: CommitRequest = {
      plan_id: currentPlan.plan_id,
      operation_id: opId,
      expected_revision: currentEval.expected_revision ?? null,
      draft_revision: draftRevision.value,
      draft: cloneDraft(draft.value),
    }
    if (mode === 'advancement' && target) request.target = target
    commitStatus.value = 'committing'
    try {
      const result = await api.commit(request)
      if (isDisposed()) return null
      lastCommit.value = result
      commitStatus.value = 'committed'
      lastError.value = null
      operationId = null
      return result
    } catch (err) {
      if (isAbortedError(err)) {
        commitStatus.value = 'idle'
        return null
      }
      const failure = workbenchFailureOf(err)
      if (failure.code === 'operation_id_reused') operationId = null
      commitStatus.value = 'error'
      lastError.value = failure
      if (failure.code === 'plan_stale') {
        await handlePlanStale(draftRevision.value, failure)
        if (!isDisposed() && lastError.value === null) commitStatus.value = 'idle'
      }
      return null
    }
  }
}
