import type { AgentUiMessage } from '@/features/assistant/AgentMessageItem.vue'
import type { CreatorTask } from '@/features/assistant/api'

export type CreatorChatMessage = AgentUiMessage & { operation?: CreatorTask }

const MAX_MESSAGES = 30
const STORAGE_PREFIX = 'df_v3_creator_copilot'

function storageKey(projectId: string, kind: 'messages' | 'session'): string {
  return `${STORAGE_PREFIX}_${kind}_${encodeURIComponent(projectId)}`
}

export function readStoredMessages(projectId: string): CreatorChatMessage[] {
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

export function readStoredSession(projectId: string): string {
  if (!projectId) return ''
  try {
    return localStorage.getItem(storageKey(projectId, 'session'))?.trim() || ''
  } catch {
    return ''
  }
}

export function writeStoredState(projectId: string, msgs: CreatorChatMessage[], sid: string): void {
  if (!projectId) return
  try {
    localStorage.setItem(storageKey(projectId, 'messages'), JSON.stringify(msgs.slice(-MAX_MESSAGES)))
    if (sid) localStorage.setItem(storageKey(projectId, 'session'), sid)
    else localStorage.removeItem(storageKey(projectId, 'session'))
  } catch { /* ignore storage restrictions */ }
}
