import type { Ref } from 'vue'
import { WorkbenchRequestError, type WorkbenchApi } from './api'
import {
  cloneDraft,
  normalizePlanInputs,
  planInputs,
  samePlanInputs,
  type WorkbenchDraft,
} from './draft'
import type { WorkbenchFailure } from './errors'
import type {
  CharacterPlan,
  EvaluateRequest,
  Evaluation,
  PlanMode,
  PlanRequest,
  WorkbenchTarget,
} from './types.gen'
import type { EvaluationStatus, PlanStatus } from './workbenchTypes'

export function workbenchFailureOf(err: unknown): WorkbenchFailure {
  if (err instanceof WorkbenchRequestError) {
    return {
      code: err.code,
      httpStatus: err.httpStatus,
      issues: err.issues,
      contractVersion: err.contractVersion,
      message: err.message,
    }
  }
  return {
    code: 'unknown',
    httpStatus: null,
    issues: [],
    contractVersion: null,
    message: err instanceof Error ? err.message : String(err),
  }
}

export function isAbortedError(err: unknown): boolean {
  if (err instanceof WorkbenchRequestError) return err.aborted
  return err instanceof Error && err.name === 'AbortError'
}

export interface RequestControllerContext {
  api: WorkbenchApi
  mode: PlanMode
  target: WorkbenchTarget | null
  targetLevel: number | null
  draft: Ref<WorkbenchDraft>
  draftRevision: Ref<number>
  plan: Ref<CharacterPlan | null>
  planStatus: Ref<PlanStatus>
  evaluation: Ref<Evaluation | null>
  evaluationStatus: Ref<EvaluationStatus>
  lastError: Ref<WorkbenchFailure | null>
  requiresReload: Ref<boolean>
  debounceMs: number
  isDisposed: () => boolean
}

export interface RequestController {
  refreshPlan(): Promise<boolean>
  refresh(): Promise<void>
  requestEvaluate(): Promise<void>
  scheduleEvaluate(): void
  flushScheduledEvaluate(): Promise<void>
  handlePlanStale(revision: number, failure: WorkbenchFailure): Promise<void>
  abortEvaluate(): void
  cancel(): void
}

export function createRequestController(ctx: RequestControllerContext): RequestController {
  const {
    api,
    mode,
    target,
    targetLevel,
    draft,
    draftRevision,
    plan,
    planStatus,
    evaluation,
    evaluationStatus,
    lastError,
    requiresReload,
    debounceMs,
    isDisposed,
  } = ctx

  let evalTimer: ReturnType<typeof setTimeout> | null = null
  let evaluateScheduled = false
  let planInFlight: Promise<boolean> | null = null
  let planQueued = false
  let planAbort: AbortController | null = null
  let planSeq = 0
  let evaluateAbort: AbortController | null = null
  let evaluateSeq = 0
  let planRetryRevision = -1

  function planRequestFor(snapshot: WorkbenchDraft): PlanRequest {
    if (mode === 'advancement') {
      return { mode: 'advancement', draft: snapshot, target_level: targetLevel, target: target ?? undefined }
    }
    return { mode: 'creation', draft: snapshot, target_level: 1 }
  }

  async function requestPlanOnce(): Promise<boolean> {
    const controller = new AbortController()
    planAbort?.abort()
    planAbort = controller
    const seq = ++planSeq
    planStatus.value = 'loading'
    try {
      const result = await api.plan(planRequestFor(cloneDraft(draft.value)), controller.signal)
      if (isDisposed() || seq !== planSeq || controller.signal.aborted) return false
      if (!samePlanInputs(normalizePlanInputs(result.inputs), planInputs(draft.value))) {
        planQueued = true
        return false
      }
      plan.value = result
      planStatus.value = 'fresh'
      return true
    } catch (err) {
      if (isAbortedError(err) || seq !== planSeq) return false
      planStatus.value = 'error'
      lastError.value = workbenchFailureOf(err)
      return false
    } finally {
      if (planAbort === controller) planAbort = null
    }
  }

  function refreshPlan(): Promise<boolean> {
    if (isDisposed()) return Promise.resolve(false)
    if (planInFlight) {
      planQueued = true
      return planInFlight
    }
    const run = (async (): Promise<boolean> => {
      let ok = await requestPlanOnce()
      while (planQueued && !isDisposed()) {
        planQueued = false
        ok = await requestPlanOnce()
      }
      planQueued = false
      return ok
    })()
    const tracked = run.finally(() => {
      planInFlight = null
    })
    planInFlight = tracked
    return tracked
  }

  async function handlePlanStale(revision: number, failure: WorkbenchFailure): Promise<void> {
    if (isDisposed()) return
    if (planRetryRevision === revision) {
      evaluationStatus.value = 'error'
      lastError.value = failure
      return
    }
    planRetryRevision = revision
    const ok = await refreshPlan()
    if (isDisposed()) return
    if (!ok) {
      evaluationStatus.value = 'error'
      if (!lastError.value) lastError.value = failure
      return
    }
    if (draftRevision.value !== revision) return
    await evaluateNow()
  }

  async function evaluateNow(): Promise<void> {
    if (isDisposed()) return
    const currentPlan = plan.value
    if (!currentPlan) return
    const revision = draftRevision.value
    const controller = new AbortController()
    evaluateAbort?.abort()
    evaluateAbort = controller
    const seq = ++evaluateSeq
    evaluationStatus.value = 'pending'
    const request: EvaluateRequest = {
      plan_id: currentPlan.plan_id,
      draft_revision: revision,
      draft: cloneDraft(draft.value),
    }
    if (mode === 'advancement' && target) request.target = target
    try {
      const result = await api.evaluate(request, controller.signal)
      if (isDisposed() || seq !== evaluateSeq || controller.signal.aborted) return
      if (result.plan_id !== plan.value?.plan_id || result.draft_revision !== draftRevision.value) {
        if (evaluationStatus.value === 'pending') evaluationStatus.value = 'stale'
        return
      }
      evaluation.value = result
      evaluationStatus.value = 'fresh'
      lastError.value = null
      requiresReload.value = false
    } catch (err) {
      if (isAbortedError(err) || seq !== evaluateSeq || isDisposed()) return
      const failure = workbenchFailureOf(err)
      if (failure.code === 'plan_stale') {
        await handlePlanStale(revision, failure)
        return
      }
      if (failure.code === 'content_version_mismatch') {
        requiresReload.value = true
        evaluationStatus.value = 'error'
        lastError.value = failure
        return
      }
      evaluationStatus.value = 'error'
      lastError.value = failure
    } finally {
      if (evaluateAbort === controller) evaluateAbort = null
    }
  }

  function planNeedsRefresh(): boolean {
    const currentPlan = plan.value
    return currentPlan === null
      || planStatus.value === 'error'
      || requiresReload.value
      || !samePlanInputs(normalizePlanInputs(currentPlan.inputs), planInputs(draft.value))
  }

  async function runScheduledEvaluate(): Promise<void> {
    if (isDisposed()) return
    if (planNeedsRefresh()) {
      const ok = await refreshPlan()
      if (!ok) {
        if (planStatus.value === 'error') evaluationStatus.value = 'error'
        return
      }
    }
    await evaluateNow()
  }

  function refresh(): Promise<void> {
    if (isDisposed()) return Promise.resolve()
    return (async () => {
      if (planNeedsRefresh()) {
        const ok = await refreshPlan()
        if (!ok) {
          if (planStatus.value === 'error') evaluationStatus.value = 'error'
          return
        }
      }
      await evaluateNow()
    })()
  }

  function scheduleEvaluate(): void {
    evaluateScheduled = true
    if (evalTimer !== null) return
    evalTimer = setTimeout(() => {
      evalTimer = null
      evaluateScheduled = false
      void runScheduledEvaluate()
    }, debounceMs)
  }

  function requestEvaluate(): Promise<void> {
    if (isDisposed()) return Promise.resolve()
    if (evalTimer !== null) {
      clearTimeout(evalTimer)
      evalTimer = null
    }
    evaluateScheduled = false
    return runScheduledEvaluate()
  }

  async function flushScheduledEvaluate(): Promise<void> {
    if (evalTimer !== null) {
      clearTimeout(evalTimer)
      evalTimer = null
    }
    const shouldRun = evaluateScheduled
    evaluateScheduled = false
    if (shouldRun) await runScheduledEvaluate()
  }

  function abortEvaluate(): void {
    evaluateAbort?.abort()
    evaluateAbort = null
  }

  function cancel(): void {
    if (evalTimer !== null) {
      clearTimeout(evalTimer)
      evalTimer = null
    }
    evaluateScheduled = false
    planQueued = false
    evaluateAbort?.abort()
    evaluateAbort = null
    planAbort?.abort()
    planAbort = null
  }

  return {
    refreshPlan,
    refresh,
    requestEvaluate,
    scheduleEvaluate,
    flushScheduledEvaluate,
    handlePlanStale,
    abortEvaluate,
    cancel,
  }
}
