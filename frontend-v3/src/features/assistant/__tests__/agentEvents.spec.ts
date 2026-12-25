import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { applyAgentEvent, type AgentEventContext } from '../agentEvents'
import { AGENT_DOMAIN_REFRESH_EVENT } from '../agentNavigation'
import type { StoredThread } from '../agentThreads'
import type { AgentUiMessage } from '../AgentMessageItem.vue'
import type { AgentApproval, AgentAuthorization } from '../api'

function makeContext(overrides: Partial<AgentEventContext> = {}): AgentEventContext {
  const thread: StoredThread = { id: 'th1', title: 't', updatedAt: 1, messages: [] }
  const msg: AgentUiMessage = { id: 'm1', role: 'assistant', content: '', tools: [] }
  return {
    thread,
    msg,
    isActive: () => true,
    statusText: ref(''),
    authorization: ref<AgentAuthorization | null>(null),
    taskState: ref(null),
    pendingApproval: ref<AgentApproval | null>(null),
    activeDraftId: ref(''),
    activeDraftReview: ref(null),
    persistThreads: vi.fn(),
    openWorkspacePane: vi.fn(),
    ...overrides,
  }
}

describe('applyAgentEvent', () => {
  it('stores session, status, authorization, task, approval and draft state', () => {
    const ctx = makeContext()
    applyAgentEvent(ctx, 'session', { session_id: 's1' })
    expect(ctx.thread.sessionId).toBe('s1')
    expect(ctx.persistThreads).toHaveBeenCalled()

    applyAgentEvent(ctx, 'status', { message: 'working' })
    expect(ctx.statusText.value).toBe('working')

    applyAgentEvent(ctx, 'authorization', { authorization: { mode: 'routine', scope: {}, domains: [], expires_at: 1, max_steps: 2, remaining_steps: 1 } })
    expect(ctx.authorization.value?.mode).toBe('routine')

    applyAgentEvent(ctx, 'task', { task: { status: 'running', completed_steps: 2 } })
    expect(ctx.taskState.value?.status).toBe('running')

    applyAgentEvent(ctx, 'approval', {
      approval: { approval_id: 'a1', plan_digest: 'd1', tool: 'write_world' },
    })
    expect(ctx.pendingApproval.value?.approval_id).toBe('a1')
    expect(ctx.openWorkspacePane).toHaveBeenCalledWith('task')

    applyAgentEvent(ctx, 'draft', { draft_id: 'd1', review: { ok: true } })
    expect(ctx.activeDraftId.value).toBe('d1')
    expect(ctx.activeDraftReview.value).toEqual({ ok: true })
  })

  it('ignores session-scoped updates when the thread is not active', () => {
    const ctx = makeContext({ isActive: () => false })
    applyAgentEvent(ctx, 'status', { message: 'hidden' })
    applyAgentEvent(ctx, 'approval', { approval: { approval_id: 'a1', plan_digest: 'd1', tool: 'x' } })
    expect(ctx.statusText.value).toBe('')
    expect(ctx.pendingApproval.value).toBeNull()
    expect(ctx.openWorkspacePane).not.toHaveBeenCalled()
  })

  it('tracks tool start/result events and dispatches domain refresh for mutating tools', () => {
    const listener = vi.fn()
    window.addEventListener(AGENT_DOMAIN_REFRESH_EVENT, listener)
    const ctx = makeContext()
    applyAgentEvent(ctx, 'tool_start', { call_id: 'c1', label: 'write_world' })
    expect(ctx.msg.tools?.[0]).toMatchObject({ id: 'c1', tool: 'write_world', status: 'running' })

    applyAgentEvent(ctx, 'tool_result', { call_id: 'c1', tool: 'write_world', ok: true, summary: 'done', effect: 'write' })
    expect(ctx.msg.tools?.[0]).toMatchObject({ status: 'done', summary: 'done' })
    expect(listener).toHaveBeenCalledTimes(1)

    applyAgentEvent(ctx, 'navigate', { route: 'settings', query: { section: 'ai' } })
    expect(ctx.msg.navigateTo).toEqual({ route: 'settings', query: { section: 'ai' } })
    window.removeEventListener(AGENT_DOMAIN_REFRESH_EVENT, listener)
  })

  it('tracks task plan checklist and decrements queued steering counter', () => {
    const taskPlan = ref(null)
    const queuedSteerCount = ref(2)
    const ctx = makeContext({ taskPlan, queuedSteerCount })
    applyAgentEvent(ctx, 'plan', {
      plan: {
        goal: 'Build harbor pack',
        steps: [
          { id: '1', title: 'Draft NPC', status: 'done' },
          { id: '2', title: 'Draft lorebook', status: 'in_progress' },
        ],
      },
    })
    expect(taskPlan.value).toMatchObject({ goal: 'Build harbor pack' })
    expect((taskPlan.value as { steps: unknown[] } | null)?.steps).toHaveLength(2)

    applyAgentEvent(ctx, 'steering_applied', { messages: ['Make it darker'] })
    expect(queuedSteerCount.value).toBe(1)
  })
})
