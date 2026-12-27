import { authHeaders, buildApiUrl, invalidateApiCache } from '@/api/client'

export interface AgentChatMessage {
  role: 'user' | 'assistant'
  content: string
}

export type CreatorTask = 'edit' | 'fill_manifest' | 'validate_fix'

export interface AgentContextPayload {
  creator_task?: CreatorTask
  route: string
  game_key?: string
  world_id?: string
  adventure_id?: string
  book_id?: string
  project_id?: string
  task_action?: 'continue'
}

export type AgentAuthorizationMode = 'suggest' | 'routine' | 'task'

export interface AgentAuthorization {
  mode: AgentAuthorizationMode
  scope: Record<string, string>
  domains: string[]
  expires_at: number
  max_steps: number
  remaining_steps: number
}

export interface AgentTaskState {
  task_id?: string
  status: string
  completed_steps: number
  total_steps?: number
  used_tokens?: number
  token_budget?: number
  usage_complete?: boolean
  budget_reason?: 'tokens' | 'steps'
  pause_reason?: string
  completion_evidence?: Record<string, unknown>
  diagnostics?: Record<string, unknown>
  error?: string
}

export interface AgentCapability {
  name: string
  label: string
  domain: string
  version: number
  effect: string
  automatic: boolean
  description: string
  requires_confirmation?: boolean
}

export interface AgentDraftReview {
  ok?: boolean
  draft?: unknown
  plan_digest?: string
  blockers?: unknown[]
  kind?: string
  text?: string
  [key: string]: unknown
}

export interface AgentTaskPlanStep {
  id?: string
  title?: string
  summary?: string
  path?: string
  action?: string
  status?: 'pending' | 'in_progress' | 'done' | 'skipped'
}

export interface AgentTaskPlan {
  goal?: string
  intent?: string
  steps: AgentTaskPlanStep[]
}

export interface AgentApproval {
  approval_id: string
  plan_digest: string
  tool: string
  label?: string
  arguments?: unknown
  expires_at?: number | string
  recovery_required?: boolean
  expired?: boolean
  resumable?: boolean
  execution_status?: string
  execution_state?: Record<string, unknown>
  batch_items?: unknown[]
  preview?: unknown
}

export interface AgentSessionSnapshot {
  ok?: boolean
  session_id: string
  pending: AgentApproval | null
  drafts: Record<string, AgentDraftReview>
  receipts: Array<{ approval_id: string; plan_digest: string; result?: unknown }>
  status?: string
  authorization?: AgentAuthorization | null
  task?: AgentTaskState | null
  task_plan?: AgentTaskPlan | null
  last_event_seq?: number
  memory?: AgentChatMessage[]
  recent_events?: Array<{ seq: number; event: string; payload?: Record<string, unknown> }>
}

export interface AgentConfirmResult {
  approval_id?: string
  recovery_required?: boolean
  ok: boolean
  result?: unknown
  navigation?: { route: string; query?: Record<string, unknown> }
  cancelled?: boolean
  partial?: boolean
  pending?: AgentApproval | null
  next_approval?: AgentApproval | null
  error?: string
}

export interface AgentSourceCitation {
  source: string
  heading: string
}

export interface AgentStreamHandlers {
  onDelta: (text: string) => void
  onSources?: (sources: AgentSourceCitation[]) => void
  onReset?: () => void
  onAgentEvent?: (event: string, payload: Record<string, unknown>) => void
  onInterrupted?: () => void
  onConfirmResult?: (result: AgentConfirmResult) => void
}

const RECOVERABLE_SESSION_ERROR_CODES = new Set([
  'AGENT_SESSION_EXPIRED',
  'AGENT_SESSION_SCOPE_MISMATCH',
  'AGENT_TASK_CONTEXT_CHANGED',
])

export function isRecoverableAgentSessionError(err: unknown): boolean {
  const code = String((err as { code?: unknown } | null)?.code || '')
  return RECOVERABLE_SESSION_ERROR_CODES.has(code)
}

function parseJsonObject(raw: string): Record<string, unknown> {
  try {
    const val = JSON.parse(raw) as unknown
    return val && typeof val === 'object' && !Array.isArray(val) ? (val as Record<string, unknown>) : {}
  } catch {
    return {}
  }
}

async function readErrorMessage(resp: Response): Promise<string> {
  try {
    const data = (await resp.json()) as { error?: unknown; message?: unknown }
    if (typeof data.error === 'string' && data.error) return data.error
    if (typeof data.message === 'string' && data.message) return data.message
  } catch { /* ignore */ }
  return `HTTP ${resp.status}`
}

async function consumeSseResponse(resp: Response, handlers: AgentStreamHandlers): Promise<void> {
  if (!resp.body) return
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  const handleBlock = (block: string): boolean => {
    const lines = block.split(/\r?\n/)
    const event = lines.find(l => l.startsWith('event:'))?.slice(6).trim() || 'message'
    const data = lines
      .filter(l => l.startsWith('data:'))
      .map(l => l.slice(5).replace(/^ /, ''))
      .join('\n')
    if (event === 'done') return true
    if (!data) return false
    const payload = parseJsonObject(data)

    if (event === 'error') {
      const code = typeof payload.error_code === 'string' && payload.error_code
        ? payload.error_code
        : (typeof payload.code === 'string' ? payload.code : '')
      const msg = typeof payload.error === 'string' && payload.error ? payload.error : 'Agent request failed'
      throw Object.assign(new Error(msg), code ? { code } : {})
    }
    if (event === 'confirm_result') {
      handlers.onConfirmResult?.(payload as unknown as AgentConfirmResult)
      return false
    }
    if (event === 'sources') {
      const list = Array.isArray(payload.sources)
        ? payload.sources.filter(
            (s): s is AgentSourceCitation =>
              Boolean(s && typeof s === 'object' && typeof (s as Record<string, unknown>).source === 'string'),
          )
        : []
      handlers.onSources?.(list)
      return false
    }
    if (event === 'reset') {
      handlers.onReset?.()
      return false
    }
    if (
      event === 'session' || event === 'status' || event === 'tool_start' || event === 'tool_result'
      || event === 'draft' || event === 'approval' || event === 'navigate' || event === 'authorization'
      || event === 'task' || event === 'plan' || event === 'steering_applied'
    ) {
      handlers.onAgentEvent?.(event, payload)
    }
    if (typeof payload.delta === 'string') handlers.onDelta(payload.delta)
    return false
  }

  const flush = (final = false): boolean => {
    while (true) {
      const match = buffer.match(/\r?\n\r?\n/)
      if (!match || match.index === undefined) break
      const block = buffer.slice(0, match.index)
      buffer = buffer.slice(match.index + match[0].length)
      if (handleBlock(block)) return true
    }
    if (final && buffer.trim()) {
      const done = handleBlock(buffer)
      buffer = ''
      return done
    }
    return false
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) {
        buffer += decoder.decode()
        if (!flush(true)) handlers.onInterrupted?.()
        return
      }
      buffer += decoder.decode(value, { stream: true })
      if (flush()) {
        await reader.cancel()
        return
      }
    }
  } finally {
    reader.releaseLock()
  }
}

async function agentRequestJson<T>(path: string, body?: Record<string, unknown>): Promise<T> {
  const method = body ? 'POST' : 'GET'
  const resp = await fetch(buildApiUrl(path), {
    method,
    headers: authHeaders(undefined, Boolean(body), method, path),
    ...(body ? { body: JSON.stringify(body) } : {}),
    credentials: 'include',
  })
  const data = (await resp.json().catch(() => ({}))) as Record<string, unknown>
  if (!resp.ok) {
    throw Object.assign(new Error(typeof data.error === 'string' && data.error ? data.error : `HTTP ${resp.status}`), {
      status: resp.status,
      code: data.error_code,
    })
  }
  return data as T
}

export async function streamAssistantAgent(
  messages: AgentChatMessage[],
  language: string,
  handlers: AgentStreamHandlers,
  options?: { signal?: AbortSignal; sessionId?: string; context?: AgentContextPayload },
): Promise<void> {
  const path = '/assistant/agent/run'
  const resp = await fetch(buildApiUrl(path), {
    method: 'POST',
    headers: authHeaders(undefined, true, 'POST', path),
    body: JSON.stringify({
      messages,
      language,
      ...(options?.sessionId ? { session_id: options.sessionId } : {}),
      ...(options?.context ? { context: options.context } : {}),
    }),
    signal: options?.signal,
    credentials: 'include',
  })
  if (!resp.ok || !resp.body) throw new Error(await readErrorMessage(resp))
  await consumeSseResponse(resp, handlers)
  invalidateApiCache()
}

export async function streamAssistantAgentConfirm(
  sessionId: string,
  approvalId: string,
  planDigest: string,
  approved: boolean,
  handlers: AgentStreamHandlers,
  signal?: AbortSignal,
  options?: { continueTask?: boolean },
): Promise<void> {
  const path = '/assistant/agent/confirm'
  const resp = await fetch(buildApiUrl(path), {
    method: 'POST',
    headers: authHeaders(undefined, true, 'POST', path),
    body: JSON.stringify({
      session_id: sessionId,
      approval_id: approvalId,
      plan_digest: planDigest,
      approved,
      ...(options?.continueTask ? { continue_task: true } : {}),
    }),
    signal,
    credentials: 'include',
  })
  if (!resp.ok || !resp.body) throw new Error(await readErrorMessage(resp))
  await consumeSseResponse(resp, handlers)
  invalidateApiCache()
}

export async function streamAssistantAgentResume(
  sessionId: string,
  approvalId: string,
  planDigest: string,
  handlers: AgentStreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const path = '/assistant/agent/resume'
  const resp = await fetch(buildApiUrl(path), {
    method: 'POST',
    headers: authHeaders(undefined, true, 'POST', path),
    body: JSON.stringify({ session_id: sessionId, approval_id: approvalId, plan_digest: planDigest }),
    signal,
    credentials: 'include',
  })
  if (!resp.ok || !resp.body) throw new Error(await readErrorMessage(resp))
  await consumeSseResponse(resp, handlers)
  invalidateApiCache()
}

export function reviewAssistantAgent(sessionId: string, draftId: string, draft: unknown) {
  return agentRequestJson<{ ok: boolean; draft_id: string; review: AgentDraftReview; approval?: AgentApproval }>(
    '/assistant/agent/review',
    { session_id: sessionId, draft_id: draftId, draft },
  )
}

export function getAssistantAgentSession(sessionId: string) {
  return agentRequestJson<AgentSessionSnapshot>(`/assistant/agent/session/${encodeURIComponent(sessionId)}`)
}

export function getAssistantAgentCapabilities(query: { q?: string; domain?: string; offset?: number; game_key?: string } = {}) {
  const sp = new URLSearchParams()
  if (query.q?.trim()) sp.set('q', query.q.trim())
  if (query.domain?.trim()) sp.set('domain', query.domain.trim())
  if (query.game_key?.trim()) sp.set('game_key', query.game_key.trim())
  if (typeof query.offset === 'number' && query.offset > 0) sp.set('offset', String(Math.floor(query.offset)))
  const qs = sp.toString()
  return agentRequestJson<{
    ok?: boolean
    capabilities?: AgentCapability[]
    domains?: Array<{ domain: string; count?: number }>
    total?: number
    offset?: number
    has_more?: boolean
    revision?: string
    discovery_hint?: string
  }>(`/assistant/agent/capabilities${qs ? `?${qs}` : ''}`)
}

export function authorizeAssistantAgent(input: {
  session_id?: string
  mode: AgentAuthorizationMode
  scope?: Record<string, string>
  domains?: string[]
  max_steps?: number
}) {
  return agentRequestJson<{ ok?: boolean; session_id: string; authorization: AgentAuthorization | null }>(
    '/assistant/agent/authorization',
    { ...input, max_steps: Math.min(64, Math.max(1, input.max_steps ?? 32)) },
  )
}

export function cancelAssistantAgent(sessionId: string) {
  return agentRequestJson<{ ok?: boolean; cancelled?: boolean }>('/assistant/agent/cancel', { session_id: sessionId })
}

export function steerAssistantAgent(sessionId: string, text: string) {
  return agentRequestJson<{
    ok?: boolean
    session_id?: string
    queued?: boolean
    active?: boolean
    task_id?: string
    seq?: number
    queue_size?: number
    rejected_reason?: string
    invalidated_approval?: boolean
    committed_changes?: unknown[]
  }>(
    '/assistant/agent/steer',
    { session_id: sessionId, text },
  )
}

export async function uploadAssistantAttachment(file: File, sessionId?: string): Promise<Record<string, unknown>> {
  const path = '/assistant/agent/attachments'
  const form = new FormData()
  form.append('file', file)
  if (sessionId) form.append('session_id', sessionId)
  const resp = await fetch(buildApiUrl(path), {
    method: 'POST',
    headers: authHeaders(undefined, false, 'POST', path),
    body: form,
    credentials: 'include',
  })
  const data = (await resp.json().catch(() => ({}))) as Record<string, unknown>
  if (!resp.ok) throw new Error(typeof data.error === 'string' && data.error ? data.error : `HTTP ${resp.status}`)
  return data
}

export async function speakAssistantText(text: string, language: string): Promise<Blob> {
  const path = '/assistant/speech'
  const resp = await fetch(buildApiUrl(path), {
    method: 'POST',
    headers: authHeaders(undefined, true, 'POST', path),
    body: JSON.stringify({ text, language }),
    credentials: 'include',
  })
  if (!resp.ok) throw new Error(await readErrorMessage(resp))
  return resp.blob()
}

/** Transcribe DF Agent voice input via owner-only /api/assistant/transcription (NEVER /asr/test). */
export async function transcribeAssistantAudio(audioBlob: Blob, language = ''): Promise<string> {
  const qs = language.trim() ? `?lang=${encodeURIComponent(language.trim())}` : ''
  const path = `/assistant/transcription${qs}`
  const headers = authHeaders(
    { 'Content-Type': audioBlob.type || 'audio/webm' },
    false,
    'POST',
    path,
  )
  const resp = await fetch(buildApiUrl(path), {
    method: 'POST',
    headers,
    body: audioBlob,
    credentials: 'include',
  })
  const data = (await resp.json().catch(() => ({}))) as { ok?: boolean; text?: string; error?: string }
  if (!resp.ok || data.ok === false) {
    throw new Error(typeof data.error === 'string' && data.error ? data.error : `HTTP ${resp.status}`)
  }
  return String(data.text || '').trim()
}
