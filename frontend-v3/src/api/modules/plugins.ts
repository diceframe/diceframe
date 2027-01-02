import { marketPost } from '@/composables/marketTransfer'
import { api } from '../client'
import type { MarketplaceItem, MirrorSource, PluginInfo } from '../types'

export const pluginsApi = {
  list: () => api<{ plugins: PluginInfo[] }>('/plugins'),
  detail: (id: string) => api<Record<string, unknown>>(`/plugins/${encodeURIComponent(id)}`),
  docs: (id: string, locale = '') => {
    const q = locale ? `?locale=${encodeURIComponent(locale)}` : ''
    return api<{ docs?: string; markdown?: string; content?: string; name?: string }>(`/plugins/${encodeURIComponent(id)}/docs${q}`)
  },
  updateConfig: (id: string, config: Record<string, unknown>) =>
    api<{ ok?: boolean; error?: string; error_code?: string }>(`/plugins/${encodeURIComponent(id)}/config`, { method: 'PUT', body: JSON.stringify(config) }),
  updatePlugin: (id: string) => marketPost<{ ok?: boolean; up_to_date?: boolean }>(id, `/plugins/${encodeURIComponent(id)}/update`, '{}'),
  tools: () => api<{ tools?: Array<Record<string, unknown>> }>('/plugins/tools'),
  uiExtensions: () => api<{ extensions?: Array<Record<string, unknown>>; views?: Array<Record<string, unknown>>; diagnostics?: Array<Record<string, unknown>> }>('/plugins/ui'),
  restartPlugin: (id: string) => api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(id)}/restart`, { method: 'POST', body: '{}' }),
  clearCardCache: (id: string) => api<{ ok?: boolean; cleared?: number }>(`/plugins/${encodeURIComponent(id)}/card-cache/clear`, { method: 'POST', body: '{}' }),
  importAllContent: (payload: Record<string, unknown>) =>
    api<Record<string, unknown>>('/plugins/content/import-all', { method: 'POST', body: JSON.stringify(payload) }),
  runTool: (pluginId: string, toolName: string, args: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/plugins/tools/${encodeURIComponent(pluginId)}/${encodeURIComponent(toolName)}`, {
      method: 'POST',
      body: JSON.stringify({ arguments: args, context: {} }),
    }),
  content: () => api<{ items?: Array<Record<string, unknown>>; resources?: Record<string, Array<Record<string, unknown>>> }>('/plugins/content'),
  importContent: (payload: Record<string, unknown>) =>
    api<Record<string, unknown>>('/plugins/content/import', { method: 'POST', body: JSON.stringify(payload) }),
  marketplace: () =>
    api<{ items?: MarketplaceItem[]; plugins?: MarketplaceItem[]; source?: { mirror_name?: string; elapsed_ms?: number } }>('/plugins/marketplace'),
  toggleRunning: (id: string, running: boolean) =>
    api<{ ok?: boolean; running?: boolean; status?: string; error?: string }>(`/plugins/${encodeURIComponent(id)}/${running ? 'start' : 'stop'}`, { method: 'POST', body: '{}' }),
  installMarket: (id: string, overwrite = false) =>
    marketPost<{ ok?: boolean; id?: string; up_to_date?: boolean; error?: string }>(id, '/plugins/marketplace/install', JSON.stringify({ plugin_id: id, overwrite })),
  installLocal: (form: FormData) =>
    api<{ ok?: boolean; id?: string; error?: string }>('/plugins/install', { method: 'POST', body: form }),
  hubDetail: (id: string) => api<Record<string, unknown>>(`/hub/plugins/${encodeURIComponent(id)}`),
  hubReadme: (id: string) =>
    api<{ ok?: boolean; markdown?: string; html?: string; readme?: string; content?: string }>(`/hub/plugins/${encodeURIComponent(id)}/readme`),
  hubRatings: (id: string) => api<Record<string, unknown>>(`/hub/plugins/${encodeURIComponent(id)}/ratings`),
  ratePlugin: (id: string, stars: number, tags: string[] = []) =>
    api<{ ok?: boolean; rating?: Record<string, unknown>; summary?: Record<string, unknown> }>(`/hub/plugins/${encodeURIComponent(id)}/rating`, { method: 'PUT', body: JSON.stringify({ stars, tags }) }),
  deletePluginRating: (id: string) =>
    api<{ ok?: boolean }>(`/hub/plugins/${encodeURIComponent(id)}/rating`, { method: 'DELETE' }),
  likePlugin: (id: string, liked = true) =>
    api<{ ok?: boolean; liked?: boolean; likes_count?: number }>(`/hub/plugins/${encodeURIComponent(id)}/like`, { method: liked ? 'PUT' : 'DELETE', body: liked ? '{}' : undefined }),
  themes: () => api<{ themes?: Array<Record<string, unknown>> }>('/plugins/themes'),
  uninstall: (id: string, deleteData = false) =>
    api<{ ok?: boolean; error?: string }>(`/plugins/${encodeURIComponent(id)}`, {
      method: 'DELETE',
      body: JSON.stringify({ delete_data: deleteData }),
    }),
  rescan: () => api<{ ok?: boolean }>('/plugins/rescan', { method: 'POST', body: '{}' }),
  mirrors: () => api<{ mirrors: MirrorSource[] }>('/plugins/mirrors'),
  addMirror: (payload: { id?: string; name: string; raw_prefix?: string; clone_prefix?: string; url?: string; priority?: number; enabled?: boolean }) =>
    api<{ ok?: boolean; mirrors?: MirrorSource[] }>('/plugins/mirrors', { method: 'POST', body: JSON.stringify(payload) }),
  updateMirror: (id: string, payload: Partial<MirrorSource>) =>
    api<{ ok?: boolean; mirrors?: MirrorSource[] }>(`/plugins/mirrors/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  removeMirror: (id: string) =>
    api<{ ok?: boolean }>(`/plugins/mirrors/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  testMirrors: (mirrorId = '') =>
    api<{
      ok?: boolean
      error?: string
      results?: Array<{ mirror_id: string; ok: boolean; elapsed_ms?: number; status?: number; error?: string }>
    }>('/plugins/mirrors/test', {
      method: 'POST',
      body: JSON.stringify(mirrorId ? { mirror_id: mirrorId } : {}),
    }),
}
