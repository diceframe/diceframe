import { api, apiBlob } from '../client'
import type { LoreEntry, LorebookCard, WorldSummary } from '../types'

export const lorebookApi = {
  worlds: () => api<{ worlds?: WorldSummary[]; templates?: WorldSummary[] }>('/worlds'),
  createWorld: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; world?: WorldSummary }>('/worlds', { method: 'POST', body: JSON.stringify(payload) }),
  updateWorld: (worldId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/worlds/${encodeURIComponent(worldId)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  cloneWorld: (worldId: string) =>
    api<{ ok?: boolean; world?: WorldSummary }>('/worlds/clone-from-template', {
      method: 'POST',
      body: JSON.stringify({ template_id: worldId }),
    }),
  deleteWorld: (worldId: string) => api<{ ok?: boolean }>(`/worlds/${encodeURIComponent(worldId)}`, { method: 'DELETE' }),
  books: (worldId?: string, includeAll = false) => {
    const params = new URLSearchParams()
    if (worldId) params.set('world_id', worldId)
    if (includeAll || !worldId) params.set('scope', 'all')
    const qs = params.toString()
    return api<{ books?: LorebookCard[]; lorebooks?: LorebookCard[] }>(qs ? `/lorebooks?${qs}` : '/lorebooks')
  },
  listBindings: (bookId: string) =>
    api<{ bindings?: Array<Record<string, unknown>> }>(`/lorebooks/${encodeURIComponent(bookId)}/bindings`),
  addBinding: (bookId: string, binding: { id?: string; scope_kind: string; scope_id: string }) =>
    api<{ ok?: boolean; binding?: Record<string, unknown> }>(`/lorebooks/${encodeURIComponent(bookId)}/bindings`, {
      method: 'POST',
      body: JSON.stringify({
        id: binding.id || `bind_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
        ...binding,
      }),
    }),
  deleteBinding: (bindingId: string) =>
    api<{ ok?: boolean }>(`/lorebook-bindings/${encodeURIComponent(bindingId)}`, { method: 'DELETE' }),
  createBook: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; book?: LorebookCard }>('/lorebooks', { method: 'POST', body: JSON.stringify(payload) }),
  updateBook: (bookId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteBook: (bookId: string) => api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}`, { method: 'DELETE' }),
  importPreview: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; entries?: LoreEntry[]; name?: string; summary?: Record<string, unknown>; plan_digest?: string }>('/lorebooks/import/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  importBook: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>('/lorebooks/import', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  exportBook: (bookId: string) => apiBlob(`/lorebooks/${encodeURIComponent(bookId)}/export`),
  generateLore: (worldId: string, prompt: string, count = 4) =>
    api<{ ok?: boolean; entries?: LoreEntry[] }>(`/lorebook/${encodeURIComponent(worldId)}/generate`, {
      method: 'POST',
      body: JSON.stringify({ prompt, count }),
    }),
  worldPerspectivePreview: (worldId: string, params: { perspective?: string; character_id?: string } = {}) => {
    const sp = new URLSearchParams()
    if (params.perspective) sp.set('perspective', params.perspective)
    if (params.character_id) sp.set('character_id', params.character_id)
    const qs = sp.toString()
    return api<Record<string, unknown>>(`/lorebook/${encodeURIComponent(worldId)}/preview${qs ? `?${qs}` : ''}`)
  },
  activationPreview: (payload: {
    book_id?: string
    game_key?: string
    action_text?: string
    text?: string
    viewer?: { is_gm?: boolean; uid?: string; name?: string }
    perspective?: string
  }) =>
    api<{ matched?: Array<Record<string, unknown>>; entries?: Array<Record<string, unknown>>; trace?: Array<Record<string, unknown>> }>('/lorebooks/activation-preview', {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        action_text: payload.action_text ?? payload.text ?? '',
      }),
    }),
  moveEntry: (bookId: string, entryId: string, targetBookId: string) =>
    api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}/entries/${encodeURIComponent(entryId)}/move`, {
      method: 'POST',
      body: JSON.stringify({ target_book_id: targetBookId }),
    }),
  entries: (bookId: string) => api<{ entries: LoreEntry[] }>(`/lorebooks/${encodeURIComponent(bookId)}/entries`),
  createEntry: (bookId: string, entry: Partial<LoreEntry>) =>
    api<{ ok?: boolean; entry?: LoreEntry }>(`/lorebooks/${encodeURIComponent(bookId)}/entries`, { method: 'POST', body: JSON.stringify(entry) }),
  updateEntry: (bookId: string, entryId: string, entry: Partial<LoreEntry>) =>
    api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}/entries/${encodeURIComponent(entryId)}`, {
      method: 'PUT',
      body: JSON.stringify(entry),
    }),
  deleteEntry: (bookId: string, entryId: string) =>
    api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}/entries/${encodeURIComponent(entryId)}`, { method: 'DELETE' }),
}
