import { api } from '../client'

export type ContentSyncDecision = 'update' | 'duplicate' | 'skip'
export type ContentSyncAction = 'create' | 'update' | 'unchanged' | 'unsupported'

export interface ContentSyncSource {
  kind: 'device'
  id: string
}

export interface ContentSyncItem {
  client_ref: string
  kind: string
  format: string
  document: unknown
  canonical_hint?: string
}

export interface ContentSyncWarning {
  code: string
  message: string
}

export interface ContentSyncExisting {
  canonical_id: string
  state_token: string
  server_modified: boolean | null
  name?: string
  matched_by?: string
  entries_add?: number
  entries_update?: number
  entries_remove?: number
  other_matches?: string[]
}

export interface ContentSyncPlanItem {
  client_ref: string
  kind: string
  draft_digest: string
  action: ContentSyncAction
  existing: ContentSyncExisting | null
  allowed: ContentSyncDecision[]
  reason: string
  warnings?: ContentSyncWarning[]
}

export interface ContentSyncPreviewResponse {
  ok: true
  plan_digest: string
  items: ContentSyncPlanItem[]
  server_instance_id?: string
}

export interface ContentSyncCommitItem {
  client_ref: string
  kind?: string
  status: string
  canonical_id?: string
  state_token?: string
  entries_removed?: number
  detached_id?: string
  error_code?: string
  error?: string
}

export interface ContentSyncCommitResponse {
  ok: boolean
  items: ContentSyncCommitItem[]
  server_instance_id?: string
}

export const COMPENDIUM_FORMAT = 'foundry-compendium'
export const CONTENT_IMPORT_MAX_BYTES = 8 * 1024 * 1024
export const CLIENT_REF_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/

const INSTALL_ID_STORAGE_KEY = 'df_content_install_id'

export function previewContentImport(
  source: ContentSyncSource,
  items: ContentSyncItem[],
): Promise<ContentSyncPreviewResponse> {
  return api<ContentSyncPreviewResponse>('/content/import/preview', {
    method: 'POST',
    body: JSON.stringify({ source, items }),
  })
}

export function commitContentImport(
  source: ContentSyncSource,
  items: ContentSyncItem[],
  planDigest: string,
  decisions: Record<string, ContentSyncDecision>,
): Promise<ContentSyncCommitResponse> {
  return api<ContentSyncCommitResponse>('/content/import/commit', {
    method: 'POST',
    body: JSON.stringify({ source, items, plan_digest: planDigest, decisions }),
  })
}

export function compendiumSyncItem(clientRef: string, documentText: string): ContentSyncItem {
  return { client_ref: clientRef, kind: 'lorebook', format: COMPENDIUM_FORMAT, document: documentText }
}

export function contentInstallId(): string {
  try {
    let id = localStorage.getItem(INSTALL_ID_STORAGE_KEY)
    if (!id) {
      id = `web-${typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function' ? crypto.randomUUID() : Date.now().toString(36)}`
      localStorage.setItem(INSTALL_ID_STORAGE_KEY, id)
    }
    return id
  } catch {
    return `web-${Date.now().toString(36)}`
  }
}

export function compendiumClientRef(fileName: string): string {
  const base = fileName.replace(/\.[A-Za-z0-9]+$/, '')
  const slug = base.replace(/[^A-Za-z0-9_.:-]+/g, '-').replace(/^[-_.:]+|[-_.:]+$/g, '').slice(0, 100)
  return slug || 'pack'
}
