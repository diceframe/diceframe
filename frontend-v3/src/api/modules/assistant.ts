import { api } from '../client'

export const assistantApi = {
  chat: (messages: Array<{ role: string; content: string }>, gameKey = '') =>
    api<{ ok?: boolean; reply?: string; content?: string; text?: string }>('/assistant/chat', {
      method: 'POST',
      body: JSON.stringify({ messages, game_key: gameKey || undefined }),
    }),
  capabilities: () => api<Record<string, unknown>>('/assistant/agent/capabilities'),
  plan: (goal: string, gameKey = '') =>
    api<Record<string, unknown>>('/assistant/agent/plan', {
      method: 'POST',
      body: JSON.stringify({ goal, prompt: goal, game_key: gameKey || undefined }),
    }),
}
