import { api, apiBlob } from '../client'

export const systemApi = {
  updateCheck: (force = false) => api<Record<string, unknown>>(`/system/update-check${force ? '?force=1' : ''}`),
  updateStatus: () => api<Record<string, unknown>>('/system/update/status'),
  updateDownload: (kind = 'source') => api<Record<string, unknown>>(`/system/update/download?kind=${encodeURIComponent(kind)}`, { method: 'POST', body: '{}' }),
  updateApply: () => api<Record<string, unknown>>('/system/update/apply', { method: 'POST', body: '{}' }),
  updateRollback: () => api<Record<string, unknown>>('/system/update/rollback', { method: 'POST', body: '{}' }),
  updateHealth: () => api<Record<string, unknown>>('/system/update/health'),
  uiBundleStatus: () => api<Record<string, unknown>>('/system/ui-bundle/status'),
  uiBundleCheck: () => api<Record<string, unknown>>('/system/ui-bundle/check'),
  uiBundleDownload: (onConflict: 'prompt' | 'backup_and_replace' = 'prompt') => api<Record<string, unknown>>('/system/ui-bundle/download', { method: 'POST', body: JSON.stringify({ on_conflict: onConflict }) }),
  uiBundleApplyStaged: (onConflict: 'backup_and_replace' | 'force' = 'backup_and_replace') => api<Record<string, unknown>>('/system/ui-bundle/apply-staged', { method: 'POST', body: JSON.stringify({ on_conflict: onConflict }) }),
  uiBundleInstall: (form: FormData) => api<Record<string, unknown>>('/system/ui-bundle/install', { method: 'POST', body: form }),
  uiBundleActivate: (bundleId: string, onConflict: 'prompt' | 'backup_and_replace' | 'force' = 'prompt') => api<Record<string, unknown>>('/system/ui-bundle/activate', { method: 'POST', body: JSON.stringify({ bundle_id: bundleId, on_conflict: onConflict }) }),
  uiBundleRollback: () => api<Record<string, unknown>>('/system/ui-bundle/rollback', { method: 'POST', body: '{}' }),
  runtimeLogs: () => api<{ ok: boolean; retention_days: number; file_count: number; total_bytes: number }>('/system/runtime-logs'),
  clearRuntimeLogs: () => api<{ ok: boolean; cleared_bytes?: number }>('/system/runtime-logs/clear', { method: 'POST', body: '{}' }),
  exportRuntimeLogs: () => apiBlob('/system/runtime-logs/export'),
  restart: () => api<{ ok?: boolean; boot_id?: string }>('/system/restart', { method: 'POST', body: '{}' }),
  securityStatus: () => api<Record<string, unknown>>('/system/security/transport'),
  securityAction: (action: 'prepare' | 'activate' | 'disable', payload: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/system/security/transport/${action}`, {
      method: 'POST',
      body: JSON.stringify(action === 'prepare' && !payload.mode ? { mode: 'self_signed', ...payload } : payload),
    }),
  regenerateSelfSigned: () =>
    api<Record<string, unknown>>('/system/security/certificates/self-signed/regenerate', { method: 'POST', body: '{}' }),
  networkAddresses: () =>
    api<{ ok?: boolean; scheme?: string; port?: number; addresses?: Array<{ host?: string; url: string; label?: string; kind?: string }> }>('/system/network'),
  createPairing: () => api<{ code?: string; url?: string; expires_at?: string; expires_in?: number }>('/pairing', { method: 'POST', body: '{}' }),
  devices: () => api<{ devices?: Array<Record<string, unknown>> }>('/devices'),
  revokeDevice: (deviceId: string) => api<{ ok?: boolean }>(`/devices/${encodeURIComponent(deviceId)}`, { method: 'DELETE' }),
  revokeAllDevices: () => api<{ ok?: boolean }>('/devices/revoke-all', { method: 'POST', body: '{}' }),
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
  legal: (doc: 'terms' | 'privacy') => api<{ title?: string; content?: string; markdown?: string }>(`/legal/${doc}`),
}
