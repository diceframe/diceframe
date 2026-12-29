import { computed, onBeforeUnmount, reactive, ref, watch, type Ref } from 'vue'
import {
  authorizeAssistantAgent,
  cancelAssistantAgent,
  isRecoverableAgentSessionError,
  steerAssistantAgent,
  streamAssistantAgent,
  streamAssistantAgentConfirm,
  streamAssistantAgentResume,
  uploadAssistantAttachment,
  type AgentApproval,
  type AgentAuthorization,
  type AgentAuthorizationMode,
  type AgentChatMessage,
  type AgentConfirmResult,
  type AgentContextPayload,
  type AgentTaskState,
  type CreatorTask,
} from '@/features/assistant/api'
import { createEventSeqTracker, settleApprovalCard } from '@/features/assistant/agentEvents'
import { normalizeApproval, safeAgentNavigation } from '@/features/assistant/agentNavigation'
import type { AgentUiMessage } from '@/features/assistant/AgentMessageItem.vue'
import { useAgentSessionRecovery } from '@/composables/useAgentSessionRecovery'
import { errorMessage } from '@/api/client'
import { applyCreatorResult, creatorResult, type CreatorFileChange, type CreatorValidation } from './creatorToolResults'
import { readStoredMessages, readStoredSession, writeStoredState, type CreatorChatMessage } from './creatorCopilotStorage'
export { CREATOR_MUTATION_TOOLS, extractCreatorFileChanges, type CreatorFileChange } from './creatorToolResults'

export type StudioProjectKind = 'manuscript' | 'adventure' | 'rule' | 'gameplay' | 'toolkit'

export function detectStudioProjectKind(files: ReadonlyArray<{ path: string; content: string }>): StudioProjectKind {
  if (files.some(f => f.path.startsWith('manuscript/'))) return 'manuscript'
  const manifest = files.find(f => f.path === 'plugin.json' || f.path === 'manifest.json')
  if (manifest?.content) {
    try {
      const parsed = JSON.parse(manifest.content) as Record<string, unknown>
      const kind = String(parsed.kind || '').toLowerCase()
      const profile = String(parsed.content_profile || '').toLowerCase()
      const ptype = String(parsed.plugin_type || '').toLowerCase()
      if (kind === 'rule' || kind === 'ruleset' || profile.includes('rule')) return 'rule'
      if (kind === 'toolkit' || kind === 'tool' || ptype === 'tool') return 'toolkit'
      if (kind === 'gameplay' || profile.includes('gameplay')) return 'gameplay'
      if (kind === 'adventure' || profile.includes('adventure')) return 'adventure'
    } catch { /* ignore malformed json */ }
  }
  if (files.some(f => f.path.includes('rules/') || f.path.includes('rule.'))) return 'rule'
  if (files.some(f => f.path.endsWith('.py') || f.path.endsWith('.js') || f.path.endsWith('.ts'))) return 'toolkit'
  return 'adventure'
}

function makeId(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`
}

export interface UseCreatorCopilotOptions {
  projectId: Ref<string>
  locale: Ref<string>
  onValidation?: (check: CreatorValidation) => void
  onFilesChanged?: (change: CreatorFileChange) => void
}

export function useCreatorCopilot(options: UseCreatorCopilotOptions) {
  const { projectId, locale, onFilesChanged } = options

  const messages = ref<CreatorChatMessage[]>([])
  const sessionId = ref('')
  const sending = ref(false)
  const statusText = ref('')
  const authorization = ref<AgentAuthorization | null>(null)
  const taskState = ref<AgentTaskState | null>(null)
  const pendingApproval = ref<AgentApproval | null>(null)
  const authBusy = ref(false)
  const actionBusy = ref(false)
  const actionError = ref('')

  let streamAbort: AbortController | null = null
  let actionAbort: AbortController | null = null
  let switchEpoch = 0
  let sessionHasAttachment = false
  const seqTracker = createEventSeqTracker()
  const recovery = useAgentSessionRecovery()

  const agentContext = computed<AgentContextPayload>(() => ({
    route: 'creator',
    ...(projectId.value ? { project_id: projectId.value } : {}),
  }))

  const approvalInvalid = computed(() =>
    Boolean(pendingApproval.value?.expired || pendingApproval.value?.recovery_required),
  )

  function persist() {
    writeStoredState(projectId.value, messages.value, sessionId.value)
  }

  function resetSessionRefs() {
    seqTracker.reset()
    sessionHasAttachment = false
    sessionId.value = ''
    pendingApproval.value = null
    authorization.value = null
    taskState.value = null
  }

  function abortInFlight() {
    recovery.stop()
    streamAbort?.abort()
    streamAbort = null
    actionAbort?.abort()
    actionAbort = null
    sending.value = false
    actionBusy.value = false
  }

  function restoreSession(expectedProject: string, epoch: number, interrupted = false, approval?: AgentApproval) {
    const sid = sessionId.value
    if (!sid) return
    const current = () => epoch === switchEpoch && projectId.value === expectedProject && sid === sessionId.value
    let catchUp = interrupted
    if (interrupted) {
      sending.value = true
      pendingApproval.value = null
    }
    recovery.start(sid, current, (snap, running) => {
      if (snap.last_event_seq !== undefined && snap.last_event_seq < seqTracker.current()) return false
      const last = messages.value.at(-1)
      // Manual confirmations normally arrive at the end of the stream, even
      // after later validation events. Match the receipt independently of seq.
      if (approval) {
        const saved = snap.receipts.find(r => r.approval_id === approval?.approval_id && r.plan_digest === approval.plan_digest)
        if (saved) {
          applyCreatorResult(expectedProject, creatorResult(approval.tool, { ...saved }), onFilesChanged, options.onValidation)
          approval = undefined
        }
      }
      if (catchUp) {
        for (const event of snap.recent_events ?? []) {
          if (event.event !== 'tool_result' || !event.payload || !seqTracker.accept({ seq: event.seq })) continue
          const receipt = creatorResult(String(event.payload.tool || ''), event.payload)
          applyCreatorResult(expectedProject, receipt, onFilesChanged, options.onValidation)
        }
      }
      seqTracker.sync(snap.last_event_seq)
      pendingApproval.value = running ? null : normalizeApproval(snap.pending)
      authorization.value = snap.authorization ?? null
      taskState.value = snap.task ?? null
      sending.value = running
      statusText.value = ''
      const reply = snap.memory?.at(-1)
      const remoteUser = [...(snap.memory ?? [])].reverse().find(m => m.role === 'user')
      const localUser = messages.value.at(-2)
      // A failed POST may never have reached the server. Do not fill the
      // empty response with the preceding turn from the same session.
      const sameTurn = !remoteUser || (localUser?.role === 'user'
        && (remoteUser.content === localUser.content || remoteUser.content.startsWith(localUser.content + '\n\n')))
      if (sameTurn && last?.role === 'assistant' && (running || snap.pending)) delete last.error
      if (sameTurn && !running && last?.role === 'assistant' && reply?.role === 'assistant'
        && (catchUp || !last.content) && reply.content.startsWith(last.content)) {
        last.content = reply.content
        delete last.error
      }
      catchUp = true
      persist()
      return true
    }, () => {
      resetSessionRefs()
      sending.value = false
      persist()
    })
  }

  watch(
    projectId,
    (nextId) => {
      const epoch = ++switchEpoch
      abortInFlight()
      resetSessionRefs()
      statusText.value = ''
      actionError.value = ''
      messages.value = readStoredMessages(nextId)
      sessionId.value = readStoredSession(nextId)
      if (nextId && sessionId.value) void restoreSession(nextId, epoch)
    },
    { immediate: true },
  )

  function buildStreamHandlers(assistantMsg: AgentUiMessage, isCurrent: () => boolean, approval?: AgentApproval) {
    function report(tool: string, payload: Record<string, unknown>) {
      const receipt = creatorResult(tool, payload)
      const { ok, error } = receipt
      // Per-file snapshots in a batch are only needed while syncing changes.
      const result = tool === '__batch__' ? { ...receipt.result, results: undefined } : receipt.result
      const trace = { status: ok ? 'done' as const : 'error' as const, summary: error,
        result: error && !result?.targets && !result?.report ? undefined : result }
      const list = assistantMsg.tools ?? []
      const target = [...list].reverse().find(tc => tc.tool === tool && tc.status === 'running')
      if (target) Object.assign(target, trace)
      else if (tool) assistantMsg.tools = [...list, { id: makeId('t'), tool, ...trace }]
      applyCreatorResult(projectId.value, receipt, onFilesChanged, options.onValidation)
      return error
    }

    let interrupted = false
    let confirmed = false
    return {
      onInterrupted() { interrupted = !confirmed },
      get interrupted() { return interrupted },
      onDelta(delta: string) {
        if (!isCurrent()) return
        assistantMsg.content += delta
      },
      onReset() {
        if (!isCurrent()) return
        assistantMsg.content = ''
      },
      onSources(sources: Array<{ source: string; heading: string }>) {
        if (!isCurrent()) return
        assistantMsg.sources = sources
      },
      onAgentEvent(event: string, payload: Record<string, unknown>) {
        if (!isCurrent()) return
        if (event === 'session' && typeof payload.session_id === 'string') {
          if (payload.session_id !== sessionId.value) seqTracker.reset()
          if (!seqTracker.accept(payload)) return
          sessionId.value = payload.session_id
          persist()
          return
        }
        if (!seqTracker.accept(payload)) return
        if (event === 'status') {
          statusText.value = typeof payload.message === 'string' ? payload.message : ''
        } else if (event === 'authorization') {
          authorization.value = (payload.authorization ?? payload) as unknown as AgentAuthorization
        } else if (event === 'task') {
          taskState.value = (payload.task ?? payload) as unknown as AgentTaskState
        } else if (event === 'approval') {
          pendingApproval.value = normalizeApproval(payload)
        } else if (event === 'navigate') {
          const nav = safeAgentNavigation(payload)
          if (nav) assistantMsg.navigateTo = nav
        } else if (event === 'tool_start') {
          const name = String(payload.tool || payload.label || 'tool')
          assistantMsg.tools = [
            ...(assistantMsg.tools || []),
            { id: makeId('t'), tool: name, status: 'running' },
          ]
        } else if (event === 'tool_result') {
          report(String(payload.tool || ''), payload)
        }
      },
      onConfirmResult(result: AgentConfirmResult) {
        if (!isCurrent() || !approval) return
        confirmed = true
        if (!result.cancelled) {
          const error = report(approval.tool, { ...result })
          if (!result.ok && error) actionError.value = error
        }
        pendingApproval.value = settleApprovalCard(pendingApproval.value, approval, result)
      },
    }
  }

  async function send(text: string, contextNote = '', continuing = false, operation?: CreatorTask): Promise<void> {
    const trimmed = text.trim()
    if (!trimmed || !projectId.value || sending.value || actionBusy.value || pendingApproval.value) return
    actionError.value = ''

    const history: AgentChatMessage[] = messages.value
      .filter(m => m.content.trim())
      .map(m => ({ role: m.role, content: m.content.slice(0, 8000) }))
    const finalUserContent = contextNote ? `${trimmed}\n\n${contextNote}` : trimmed
    history.push({ role: 'user', content: finalUserContent.slice(0, 8000) })

    const userMsg: CreatorChatMessage = { id: makeId('u'), role: 'user', content: trimmed, operation }
    const assistantMsg = reactive<AgentUiMessage>({ id: makeId('a'), role: 'assistant', content: '', tools: [] })
    messages.value = [...messages.value, userMsg, assistantMsg]

    recovery.stop()
    sending.value = true
    statusText.value = ''
    streamAbort = new AbortController()
    const signal = streamAbort.signal
    const epoch = ++switchEpoch
    const expectedProject = projectId.value
    const isCurrent = () => epoch === switchEpoch && projectId.value === expectedProject && !signal.aborted

    let handlers = buildStreamHandlers(assistantMsg, isCurrent)
    const runStream = (sid: string | undefined, activeHandlers: ReturnType<typeof buildStreamHandlers>) =>
      streamAssistantAgent(history.slice(-20), locale.value, activeHandlers, {
        signal,
        sessionId: sid,
        context: continuing ? { ...agentContext.value, task_action: 'continue' } : {
          ...agentContext.value, ...(operation ? { creator_task: operation } : {}),
        },
      })
    try {
      try {
        await runStream(sessionId.value || undefined, handlers)
      } catch (firstErr) {
        const hasElevatedAuth = Boolean(authorization.value?.mode && authorization.value.mode !== 'suggest')
        if (
          !isCurrent() || !sessionId.value || continuing
          || sessionHasAttachment || hasElevatedAuth || !isRecoverableAgentSessionError(firstErr)
        ) throw firstErr
        resetSessionRefs()
        statusText.value = ''
        actionError.value = ''
        assistantMsg.content = ''
        assistantMsg.tools = []
        assistantMsg.sources = []
        assistantMsg.navigateTo = undefined
        persist()
        handlers = buildStreamHandlers(assistantMsg, isCurrent)
        await runStream(undefined, handlers)
      }
    } catch (err) {
      if (!isCurrent()) return
      if (err instanceof DOMException && err.name === 'AbortError') {
        assistantMsg.stopped = true
      } else if (err instanceof TypeError && sessionId.value) {
        assistantMsg.error = errorMessage(err)
        handlers.onInterrupted()
      } else {
        assistantMsg.error = errorMessage(err)
      }
    } finally {
      if (epoch === switchEpoch && projectId.value === expectedProject) {
        streamAbort = null
        sending.value = false
        statusText.value = ''
        persist()
        if (handlers.interrupted) restoreSession(expectedProject, epoch, true)
      }
    }
  }

  function stop() {
    ++switchEpoch
    const sid = sessionId.value
    abortInFlight()
    if (sid) void cancelAssistantAgent(sid).catch(() => {})
  }

  async function retryLast() {
    if (sending.value || pendingApproval.value || actionBusy.value) return
    const lastUser = [...messages.value].reverse().find(m => m.role === 'user')
    if (!lastUser) return
    if (messages.value[messages.value.length - 1]?.role === 'assistant') {
      messages.value = messages.value.slice(0, -1)
    }
    await send(lastUser.content, '', false, lastUser.operation)
  }

  async function handleApproval(mode: 'confirm' | 'cancel' | 'resume') {
    const approval = pendingApproval.value
    const sid = sessionId.value
    if (!approval || !sid || actionBusy.value || (mode !== 'cancel' && approvalInvalid.value)) return
    if (mode === 'resume' && !approval.resumable) return

    recovery.stop()
    actionBusy.value = true
    actionError.value = ''
    actionAbort = new AbortController()
    const signal = actionAbort.signal
    const epoch = ++switchEpoch
    const expectedProject = projectId.value
    const isCurrent = () => epoch === switchEpoch && projectId.value === expectedProject && !signal.aborted

    let assistantMsg = messages.value[messages.value.length - 1]
    if (!assistantMsg || assistantMsg.role !== 'assistant') {
      assistantMsg = reactive<AgentUiMessage>({ id: makeId('a'), role: 'assistant', content: '', tools: [] })
      messages.value = [...messages.value, assistantMsg]
    }
    const handlers = buildStreamHandlers(assistantMsg, isCurrent, approval)

    try {
      if (mode === 'resume') {
        await streamAssistantAgentResume(sid, approval.approval_id, approval.plan_digest, handlers, signal)
      } else {
        await streamAssistantAgentConfirm(
          sid, approval.approval_id, approval.plan_digest, mode === 'confirm', handlers, signal,
          mode === 'confirm' ? { continueTask: true } : undefined,
        )
      }
      if (isCurrent() && mode === 'cancel' && pendingApproval.value?.approval_id === approval.approval_id) {
        pendingApproval.value = null
      }
    } catch (err) {
      if (isCurrent() && err instanceof TypeError) handlers.onInterrupted()
      else if (isCurrent()) actionError.value = errorMessage(err)
    } finally {
      if (epoch === switchEpoch && projectId.value === expectedProject) {
        actionAbort = null
        actionBusy.value = false
        persist()
        if (handlers.interrupted) restoreSession(expectedProject, epoch, true, approval)
      }
    }
  }

  async function grantAuthorization(payload: {
    mode: AgentAuthorizationMode
    scope: Record<string, string>
    max_steps: number
  }) {
    if (authBusy.value) return
    const epoch = switchEpoch
    authBusy.value = true
    actionError.value = ''
    try {
      const res = await authorizeAssistantAgent({
        session_id: sessionId.value || undefined,
        mode: payload.mode,
        scope: payload.scope,
        max_steps: payload.max_steps,
      })
      if (epoch !== switchEpoch) return
      if (res.session_id) sessionId.value = res.session_id
      authorization.value = res.authorization ?? null
      persist()
    } catch (err) {
      if (epoch === switchEpoch) actionError.value = errorMessage(err)
    } finally {
      authBusy.value = false
    }
  }

  async function uploadAttachment(file: File): Promise<{ name: string; chars?: number } | null> {
    try {
      const epoch = switchEpoch
      const res = await uploadAssistantAttachment(file, sessionId.value || undefined)
      if (epoch !== switchEpoch) return null
      if (typeof res.session_id === 'string' && res.session_id) {
        sessionId.value = res.session_id
        sessionHasAttachment = true
        persist()
      }
      const chars = typeof res.chars === 'number' ? res.chars : undefined
      return { name: file.name, chars }
    } catch (err) {
      actionError.value = errorMessage(err)
      return null
    }
  }

  async function steer(text: string): Promise<{ queued: boolean; rejected_reason?: string; invalidated_approval?: boolean }> {
    const trimmed = text.trim()
    const sid = sessionId.value
    if (!trimmed || !sid) return { queued: false, rejected_reason: 'task_closed' }
    const epoch = switchEpoch
    const expectedProject = projectId.value
    const approvalId = pendingApproval.value?.approval_id
    const current = () => epoch === switchEpoch && sid === sessionId.value && expectedProject === projectId.value
    actionError.value = ''
    try {
      const res = await steerAssistantAgent(sid, trimmed)
      if (!current() || (res.session_id && res.session_id !== sid)) return { queued: false }
      if (res.queued) {
        messages.value = [...messages.value, { id: makeId('u'), role: 'user', content: trimmed }]
        if (res.invalidated_approval && approvalId && pendingApproval.value?.approval_id === approvalId) {
          pendingApproval.value = null
          if (taskState.value) taskState.value = { ...taskState.value, status: 'waiting_input' }
        }
        persist()
      }
      return {
        queued: Boolean(res.queued),
        rejected_reason: res.rejected_reason,
        invalidated_approval: Boolean(res.invalidated_approval),
      }
    } catch (err) {
      if (current()) actionError.value = errorMessage(err)
      return { queued: false }
    }
  }

  function clearConversation() {
    ++switchEpoch
    const sid = sessionId.value
    abortInFlight()
    resetSessionRefs()
    if (sid) void cancelAssistantAgent(sid).catch(() => {})
    messages.value = []
    actionError.value = ''
    statusText.value = ''
    persist()
  }

  onBeforeUnmount(() => { ++switchEpoch; abortInFlight() })

  return {
    messages, sessionId, sending, statusText, authorization, taskState,
    pendingApproval, approvalInvalid, authBusy, actionBusy, actionError, agentContext,
    send, steer, stop, retryLast, handleApproval, grantAuthorization, uploadAttachment, clearConversation,
  }
}
