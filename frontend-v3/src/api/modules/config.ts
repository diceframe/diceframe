import { api, apiBlob, setAccessToken } from '../client'
import type { AppConfig } from '../types'

export interface HubPreferences {
  ok?: boolean
  available?: boolean
  telemetry_enabled: boolean
  choice_made: boolean
  identity_created?: boolean
  hub_url?: string
  legal_version?: string
  legal_documents?: Record<string, unknown> | null
  legal_accepted: boolean
  [key: string]: unknown
}

export const configApi = {
  get: () => api<AppConfig>('/config'),
  save: (patch: Record<string, unknown>) =>
    api<{ ok?: boolean; config?: AppConfig; error?: string }>('/config', { method: 'POST', body: JSON.stringify(patch) }),
  test: (kind: 'model' | 'embedding' | 'proxy', payload?: Record<string, unknown>) => {
    const path = kind === 'proxy' ? '/test-proxy' : kind === 'embedding' ? '/test-embedding' : '/test-connection'
    return api<{ ok: boolean; message?: string; error?: string; latency_ms?: number }>(path, {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    })
  },
  testProvider: (payload: Record<string, unknown>) =>
    api<{ ok: boolean; message?: string; error?: string; latency_ms?: number }>('/test-connection', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  fetchProviderModels: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; models?: string[]; error?: string }>('/config/providers/models', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateAccessPassword: async (password: string) => {
    const res = await api<{ ok?: boolean }>('/config', { method: 'POST', body: JSON.stringify({ access_token: password }) })
    setAccessToken(password)
    return res
  },
  firstRunStatus: () => api<{ eligible?: boolean }>('/auth/first-run-status'),
  completeFirstRunSetup: (password: string) =>
    api<{ ok?: boolean; error?: string; error_code?: string }>('/auth/first-run-setup', {
      method: 'POST',
      body: JSON.stringify({ password }),
    }),
  loginHistory: () => api<{ entries: Array<{ at: string; ip: string; success: boolean }> }>('/login-history'),
  botToken: (action: 'reveal' | 'regenerate') =>
    api<{ token: string }>('/config/bot-token', { method: 'POST', body: JSON.stringify({ action }) }),
  clearProxy: () => api<{ ok?: boolean }>('/config', { method: 'POST', body: JSON.stringify({ proxy_enabled: false, proxy_url: '' }) }),
  embeddingModels: () => api<{ models?: Array<Record<string, unknown>> }>('/embedding/models'),
  installEmbedding: (modelId: string, customSourceUrl?: string) =>
    api<Record<string, unknown>>(`/embedding/models/${encodeURIComponent(modelId)}/install`, {
      method: 'POST',
      body: JSON.stringify(customSourceUrl?.trim() ? { custom_source_url: customSourceUrl.trim() } : {}),
    }),
  activateEmbedding: (modelId: string, expectedRevision: string) =>
    api<Record<string, unknown>>(`/embedding/models/${encodeURIComponent(modelId)}/activate`, {
      method: 'POST',
      body: JSON.stringify({ expected_revision: expectedRevision }),
    }),
  uninstallEmbedding: (modelId: string, expectedRevision?: number) =>
    api<Record<string, unknown>>(`/embedding/models/${encodeURIComponent(modelId)}`, {
      method: 'DELETE',
      body: JSON.stringify(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}),
    }),
  refreshEmbeddingCatalog: (url: string) =>
    api<Record<string, unknown>>('/embedding/catalog/refresh', { method: 'POST', body: JSON.stringify({ url }) }),
  rebuildEmbedding: () => api<Record<string, unknown>>('/embedding/rebuild', { method: 'POST', body: '{}' }),
  ttsVoices: () => api<{ voices?: Array<Record<string, unknown>> }>('/tts/voices'),
  refreshTtsVoices: () => api<{ voices?: Array<Record<string, unknown>> }>('/tts/voices/refresh', { method: 'POST', body: '{}' }),
  ttsPreview: (voice: string) => apiBlob('/tts/preview', { method: 'POST', body: JSON.stringify({ voice }) }),
  ttsTest: (payload: Record<string, unknown> = {}) =>
    apiBlob('/tts/test', { method: 'POST', body: JSON.stringify(payload) }),
  ttsLocalStatus: () => api<{
    ok?: boolean
    model?: {
      id?: string
      label?: string
      installed?: boolean
      ready?: boolean
      installed_bytes?: number
      approx_bytes?: number
      speakers?: number
      license?: string
      runtime_available?: boolean
      runtime_installable?: boolean
      runtime_detail?: string
      runtime_install_hint?: string
      [key: string]: unknown
    }
    runtime?: Record<string, unknown>
  }>('/tts/local/status'),
  ttsLocalInstallRuntime: () => api<{ ok?: boolean; model?: Record<string, unknown> }>('/tts/local/runtime/install', { method: 'POST', body: '{}' }),
  ttsLocalInstallModel: (customSourceUrl?: string) =>
    api<{ ok?: boolean; model?: Record<string, unknown> }>('/tts/local/install', {
      method: 'POST',
      body: JSON.stringify(customSourceUrl?.trim() ? { custom_source_url: customSourceUrl.trim() } : {}),
    }),
  ttsLocalInstallArchive: (form: FormData) => api<{ ok?: boolean; model?: Record<string, unknown> }>('/tts/local/install-archive', { method: 'POST', body: form }),
  ttsLocalUninstallModel: () => api<{ ok?: boolean; model?: Record<string, unknown> }>('/tts/local/model', { method: 'DELETE' }),
  optimizeImagePrompt: (payload: { field: string; text: string; language?: string }) =>
    api<{ ok?: boolean; text?: string; error?: string }>('/image-prompts/optimize', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  hubPreferences: (language = 'zh-CN') =>
    api<HubPreferences>(language ? `/hub/preferences?lang=${encodeURIComponent(language)}` : '/hub/preferences'),
  updateHubPreferences: (patch: Record<string, unknown>) =>
    api<HubPreferences>('/hub/preferences', { method: 'PATCH', body: JSON.stringify(patch) }),
  resetHubIdentity: () => api<{ ok?: boolean }>('/hub/identity', { method: 'DELETE' }),
  ttsProfiles: () => api<{ profiles?: Array<Record<string, unknown>> }>('/tts/profiles'),
  createTtsProfile: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; profile?: Record<string, unknown> }>('/tts/profiles', { method: 'POST', body: JSON.stringify(payload) }),
  deleteTtsProfile: (profileId: string) =>
    api<{ ok?: boolean }>(`/tts/profiles/${encodeURIComponent(profileId)}`, { method: 'DELETE' }),
  asrTest: (audioBlob?: Blob, lang = '') => {
    const path = lang ? `/asr/test?lang=${encodeURIComponent(lang)}` : '/asr/test'
    if (audioBlob) {
      return api<{ ok?: boolean; text?: string; message?: string; error?: string }>(path, {
        method: 'POST',
        headers: { 'Content-Type': audioBlob.type || 'audio/webm' },
        body: audioBlob,
      })
    }
    return api<{ ok?: boolean; text?: string; message?: string; error?: string }>(path, { method: 'POST', body: '{}' })
  },
}
