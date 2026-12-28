import { api, apiBlob } from '../client'

export interface SystemPromptTemplateItem {
  filename: string
  family: 'gm_system' | 'assistant_system' | 'check_planner' | string
  lang: string
  builtin_text: string
  override_text: string
  is_overridden: boolean
  effective_text: string
}

export interface UiPreferencesPayload {
  dock_side?: 'left' | 'right'
  dock_width?: number
  ornaments_enabled?: boolean
  motion_level?: 'full' | 'low'
  completed_tours?: string[]
  setup_wizard_done_at?: string
}

export interface PairedDeviceEntry {
  id: string
  label: string
  created_at?: string
  last_seen_at?: string
  install_id?: string
  [key: string]: unknown
}

export interface CertificateInfo {
  type?: string
  subject?: string
  issuer?: string
  not_before?: string
  not_after?: string
  fingerprint_sha256?: string
  san?: string[]
  provider?: 'self_signed' | 'lets_encrypt' | string
  identifier_type?: 'dns' | 'ip' | string
  identifier?: string
  renewal_status?: string
}

export interface SecurityAcmeConfig {
  identifier_type: 'dns' | 'ip'
  identifier: string
  contact_email?: string
  challenge_type?: 'http-01'
  directory?: 'production' | 'staging'
  certificate_profile?: string
  http_challenge_port?: number
}

export interface SecurityTransportStatus {
  ok?: boolean
  tls_mode: 'off' | 'self_signed' | 'lets_encrypt'
  scheme: 'http' | 'https'
  tls_mode_source?: string
  degraded_error?: string
  certificate?: CertificateInfo
  acme?: SecurityAcmeConfig
}

export interface SecurityPrepareResponse {
  ok: boolean
  error?: string
  mode?: string
  token?: string
  certificate?: CertificateInfo
  warnings?: string[]
}

export interface SecurityActivateResponse {
  ok: boolean
  error?: string
  tls_mode?: string
  target_scheme?: string
  target_origin?: string
  restart_required?: boolean
}

export interface SecurityRegenerateResponse {
  ok: boolean
  error?: string
  restart_required?: boolean
  previous_fingerprint?: string
  certificate?: CertificateInfo
}

export const systemApi = {
  updateCheck: (force = false) => api<Record<string, unknown>>(`/system/update-check${force ? '?force=1' : ''}`),
  updateStatus: () => api<Record<string, unknown>>('/system/update/status'),
  updateDownload: (kind = 'source') => api<Record<string, unknown>>(`/system/update/download?kind=${encodeURIComponent(kind)}`, { method: 'POST', body: '{}' }),
  updateApply: () => api<Record<string, unknown>>('/system/update/apply', { method: 'POST', body: '{}' }),
  updateRollback: () => api<Record<string, unknown>>('/system/update/rollback', { method: 'POST', body: '{}' }),
  updateHealth: () => api<{ ok?: boolean; version?: string; pid?: number; boot_id?: string; update_pending?: boolean }>('/system/update/health'),
  uiPreferences: () => api<{ ok?: boolean; preferences?: UiPreferencesPayload }>('/system/ui-preferences'),
  updateUiPreferences: (patch: UiPreferencesPayload) =>
    api<{ ok?: boolean; preferences?: UiPreferencesPayload }>('/system/ui-preferences', {
      method: 'POST',
      body: JSON.stringify({ preferences: patch }),
    }),
  uiBundleStatus: () => api<Record<string, unknown>>('/system/ui-bundle/status'),
  uiBundleCheck: () => api<Record<string, unknown>>('/system/ui-bundle/check'),
  uiBundleDownload: (onConflict: 'prompt' | 'backup_and_replace' = 'prompt', silent = false) =>
    api<Record<string, unknown>>('/system/ui-bundle/download', {
      method: 'POST',
      body: JSON.stringify({ on_conflict: onConflict, silent }),
    }),
  uiBundleApplyStaged: (onConflict: 'backup_and_replace' | 'force' = 'backup_and_replace') => api<Record<string, unknown>>('/system/ui-bundle/apply-staged', { method: 'POST', body: JSON.stringify({ on_conflict: onConflict }) }),
  uiBundleInstall: (form: FormData) => api<Record<string, unknown>>('/system/ui-bundle/install', { method: 'POST', body: form }),
  uiBundleActivate: (bundleId: string, onConflict: 'prompt' | 'backup_and_replace' | 'force' = 'prompt') => api<Record<string, unknown>>('/system/ui-bundle/activate', { method: 'POST', body: JSON.stringify({ bundle_id: bundleId, on_conflict: onConflict }) }),
  uiBundleRollback: () => api<Record<string, unknown>>('/system/ui-bundle/rollback', { method: 'POST', body: '{}' }),
  runtimeLogs: () => api<{ ok: boolean; retention_days: number; file_count: number; total_bytes: number }>('/system/runtime-logs'),
  listSystemPrompts: () => api<{ ok?: boolean; templates?: SystemPromptTemplateItem[] }>('/system/prompts'),
  saveSystemPromptOverride: (filename: string, content: string) =>
    api<{ ok?: boolean; filename?: string; is_overridden?: boolean }>(`/system/prompts/${encodeURIComponent(filename)}`, {
      method: 'PUT',
      body: JSON.stringify({ content }),
    }),
  resetSystemPromptOverride: (filename: string) =>
    api<{ ok?: boolean; filename?: string; is_overridden?: boolean }>(`/system/prompts/${encodeURIComponent(filename)}`, {
      method: 'DELETE',
    }),
  clearRuntimeLogs: () => api<{ ok: boolean; cleared_bytes?: number }>('/system/runtime-logs/clear', { method: 'POST', body: '{}' }),
  exportRuntimeLogs: () => apiBlob('/system/runtime-logs/export'),
  restart: () => api<{ ok?: boolean; boot_id?: string }>('/system/restart', { method: 'POST', body: '{}' }),
  securityStatus: () => api<SecurityTransportStatus>('/system/security/transport'),
  securityPrepare: (mode: 'self_signed' | 'lets_encrypt', acme?: SecurityAcmeConfig) =>
    api<SecurityPrepareResponse>('/system/security/transport/prepare', {
      method: 'POST',
      body: JSON.stringify({ mode, ...(acme ? { acme } : {}) }),
    }),
  securityActivate: (token: string) =>
    api<SecurityActivateResponse>('/system/security/transport/activate', {
      method: 'POST',
      body: JSON.stringify({ token }),
    }),
  securityDisable: () =>
    api<SecurityActivateResponse>('/system/security/transport/disable', { method: 'POST', body: '{}' }),
  securityAction: (action: 'prepare' | 'activate' | 'disable', payload: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/system/security/transport/${action}`, {
      method: 'POST',
      body: JSON.stringify(action === 'prepare' && !payload.mode ? { mode: 'self_signed', ...payload } : payload),
    }),
  regenerateSelfSigned: () =>
    api<SecurityRegenerateResponse>('/system/security/certificates/self-signed/regenerate', { method: 'POST', body: '{}' }),
  renewAcmeCertificate: () =>
    api<{ ok?: boolean; status?: string; error?: string }>('/system/security/certificates/acme/renew', { method: 'POST', body: '{}' }),
  networkAddresses: () =>
    api<{ ok?: boolean; scheme?: string; port?: number; addresses?: Array<{ host?: string; url: string; label?: string; kind?: string }> }>('/system/network'),
  createPairing: () => api<{ ok?: boolean; code?: string; url?: string; expires_at?: number | string; expires_in?: number }>('/pairing', { method: 'POST', body: '{}' }),
  devices: () => api<{ ok?: boolean; devices?: PairedDeviceEntry[] }>('/devices'),
  revokeDevice: (deviceId: string) => api<{ ok?: boolean }>(`/devices/${encodeURIComponent(deviceId)}`, { method: 'DELETE' }),
  revokeAllDevices: () => api<{ ok?: boolean; revoked?: number }>('/devices/revoke-all', { method: 'POST', body: '{}' }),
  tunnelStatus: () => api<Record<string, unknown>>('/system/tunnel'),
  tunnelPublish: () => api<Record<string, unknown>>('/bot/tunnel/publish', { method: 'POST', body: '{}' }),
  tunnelRelease: () => api<Record<string, unknown>>('/bot/tunnel/release', { method: 'POST', body: '{}' }),
  honorsState: () => api<Record<string, unknown>>('/honors'),
  honorsActivate: (token: string) =>
    api<Record<string, unknown>>('/honors/activate', { method: 'POST', body: JSON.stringify({ token }) }),
  honorsFeatured: (badgeId: string) => api<Record<string, unknown>>('/honors/featured', { method: 'POST', body: JSON.stringify({ badge_id: badgeId }) }),
  honorsClear: () => api<Record<string, unknown>>('/honors', { method: 'DELETE' }),
  honorsWall: (params?: { page?: number; limit?: number; badge?: string; q?: string; refresh?: boolean }) => {
    const sp = new URLSearchParams()
    if (params?.page) sp.set('page', String(params.page))
    if (params?.limit) sp.set('limit', String(params.limit))
    if (params?.badge) sp.set('badge', params.badge)
    if (params?.q) sp.set('q', params.q)
    if (params?.refresh) sp.set('refresh', '1')
    const qs = sp.toString()
    return api<Record<string, unknown>>(`/honors/wall${qs ? `?${qs}` : ''}`)
  },
  announcements: (lang = '') =>
    api<{ content?: string; hash?: string; fetched?: boolean; stale?: boolean }>(
      lang ? `/announcements?lang=${encodeURIComponent(lang)}` : '/announcements',
    ),
  legal: (doc: 'terms' | 'privacy', lang = '') =>
    api<{ title?: string; content?: string; markdown?: string }>(
      lang ? `/legal/${doc}?lang=${encodeURIComponent(lang)}` : `/legal/${doc}`,
    ),
  probeOriginHealth: (targetOrigin: string) =>
    fetch(`${targetOrigin}/api/system/update/health`, { mode: 'no-cors' }),
}
