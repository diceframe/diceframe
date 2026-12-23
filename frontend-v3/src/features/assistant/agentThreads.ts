import type { AgentUiMessage } from './AgentMessageItem.vue'

export interface StoredThread {
  id: string
  title: string
  sessionId?: string
  updatedAt: number
  messages: AgentUiMessage[]
}

export type UiMessage = AgentUiMessage

export const AGENT_THREADS_KEY = 'df_v3_agent_threads_v2'
const MAX_STORED_THREADS = 30

export function loadStoredThreads(): StoredThread[] {
  try {
    const raw = JSON.parse(localStorage.getItem(AGENT_THREADS_KEY) || '[]') as StoredThread[]
    if (Array.isArray(raw) && raw.length) return raw
  } catch { /* ignore */ }
  return []
}

export function persistStoredThreads(threads: StoredThread[]): void {
  try {
    localStorage.setItem(AGENT_THREADS_KEY, JSON.stringify(threads.slice(0, MAX_STORED_THREADS)))
  } catch { /* ignore */ }
}

export function createStoredThread(title: string): StoredThread {
  return {
    id: `th_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
    title,
    updatedAt: Date.now(),
    messages: [],
  }
}

export function findLastUserMessageIndex(messages: AgentUiMessage[]): number {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i]?.role === 'user') return i
  }
  return -1
}
