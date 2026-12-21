import { api, apiBlob } from '../client'
import type { LoreEntry, LorebookCard, WorldSummary } from '../types'

export interface LoreBindingItem {
  id: string
  book_id: string
  scope_kind: string
  scope_id: string
  role?: string
  order?: number
}

export interface LoreImportPreviewResponse {
  ok?: boolean
  format?: string
  name?: string
  entries?: LoreEntry[]
  counts?: { entries: number; mapped: number; warnings: number; unsupported: number }
  warnings?: string[]
  character?: { name: string; book_name?: string; entries: number } | null
  summary?: Record<string, unknown>
  plan_digest?: string
  commit_plan?: {
    operations?: Array<{ action?: string; existing_ref?: unknown; name?: string; id?: string }>
    unresolved_references?: unknown[]
    duplicate_policy?: string
  }
}

export interface LoreProjectionItem {
  entry_id?: string
  visible: boolean
  audience?: string
  visibility?: string
  visible_to?: string[]
  reason?: string
}

export interface LorePerspectivePreviewResponse {
  ok?: boolean
  viewer?: string | { kind?: string; uid?: string; name?: string }
  summary?: {
    total: number
    visible: number
    public: number
    character_only: number
    gm_secret: number
  }
  projections?: Record<string, LoreProjectionItem>
}

export interface ContentRecoveryOperation {
  operation_id: string
  kind: string
  label: string
  target_name: string
  target_count: number
  created_at: string
  status: string
  can_undo: boolean
  can_restore: boolean
}

export interface ContentRecoveryApproval {
  session_id: string
  approval_id: string
  plan_digest: string
  label: string
  preview: {
    target_name: string
    target_count?: number
    recovery_hint?: string
  }
}

export const lorebookApi = {
  worlds: () => api<{ worlds?: WorldSummary[]; templates?: WorldSummary[] }>('/worlds'),
  createWorld: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; world?: WorldSummary; world_id?: string }>('/worlds', { method: 'POST', body: JSON.stringify(payload) }),
  updateWorld: (worldId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/worlds/${encodeURIComponent(worldId)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  updateWorldGmStyle: (worldId: string, gmStyle: Record<string, unknown> | null) =>
    api<{ ok?: boolean }>(`/worlds/${encodeURIComponent(worldId)}/gm-style`, {
      method: 'PUT',
      body: JSON.stringify({ gm_style: gmStyle }),
    }),
  cloneWorld: (worldId: string, name = '') =>
    api<{ ok?: boolean; world?: WorldSummary; world_id?: string; name?: string; language?: string }>('/worlds/clone-from-template', {
      method: 'POST',
      body: JSON.stringify({ template_id: worldId, ...(name ? { name } : {}) }),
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
    api<{ ok?: boolean; bindings?: LoreBindingItem[] }>(`/lorebooks/${encodeURIComponent(bookId)}/bindings`),
  addBinding: (bookId: string, binding: { id?: string; scope_kind: string; scope_id: string }) =>
    api<{ ok?: boolean; binding?: LoreBindingItem }>(`/lorebooks/${encodeURIComponent(bookId)}/bindings`, {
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
    api<LoreImportPreviewResponse>('/lorebooks/import/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  importBook: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; book_id?: string }>('/lorebooks/import', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  exportBook: (bookId: string) => apiBlob(`/lorebooks/${encodeURIComponent(bookId)}/export`),
  generateLore: (worldId: string, prompt: string, opts: { bookId?: string; language?: string; gameKey?: string } = {}) =>
    api<{ ok?: boolean; entries?: LoreEntry[] }>(`/lorebook/${encodeURIComponent(worldId)}/generate`, {
      method: 'POST',
      body: JSON.stringify({
        prompt,
        ...(opts.bookId ? { book_id: opts.bookId } : {}),
        ...(opts.language ? { language: opts.language } : {}),
        ...(opts.gameKey ? { game_key: opts.gameKey } : {}),
      }),
    }),
  worldPerspectivePreview: (worldId: string, params: { viewer?: string; game_key?: string } = {}) => {
    const sp = new URLSearchParams()
    if (params.viewer) sp.set('viewer', params.viewer)
    if (params.game_key) sp.set('game_key', params.game_key)
    const qs = sp.toString()
    return api<LorePerspectivePreviewResponse>(`/lorebook/${encodeURIComponent(worldId)}/preview${qs ? `?${qs}` : ''}`)
  },
  activationPreview: (payload: {
    book_id?: string
    game_key?: string
    action_text?: string
    text?: string
    viewer?: { is_gm?: boolean; uid?: string; name?: string }
    perspective?: string
  }) =>
    api<{
      ok?: boolean
      error?: string
      matched?: Array<Record<string, unknown>>
      entries?: Array<Record<string, unknown>>
      trace?: Array<Record<string, unknown>>
    }>('/lorebooks/activation-preview', {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        action_text: payload.action_text ?? payload.text ?? '',
      }),
    }),
  listContentOperations: () =>
    api<{ ok: boolean; operations?: ContentRecoveryOperation[]; error?: string }>('/assistant/agent/content-operations'),
  planContentRecovery: (tool: 'undo_content_operation' | 'restore_content_operation', operationId: string) =>
    api<{ ok: boolean; session_id: string; approval: Omit<ContentRecoveryApproval, 'session_id'>; error?: string }>(
      '/assistant/agent/plan',
      {
        method: 'POST',
        body: JSON.stringify({ tool, arguments: { operation_id: operationId } }),
      },
    ),
  confirmContentRecovery: (payload: {
    session_id: string
    approval_id: string
    plan_digest: string
    approved: boolean
  }) =>
    api<{ ok: boolean; cancelled?: boolean; result?: { ok: boolean; error?: string } }>('/assistant/agent/confirm', {
      method: 'POST',
      body: JSON.stringify(payload),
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
