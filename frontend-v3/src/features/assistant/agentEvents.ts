import type { Ref } from 'vue'
import type { AgentUiMessage } from './AgentMessageItem.vue'
import {
  dispatchAgentDomainRefresh,
  isMutatingTool,
  normalizeApproval,
  safeAgentNavigation,
} from './agentNavigation'
import type { StoredThread } from './agentThreads'
import type {
  AgentApproval,
  AgentAuthorization,
  AgentConfirmResult,
  AgentDraftReview,
  AgentTaskPlan,
  AgentTaskState,
} from './api'

export interface EventSeqTracker {
  sync: (seq?: number) => void
  accept: (payload?: Record<string, unknown>) => boolean
  reset: () => void
  current: () => number
}

/** Shared monotonic event sequence deduplicator for snapshot + SSE streams. */
export function createEventSeqTracker(initial = 0): EventSeqTracker {
  let lastSeq = initial
  return {
    sync(seq?: number) {
      if (typeof seq === 'number' && Number.isFinite(seq) && seq > lastSeq) lastSeq = seq
    },
    accept(payload?: Record<string, unknown>): boolean {
      const seq = payload?.seq
      if (typeof seq !== 'number' || !Number.isFinite(seq)) return true
      if (seq <= lastSeq) return false
      lastSeq = seq
      return true
    },
    reset() {
      lastSeq = 0
    },
    current() {
      return lastSeq
    },
  }
}

/** Settle a confirmed approval strictly by its own approval_id so a newer card is never wiped. */
export function settleApprovalCard(
  current: AgentApproval | null,
  settled: AgentApproval,
  result: AgentConfirmResult,
): AgentApproval | null {
  if (result.next_approval) return normalizeApproval(result.next_approval)
  if (result.pending) return normalizeApproval(result.pending)
  if (result.recovery_required) return { ...settled, recovery_required: true }
  if (current && current.approval_id !== settled.approval_id) return current
  return null
}

export interface AgentEventContext {
  thread: StoredThread
  msg: AgentUiMessage
  isActive: () => boolean
  statusText: Ref<string>
  authorization: Ref<AgentAuthorization | null>
  taskState: Ref<AgentTaskState | null>
  taskPlan?: Ref<AgentTaskPlan | null>
  queuedSteerCount?: Ref<number>
  pendingApproval: Ref<AgentApproval | null>
  activeDraftId: Ref<string>
  activeDraftReview: Ref<AgentDraftReview | null>
  persistThreads: () => void
  openWorkspacePane: (tab?: 'task' | 'capabilities') => void
}

export function applyAgentEvent(
  ctx: AgentEventContext,
  event: string,
  payload: Record<string, unknown>,
): void {
  const { thread, msg, isActive } = ctx
  if (event === 'session' && typeof payload.session_id === 'string') {
    thread.sessionId = payload.session_id
    ctx.persistThreads()
  } else if (event === 'status') {
    if (isActive()) ctx.statusText.value = String(payload.message || payload.status || '')
  } else if (event === 'authorization') {
    if (isActive()) ctx.authorization.value = (payload.authorization as AgentAuthorization | null) ?? null
  } else if (event === 'task') {
    if (isActive()) ctx.taskState.value = (payload.task as AgentTaskState | null) ?? (payload as unknown as AgentTaskState)
  } else if (event === 'plan') {
    if (isActive() && ctx.taskPlan) {
      const raw = (payload.plan && typeof payload.plan === 'object' ? payload.plan : payload) as Record<string, unknown>
      if (Array.isArray(raw.steps)) {
        ctx.taskPlan.value = {
          goal: typeof raw.goal === 'string' ? raw.goal : (typeof raw.intent === 'string' ? raw.intent : ''),
          intent: typeof raw.intent === 'string' ? raw.intent : '',
          steps: raw.steps as AgentTaskPlan['steps'],
        }
      }
    }
  } else if (event === 'steering_applied') {
    if (isActive() && ctx.queuedSteerCount) {
      const applied = Array.isArray(payload.messages) ? payload.messages.length : 1
      ctx.queuedSteerCount.value = Math.max(0, ctx.queuedSteerCount.value - applied)
    }
  } else if (event === 'approval') {
    if (isActive()) {
      ctx.pendingApproval.value = normalizeApproval(payload.approval ?? payload)
      if (ctx.pendingApproval.value) ctx.openWorkspacePane('task')
    }
  } else if (event === 'draft') {
    if (isActive()) {
      ctx.activeDraftId.value = String(payload.draft_id || 'draft')
      ctx.activeDraftReview.value = (payload.review as AgentDraftReview | undefined) || (payload as unknown as AgentDraftReview)
      ctx.openWorkspacePane('task')
    }
  } else if (event === 'navigate') {
    const nav = safeAgentNavigation(payload)
    if (nav) msg.navigateTo = nav
  } else if (event === 'tool_start') {
    if (!msg.tools) msg.tools = []
    msg.tools.push({
      id: String(payload.call_id || `${Date.now()}_${msg.tools.length}`),
      tool: String(payload.label || payload.tool || payload.name || 'tool'),
      status: 'running',
    })
  } else if (event === 'tool_result') {
    if (!msg.tools) msg.tools = []
    const rawTool = String(payload.tool || payload.name || '')
    const toolLabel = String(payload.label || rawTool || 'tool')
    const existing = [...msg.tools].reverse().find(x => x.status === 'running' && (x.id === payload.call_id || x.tool === toolLabel))
    const ok = payload.ok !== false && !payload.error
    const summary = String(payload.summary || payload.error || '')
    if (existing) {
      existing.status = ok ? 'done' : 'error'
      existing.summary = summary
      existing.result = payload.result
    } else {
      msg.tools.push({
        id: String(payload.call_id || `${Date.now()}_${msg.tools.length}`),
        tool: toolLabel,
        status: ok ? 'done' : 'error',
        summary,
        result: payload.result,
      })
    }
    if (ok && isMutatingTool(rawTool, typeof payload.effect === 'string' ? payload.effect : undefined)) {
      dispatchAgentDomainRefresh({ tool: rawTool || toolLabel })
    }
  }
}
