import { marketPost, storeTransferKey } from '@/composables/marketTransfer'
import { api } from '@/api/client'

export interface CoverUsage { files: number; bytes: number; limit_bytes: number }
interface ClearResult extends CoverUsage { removed_files: number; removed_bytes: number; failed_files: number }
export interface Connection { interaction_connected?: boolean; interaction_sync_enabled?: boolean }
export interface Store extends Connection { id: string; name: string; url: string }
interface Preview { url: string; digest: string; name: string; count: number }
export interface Listing {
  id: string
  name: string
  cover_sha256?: string
  cover_kind?: string
  description: string
  version: string
  state: 'install' | 'update' | 'installed' | 'conflict' | 'blocked'
  artifact: { path: string; sha256: string }
  stats: { likes?: number; downloads_total?: number; rating_average?: number; rating_count?: number }
}

export type Feature = 'likes' | 'ratings' | 'favorites'
export interface Interactions { protocol: 1; features: Feature[]; privacy_url: string }
export interface Personal { liked: boolean; rating: number | null }
interface Stats { likes?: number; rating_count?: number; rating_average?: number | null }
interface Favorites { ids: string[]; revision: number }
interface Sync { favorites_enabled: boolean; favorites: Favorites | null }
export interface StoreStatus extends Sync {
  personal_unavailable?: boolean
  connected: boolean
  features: Feature[]
  stats: Record<string, Stats>
  personal: Record<string, Personal>
}
interface Vote { id: string; personal: Personal; stats: Stats }
export interface Pair { pair_code: string; expires_in: number }

function request<T>(action: string, body: object) {
  return api<T>(`/modules/stores/${action}`, { method: 'POST', body: JSON.stringify(body) })
}

export const communityStores = {
  coverUsage: () => request<CoverUsage>('cover-cache-info', {}),
  clearCovers: () => request<ClearResult>('cover-cache-clear', { confirmed: true }),
  officialCover: (id: string, cover_sha256: string | undefined, signal: AbortSignal) =>
    api<{ cover_data_url: string }>('/modules/stores/official-cover', {
      method: 'POST', body: JSON.stringify({ id, cover_sha256 }), signal,
    }),
  list: () => request<{ stores: Store[] }>('list', {}),
  preview: (url: string) => request<Preview>('preview', { url }),
  add: ({ url, digest }: Preview) => request<Store>('add', { url, digest }),
  remove: (store_id: string) => request('remove', { store_id, forget: true }),
  browse: (store_id: string) => request<Connection & { entries: Listing[]; interactions?: Interactions }>('browse', { store_id }),
  cover: (store_id: string, id: string, cover_sha256: string, signal: AbortSignal) =>
    api<{ cover_data_url: string }>('/modules/stores/cover', {
      method: 'POST', body: JSON.stringify({ store_id, id, cover_sha256 }), signal,
    }),
  status: (store_id: string) => request<StoreStatus>('interaction-status', { store_id }),
  connect: (store_id: string, pair_code?: string) =>
    request<StoreStatus>('interaction-connect', { store_id, accepted: true, pair_code }),
  pair: (store_id: string) => request<Pair>('interaction-pair', { store_id }),
  disconnect: (store_id: string, forget = false) => request('interaction-disconnect', { store_id, forget }),
  deleteIdentity: (store_id: string) => request('interaction-delete', { store_id, confirmed: true }),
  sync: (store_id: string, enabled: boolean) => request<Sync>('interaction-favorites', { store_id, enabled }),
  bookmark: (store_id: string, id: string, favorite: boolean, revision: number) =>
    request<{ favorites: Favorites }>('interaction-favorite', { store_id, id, favorite, revision }),
  like: (store_id: string, id: string, liked: boolean) =>
    request<Vote>('interaction-like', { store_id, id, liked }),
  rate: (store_id: string, id: string, stars: number | null) =>
    request<Vote>('interaction-rating', { store_id, id, stars }),
  install: (store_id: string, { id, version, artifact }: Listing) =>
    marketPost(storeTransferKey(store_id, id), '/modules/stores/install', JSON.stringify({ store_id, id, version, artifact })),
}
