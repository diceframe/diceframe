import type { AgentApproval } from './api'

export interface SafeAgentNavigation {
  route: string
  query?: Record<string, string>
}

export const AGENT_DOMAIN_REFRESH_EVENT = 'diceframe:agent-domain-refresh'

export interface AgentDomainRefreshDetail {
  tool?: string
  domains?: string[]
  timestamp: number
}

const NAV_ROUTES = new Set([
  'overview',
  'create',
  'play',
  'characters',
  'library',
  'creator',
  'map',
  'tactical-scene',
  'lorebook',
  'worlds',
  'adventures',
  'modules',
  'memory',
  'logs',
  'rules',
  'settings',
  'plugins',
])

const NAV_QUERY_KEYS = new Set(['game', 'section', 'world', 'book', 'adventure', 'intent'])
const SECRET_KEY_RE = /(token|secret|password|key|cookie|auth)/i

export function safeAgentNavigation(value: unknown): SafeAgentNavigation | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const record = value as Record<string, unknown>
  if ('url' in record || 'hash' in record) return null
  let route = typeof record.route === 'string' ? record.route.trim() : ''
  if (route.startsWith('/')) route = route.slice(1)
  if (!NAV_ROUTES.has(route) || route.includes(':') || /javascript|https?|url|hash/i.test(route)) {
    return null
  }
  const query: Record<string, string> = {}
  if (record.query && typeof record.query === 'object' && !Array.isArray(record.query)) {
    for (const [key, raw] of Object.entries(record.query as Record<string, unknown>)) {
      if (!NAV_QUERY_KEYS.has(key) || SECRET_KEY_RE.test(key)) return null
      if (typeof raw !== 'string' && typeof raw !== 'number' && typeof raw !== 'boolean') continue
      const text = String(raw)
      if (text.length <= 200 && !/javascript:|https?:\/\//i.test(text)) {
        query[key] = text
      }
    }
  }
  return { route, ...(Object.keys(query).length ? { query } : {}) }
}

export function toRouterLocation(nav: SafeAgentNavigation): { path: string; query?: Record<string, string> } {
  return {
    path: `/${nav.route}`,
    ...(nav.query && Object.keys(nav.query).length ? { query: nav.query } : {}),
  }
}

export function isApprovalExpired(approval: AgentApproval, nowMs = Date.now()): boolean {
  if (approval.recovery_required) return true
  if (approval.resumable) return false
  if (approval.expires_at === undefined || approval.expires_at === null) return false
  const raw = typeof approval.expires_at === 'number' || /^\d+(?:\.\d+)?$/.test(String(approval.expires_at))
    ? Number(approval.expires_at) * (Number(approval.expires_at) < 10_000_000_000 ? 1000 : 1)
    : Date.parse(String(approval.expires_at))
  return Number.isFinite(raw) && raw <= nowMs
}

export function normalizeApproval(value: unknown, nowMs = Date.now()): AgentApproval | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const record = value as Record<string, unknown>
  if (
    typeof record.approval_id !== 'string'
    || typeof record.plan_digest !== 'string'
    || typeof record.tool !== 'string'
  ) {
    return null
  }
  const approval: AgentApproval = {
    approval_id: record.approval_id,
    plan_digest: record.plan_digest,
    tool: record.tool,
    label: typeof record.label === 'string' ? record.label : undefined,
    arguments: record.arguments,
    expires_at: typeof record.expires_at === 'number' || typeof record.expires_at === 'string'
      ? record.expires_at
      : undefined,
    preview: record.preview,
    recovery_required: record.recovery_required === true,
    resumable: record.resumable === true,
    execution_status: typeof record.execution_status === 'string' ? record.execution_status : undefined,
    execution_state: record.execution_state && typeof record.execution_state === 'object' && !Array.isArray(record.execution_state)
      ? (record.execution_state as Record<string, unknown>)
      : undefined,
  }
  const expired = record.expired === true || isApprovalExpired(approval, nowMs)
  return { ...approval, ...(expired ? { expired: true } : {}) }
}

const READ_ONLY_TOOL_RE = /^(get|list|read|search|inspect|query|fetch|discover|preview|navigate)_/i

export function isMutatingTool(toolName: string, effect?: string): boolean {
  if (effect === 'read') return false
  if (effect === 'write' || effect === 'mutate' || effect === 'delete') return true
  const name = String(toolName || '').trim()
  if (!name || name === 'navigate') return false
  return !READ_ONLY_TOOL_RE.test(name)
}

export function dispatchAgentDomainRefresh(detail: { tool?: string; domains?: string[] }): void {
  if (typeof window === 'undefined') return
  const payload: AgentDomainRefreshDetail = {
    tool: detail.tool,
    domains: detail.domains,
    timestamp: Date.now(),
  }
  window.dispatchEvent(new CustomEvent<AgentDomainRefreshDetail>(AGENT_DOMAIN_REFRESH_EVENT, { detail: payload }))
}
