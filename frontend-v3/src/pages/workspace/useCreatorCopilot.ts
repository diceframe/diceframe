import { computed, onBeforeUnmount, reactive, ref, watch, type Ref } from 'vue'
import {
  authorizeAssistantAgent,
  cancelAssistantAgent,
  getAssistantAgentSession,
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
} from '@/features/assistant/api'
import { createEventSeqTracker, settleApprovalCard } from '@/features/assistant/agentEvents'
import { normalizeApproval, safeAgentNavigation } from '@/features/assistant/agentNavigation'
import type { AgentUiMessage } from '@/features/assistant/AgentMessageItem.vue'
import { errorMessage } from '@/api/client'
import { applyCreatorResult, creatorResult, type CreatorFileChange, type CreatorValidation } from './creatorToolResults'
export { CREATOR_MUTATION_TOOLS, extractCreatorFileChanges, type CreatorFileChange } from './creatorToolResults'

export type StudioProjectKind = 'manuscript' | 'adventure' | 'rule' | 'gameplay' | 'toolkit'

const MAX_MESSAGES = 30
const STORAGE_PREFIX = 'df_v3_creator_copilot'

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

function storageKey(projectId: string, kind: 'messages' | 'session'): string {
  return `${STORAGE_PREFIX}_${kind}_${encodeURIComponent(projectId)}`
}

function readStoredMessages(projectId: string): AgentUiMessage[] {
  if (!projectId) return []
  try {
    const raw = JSON.parse(localStorage.getItem(storageKey(projectId, 'messages')) || 'null') as unknown
    if (!Array.isArray(raw)) return []
    return raw
      .filter((m): m is AgentUiMessage => Boolean(m && typeof m === 'object' && typeof (m as AgentUiMessage).role === 'string'))
      .slice(-MAX_MESSAGES)
  } catch {
    return []
  }
}

function readStoredSession(projectId: string): string {
  if (!projectId) return ''
  try {
    return localStorage.getItem(storageKey(projectId, 'session'))?.trim() || ''
  } catch {
    return ''
  }
}

function writeStoredState(projectId: string, msgs: AgentUiMessage[], sid: string): void {
  if (!projectId) return
  try {
    localStorage.setItem(storageKey(projectId, 'messages'), JSON.stringify(msgs.slice(-MAX_MESSAGES)))
    if (sid) localStorage.setItem(storageKey(projectId, 'session'), sid)
    else localStorage.removeItem(storageKey(projectId, 'session'))
  } catch { /* ignore storage restrictions */ }
}

export interface UseCreatorCopilotOptions {
  projectId: Ref<string>
  locale: Ref<string>
  onValidation?: (check: CreatorValidation) => void
  onFilesChanged?: (change: CreatorFileChange) => void
}

export function useCreatorCopilot(options: UseCreatorCopilotOptions) {
  const { projectId, locale, onFilesChanged } = options

  const messages = ref<AgentUiMessage[]>([])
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
  const seqTracker = createEventSeqTracker()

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

  function abortInFlight() {
    streamAbort?.abort()
    streamAbort = null
    actionAbort?.abort()
    actionAbort = null
    sending.value = false
    actionBusy.value = false
  }

  async function restoreSession(expectedProject: string, epoch: number) {
    if (!sessionId.value) return
    try {
      const snap = await getAssistantAgentSession(sessionId.value)
      if (epoch !== switchEpoch || projectId.value !== expectedProject) return
      if (snap.session_id) sessionId.value = snap.session_id
      seqTracker.sync(snap.last_event_seq)
      pendingApproval.value = normalizeApproval(snap.pending)
      authorization.value = snap.authorization ?? null
      taskState.value = snap.task ?? null
      statusText.value = snap.status || ''
    } catch {
      if (epoch !== switchEpoch || projectId.value !== expectedProject) return
      seqTracker.reset()
      sessionId.value = ''
      pendingApproval.value = null
      authorization.value = null
      taskState.value = null
      persist()
    }
  }

  watch(
    projectId,
    (nextId) => {
      const epoch = ++switchEpoch
      seqTracker.reset()
      abortInFlight()
      statusText.value = ''
      actionError.value = ''
      pendingApproval.value = null
      authorization.value = null
      taskState.value = null
      messages.value = readStoredMessages(nextId)
      sessionId.value = readStoredSession(nextId)
      if (nextId && sessionId.value) {
        void restoreSession(nextId, epoch)
      }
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

    return {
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
        if (!result.cancelled) {
          const error = report(approval.tool, { ...result })
          if (!result.ok && error) actionError.value = error
        }
        pendingApproval.value = settleApprovalCard(pendingApproval.value, approval, result)
      },
    }
  }

  async function send(text: string, contextNote = '', continuing = false): Promise<void> {
    const trimmed = text.trim()
    if (!trimmed || !projectId.value || sending.value || actionBusy.value || pendingApproval.value) return
    actionError.value = ''

    const history: AgentChatMessage[] = messages.value
      .filter(m => m.content.trim())
      .map(m => ({ role: m.role, content: m.content.slice(0, 8000) }))
    const finalUserContent = contextNote ? `${trimmed}\n\n${contextNote}` : trimmed
    history.push({ role: 'user', content: finalUserContent.slice(0, 8000) })

    const userMsg: AgentUiMessage = { id: makeId('u'), role: 'user', content: trimmed }
    const assistantMsg = reactive<AgentUiMessage>({ id: makeId('a'), role: 'assistant', content: '', tools: [] })
    messages.value = [...messages.value, userMsg, assistantMsg]

    sending.value = true
    statusText.value = ''
    streamAbort = new AbortController()
    const signal = streamAbort.signal
    const epoch = ++switchEpoch
    const expectedProject = projectId.value
    const isCurrent = () => epoch === switchEpoch && projectId.value === expectedProject && !signal.aborted

    try {
      await streamAssistantAgent(history.slice(-20), locale.value, buildStreamHandlers(assistantMsg, isCurrent), {
        signal,
        sessionId: sessionId.value || undefined,
        context: continuing ? { ...agentContext.value, task_action: 'continue' } : agentContext.value,
      })
    } catch (err) {
      if (!isCurrent()) return
      if (err instanceof DOMException && err.name === 'AbortError') {
        assistantMsg.stopped = true
      } else {
        assistantMsg.error = errorMessage(err)
      }
    } finally {
      if (epoch === switchEpoch && projectId.value === expectedProject) {
        streamAbort = null
        sending.value = false
        statusText.value = ''
        persist()
      }
    }
  }

  function stop() {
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
    await send(lastUser.content)
  }

  async function handleApproval(mode: 'confirm' | 'cancel' | 'resume') {
    const approval = pendingApproval.value
    const sid = sessionId.value
    if (!approval || !sid || actionBusy.value || (mode !== 'cancel' && approvalInvalid.value)) return
    if (mode === 'resume' && !approval.resumable) return

    actionBusy.value = true
    actionError.value = ''
    actionAbort = new AbortController()
    const signal = actionAbort.signal
    const epoch = switchEpoch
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
      if (isCurrent()) actionError.value = errorMessage(err)
    } finally {
      if (epoch === switchEpoch && projectId.value === expectedProject) {
        actionAbort = null
        actionBusy.value = false
        persist()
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
    actionError.value = ''
    try {
      const res = await steerAssistantAgent(sid, trimmed)
      if (res.queued) {
        messages.value = [...messages.value, { id: makeId('u'), role: 'user', content: trimmed }]
        if (res.invalidated_approval) {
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
      actionError.value = errorMessage(err)
      return { queued: false }
    }
  }

  function clearConversation() {
    ++switchEpoch
    seqTracker.reset()
    authorization.value = null
    const sid = sessionId.value
    abortInFlight()
    if (sid) void cancelAssistantAgent(sid).catch(() => {})
    messages.value = []
    sessionId.value = ''
    pendingApproval.value = null
    taskState.value = null
    actionError.value = ''
    statusText.value = ''
    persist()
  }

  onBeforeUnmount(() => {
    abortInFlight()
  })

  return {
    messages,
    sessionId,
    sending,
    statusText,
    authorization,
    taskState,
    pendingApproval,
    approvalInvalid,
    authBusy,
    actionBusy,
    actionError,
    agentContext,
    send,
    steer,
    stop,
    retryLast,
    handleApproval,
    grantAuthorization,
    uploadAttachment,
    clearConversation,
  }
}
