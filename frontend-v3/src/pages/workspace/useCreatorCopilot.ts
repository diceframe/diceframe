import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import {
  authorizeAssistantAgent,
  cancelAssistantAgent,
  getAssistantAgentSession,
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
import { normalizeApproval, safeAgentNavigation } from '@/features/assistant/agentNavigation'
import type { AgentUiMessage } from '@/features/assistant/AgentMessageItem.vue'
import { errorMessage } from '@/api/client'

export type StudioProjectKind = 'manuscript' | 'adventure' | 'rule' | 'gameplay' | 'toolkit'

const MAX_MESSAGES = 30
const STORAGE_PREFIX = 'df_v3_creator_copilot'

export const CREATOR_MUTATION_TOOLS = new Set([
  'creator_project_update',
  'creator_manuscript_create',
  'creator_manuscript_patch',
  'creator_project_compile',
  'creator_project_undo',
])

export interface CreatorFileChange {
  tool: string
  paths: string[]
  revision?: number
}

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

export function extractCreatorFileChanges(payload: Record<string, unknown>): CreatorFileChange | null {
  const tool = typeof payload.tool === 'string' ? payload.tool : ''
  if (!CREATOR_MUTATION_TOOLS.has(tool)) return null
  if (payload.ok === false) return null

  const result = payload.result as Record<string, unknown> | undefined
  if (!result || typeof result !== 'object' || result.ok === false) return null

  const paths = new Set<string>()
  const addPath = (val: unknown) => {
    if (typeof val === 'string' && val.trim()) paths.add(val.trim())
  }
  const addList = (val: unknown) => {
    if (Array.isArray(val)) val.forEach(addPath)
  }

  addList(result.changed)
  addPath(result.path)
  addList(result.compiled_paths)
  if (!paths.size) {
    const project = result.project as Record<string, unknown> | undefined
    const filesObj = (result.files ?? project?.files) as Record<string, unknown> | undefined
    if (filesObj && typeof filesObj === 'object') {
      Object.keys(filesObj).forEach(addPath)
    }
  }

  const projectObj = result.project as Record<string, unknown> | undefined
  const revision = typeof result.revision === 'number'
    ? result.revision
    : typeof projectObj?.revision === 'number'
      ? projectObj.revision
      : undefined

  if (!paths.size && tool !== 'creator_project_compile' && tool !== 'creator_project_undo') return null
  return { tool, paths: [...paths], revision }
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
      pendingApproval.value = normalizeApproval(snap.pending)
      authorization.value = snap.authorization ?? null
      taskState.value = snap.task ?? null
      statusText.value = snap.status || ''
    } catch {
      if (epoch !== switchEpoch || projectId.value !== expectedProject) return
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

  function buildStreamHandlers(assistantMsg: AgentUiMessage, isCurrent: () => boolean) {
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
          sessionId.value = payload.session_id
        } else if (event === 'status') {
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
          const name = String(payload.tool || '')
          const list = assistantMsg.tools || []
          const target = [...list].reverse().find(tc => tc.tool === name && tc.status === 'running')
            || [...list].reverse().find(tc => tc.status === 'running')
          const ok = payload.ok !== false
          if (target) {
            target.status = ok ? 'done' : 'error'
            target.result = payload.result
            target.summary = typeof payload.error === 'string' ? payload.error : undefined
          } else if (name) {
            assistantMsg.tools = [
              ...list,
              { id: makeId('t'), tool: name, status: ok ? 'done' : 'error', result: payload.result },
            ]
          }
          const change = extractCreatorFileChanges(payload)
          if (change) onFilesChanged?.(change)
        }
      },
      onConfirmResult(result: AgentConfirmResult) {
        if (!isCurrent()) return
        if (!result.ok && result.error) actionError.value = result.error
        if (result.pending) pendingApproval.value = normalizeApproval(result.pending)
        else if (result.ok || result.cancelled) pendingApproval.value = null
      },
    }
  }

  async function send(text: string, contextNote = '', continuing = false): Promise<void> {
    const trimmed = text.trim()
    if (!trimmed || !projectId.value || sending.value) return
    actionError.value = ''

    const history: AgentChatMessage[] = messages.value
      .filter(m => m.content.trim())
      .map(m => ({ role: m.role, content: m.content.slice(0, 8000) }))
    const finalUserContent = contextNote ? `${trimmed}\n\n${contextNote}` : trimmed
    history.push({ role: 'user', content: finalUserContent.slice(0, 8000) })

    const userMsg: AgentUiMessage = { id: makeId('u'), role: 'user', content: trimmed }
    const assistantMsg: AgentUiMessage = { id: makeId('a'), role: 'assistant', content: '', tools: [] }
    messages.value = [...messages.value, userMsg, assistantMsg]

    sending.value = true
    statusText.value = ''
    streamAbort = new AbortController()
    const signal = streamAbort.signal
    const epoch = switchEpoch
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
    if (sending.value) return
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
    if (!approval || !sid || actionBusy.value) return
    if (mode === 'resume' && (!approval.resumable || approvalInvalid.value)) return

    actionBusy.value = true
    actionError.value = ''
    actionAbort = new AbortController()
    const signal = actionAbort.signal
    const epoch = switchEpoch
    const expectedProject = projectId.value
    const isCurrent = () => epoch === switchEpoch && projectId.value === expectedProject && !signal.aborted

    let assistantMsg = messages.value[messages.value.length - 1]
    if (!assistantMsg || assistantMsg.role !== 'assistant') {
      assistantMsg = { id: makeId('a'), role: 'assistant', content: '', tools: [] }
      messages.value = [...messages.value, assistantMsg]
    }
    const handlers = buildStreamHandlers(assistantMsg, isCurrent)

    try {
      if (mode === 'resume') {
        await streamAssistantAgentResume(sid, approval.approval_id, approval.plan_digest, handlers, signal)
      } else {
        await streamAssistantAgentConfirm(sid, approval.approval_id, approval.plan_digest, mode === 'confirm', handlers, signal)
      }
      if (isCurrent() && mode === 'cancel') pendingApproval.value = null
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
    authBusy.value = true
    actionError.value = ''
    try {
      const res = await authorizeAssistantAgent({
        session_id: sessionId.value || undefined,
        mode: payload.mode,
        scope: payload.scope,
        max_steps: payload.max_steps,
      })
      if (res.session_id) sessionId.value = res.session_id
      authorization.value = res.authorization ?? null
      persist()
    } catch (err) {
      actionError.value = errorMessage(err)
    } finally {
      authBusy.value = false
    }
  }

  async function uploadAttachment(file: File): Promise<{ name: string; chars?: number } | null> {
    try {
      const res = await uploadAssistantAttachment(file, sessionId.value || undefined)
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

  function clearConversation() {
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
    stop,
    retryLast,
    handleApproval,
    grantAuthorization,
    uploadAttachment,
    clearConversation,
  }
}
