import { api, apiBlob } from '../client'

export type HandoffStrategy = 'fast_forward' | 'overwrite' | 'keep_both'

export type HandoffCompareStatus =
  | 'up_to_date'
  | 'remote_newer'
  | 'local_newer'
  | 'local_only'
  | 'remote_only'
  | 'conflict'

export interface HandoffCatalogEntry {
  sync_id: string
  game_key?: string
  world_name: string
  rule_name: string
  run_id?: string
  round_number: number
  state_sha256: string
  last_synced_sha256?: string
  last_synced_at?: string
  memory_count: number
}

export interface HandoffCatalogResponse {
  ok: boolean
  schema_version: number
  server_instance_id: string
  install_id: string
  games: HandoffCatalogEntry[]
}

export interface HandoffPeer {
  id: string
  label: string
  url: string
  server_instance_id?: string
  supports_handoff: boolean
  paired_at?: string
}

export interface HandoffCompareRow {
  sync_id: string
  world_name: string
  rule_name: string
  status: HandoffCompareStatus
  local: HandoffCatalogEntry | null
  remote: HandoffCatalogEntry | null
}

export interface HandoffCompareResponse {
  ok: boolean
  mode: 'handoff' | 'legacy_compat' | 'webdav'
  peer_id?: string
  peer_label?: string
  items: HandoffCompareRow[]
}

export interface HandoffImportResult {
  ok: boolean
  action?: string
  sync_id?: string
  game_key?: string
  backup_file?: string
  round_number?: number
  memories_restored?: number
}

export interface HandoffWebdavConfig {
  enabled: boolean
  url: string
  username: string
  remote_dir: string
  encrypted: boolean
  password_configured: boolean
  passphrase_configured: boolean
}

export const handoffApi = {
  catalog: () => api<HandoffCatalogResponse>('/sync/handoff/catalog'),

  exportPackage: (syncId: string) =>
    apiBlob(`/sync/handoff/packages/${encodeURIComponent(syncId)}`),

  importPackage: (file: File, strategy: HandoffStrategy = 'fast_forward') => {
    const form = new FormData()
    form.append('file', file, file.name)
    return api<HandoffImportResult>(
      `/sync/handoff/packages/import?strategy=${encodeURIComponent(strategy)}`,
      { method: 'POST', body: form },
    )
  },

  listPeers: () => api<{ ok: boolean; peers: HandoffPeer[] }>('/sync/handoff/peers'),

  pairPeer: (payload: { url: string; code?: string; access_password?: string; label?: string }) =>
    api<{ ok: boolean; peer: HandoffPeer }>('/sync/handoff/peers/pair', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  deletePeer: (peerId: string) =>
    api<{ ok: boolean }>(`/sync/handoff/peers/${encodeURIComponent(peerId)}`, {
      method: 'DELETE',
    }),

  comparePeer: (peerId: string) =>
    api<HandoffCompareResponse>(`/sync/handoff/peers/${encodeURIComponent(peerId)}/compare`),

  pullPeer: (peerId: string, syncId: string, strategy: HandoffStrategy = 'fast_forward') =>
    api<HandoffImportResult>(`/sync/handoff/peers/${encodeURIComponent(peerId)}/pull`, {
      method: 'POST',
      body: JSON.stringify({ sync_id: syncId, strategy }),
    }),

  pushPeer: (peerId: string, syncId: string, strategy: HandoffStrategy = 'fast_forward') =>
    api<{ ok: boolean; sync_id: string }>(`/sync/handoff/peers/${encodeURIComponent(peerId)}/push`, {
      method: 'POST',
      body: JSON.stringify({ sync_id: syncId, strategy }),
    }),

  getWebdavConfig: () =>
    api<{ ok: boolean; webdav: HandoffWebdavConfig }>('/sync/handoff/webdav/config'),

  saveWebdavConfig: (payload: {
    enabled: boolean
    url: string
    username: string
    password?: string
    remote_dir: string
    encrypted: boolean
    passphrase?: string
  }) =>
    api<{ ok: boolean; webdav: HandoffWebdavConfig }>('/sync/handoff/webdav/config', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  compareWebdav: () => api<HandoffCompareResponse>('/sync/handoff/webdav/compare'),

  pushWebdav: (syncId: string, strategy: HandoffStrategy = 'fast_forward') =>
    api<{ ok: boolean; sync_id: string; encrypted: boolean; wire_bytes: number; round_number: number }>(
      '/sync/handoff/webdav/push',
      {
        method: 'POST',
        body: JSON.stringify({ sync_id: syncId, strategy }),
      },
    ),

  pullWebdav: (syncId: string, strategy: HandoffStrategy = 'fast_forward') =>
    api<HandoffImportResult>('/sync/handoff/webdav/pull', {
      method: 'POST',
      body: JSON.stringify({ sync_id: syncId, strategy }),
    }),
}
