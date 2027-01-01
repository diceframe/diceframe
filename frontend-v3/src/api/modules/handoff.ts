import { api, apiBlob } from '../client'

export type HandoffStrategy = 'fast_forward' | 'overwrite' | 'copy'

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
  qr_transfer?: boolean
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
  memory_count?: number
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

export interface FullBackupSummary {
  schema_version: number
  app_version: string
  created_at: string
  include_secrets: boolean
  encrypted: boolean
  file_count: number
  total_bytes: number
  categories: {
    saves?: number
    databases?: number
    plugins?: number
    media?: number
    config_and_secrets?: number
    other?: number
  }
}

export interface FullBackupInspectResponse {
  ok: boolean
  encrypted?: boolean
  needs_passphrase: boolean
  backup?: FullBackupSummary
}

export interface FullBackupRestoreResponse {
  ok: boolean
  restored_files: number
  restored_secrets: boolean
  pre_restore_backup: string
  restart_required: boolean
  backup?: FullBackupSummary
}

export type QrShareOptions =
  | { kind: 'game'; sync_id: string }
  | { kind: 'backup'; include_secrets: boolean; passphrase?: string }

export interface QrOffer {
  port?: number
  firewall_command?: string
  id: string
  code: string
  host: string
  addresses: string[]
  size: number
  ttl: number
}

export type QrState = 'waiting' | 'sending' | 'sent' | 'closed' | 'expired' | 'failed'
export type QrPreview = Pick<HandoffCatalogEntry, 'world_name' | 'round_number' | 'memory_count'>

export const handoffApi = {
  shareQr: (options: QrShareOptions, host?: string) =>
    api<QrOffer>('/sync/handoff/qr/share', {
      method: 'POST', body: JSON.stringify({ ...options, host }),
    }),

  repairQrFirewall: (id: string) =>
    api<{ repaired: boolean }>('/sync/handoff/qr/firewall', {
      method: 'POST', body: JSON.stringify({ id }), timeoutMs: 95000,
    }),

  qrStatus: (id: string, cancel = false) =>
    api<{ state: QrState }>(cancel ? '/sync/handoff/qr/cancel' : '/sync/handoff/qr/status', {
      method: 'POST', body: JSON.stringify({ id }), keepalive: cancel, timeoutMs: 6000,
    }),

  receiveQr: async (kind: QrShareOptions['kind'], code: string, signal: AbortSignal) => {
    const res = await apiBlob('/sync/handoff/qr/receive', {
      method: 'POST', body: JSON.stringify({ kind, code }), signal,
    })
    const name = kind === 'game' ? 'DiceFrame.dfhandoff.zip'
      : res.headers.get('X-Backup-Encrypted') === 'true' ? 'DiceFrame.dfbackup.enc' : 'DiceFrame.dfbackup.zip'
    const header = res.headers.get('X-Handoff-Preview')
    const preview: QrPreview | null = header ? JSON.parse(decodeURIComponent(header)) : null
    return { file: new File([await res.blob()], name), preview }
  },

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

  exportFullBackup: (payload: { include_secrets: boolean; passphrase?: string }) =>
    apiBlob('/sync/handoff/backup/export', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  inspectFullBackup: (file: File, passphrase = '') => {
    const form = new FormData()
    form.append('file', file, file.name)
    if (passphrase) form.append('passphrase', passphrase)
    return api<FullBackupInspectResponse>('/sync/handoff/backup/inspect', {
      method: 'POST',
      body: form,
    })
  },

  restoreFullBackup: (file: File, options: { passphrase?: string; restore_secrets?: boolean } = {}) => {
    const form = new FormData()
    form.append('file', file, file.name)
    if (options.passphrase) form.append('passphrase', options.passphrase)
    form.append('restore_secrets', options.restore_secrets ? 'true' : 'false')
    return api<FullBackupRestoreResponse>('/sync/handoff/backup/restore', {
      method: 'POST',
      body: form,
    })
  },
}
