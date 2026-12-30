import { computed, ref, type Ref } from 'vue'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { communityStores as client, type Connection, type Interactions, type Listing, type Pair, type StoreStatus } from './communityStores'

export function safeHttpsUrl(raw: string | undefined): string {
  if (!raw) return ''
  try {
    const parsed = new URL(raw)
    return parsed.protocol === 'https:' ? parsed.href : ''
  } catch {
    return ''
  }
}

export function clearLocalFavorites(storeId: string) {
  if (!storeId) return
  try { localStorage.removeItem('df.store.favorites.' + storeId) } catch { /* ignore storage errors */ }
}

export function useStoreInteractions(
  selected: Ref<string>,
  onFlags?: (storeId: string, flags: Connection) => void,
) {
  const { t } = useAppLocale()
  const toast = useToastStore()
  const offer = ref<Interactions>()
  const status = ref<StoreStatus>()
  const linked = ref(false)
  const syncEnabled = ref(false)
  function restore(connection?: Connection) {
    linked.value = !!connection?.interaction_connected
    syncEnabled.value = !!connection?.interaction_sync_enabled
  }
  const expanded = ref(false)
  const code = ref('')
  const pair = ref<Pair>()
  const offline = ref(false)
  const statusError = ref('')
  const local = ref<string[]>([])
  const key = computed(() => 'df.store.favorites.' + selected.value)
  const synced = computed(() => Boolean(status.value?.favorites_enabled && status.value.favorites))
  const favorites = computed(() => synced.value ? status.value!.favorites!.ids : local.value)
  function reset(connection?: Connection) {
    restore(connection)
    status.value = undefined
    offer.value = undefined
    expanded.value = false
    offline.value = false
    statusError.value = ''
    code.value = ''
    pair.value = undefined
    if (!selected.value) {
      local.value = []
      return
    }
    try {
      const parsed = JSON.parse(localStorage.getItem(key.value) ?? '[]')
      local.value = Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string') : []
    } catch { local.value = [] }
  }
  async function load(info?: Interactions) {
    offer.value = info
    if (!info) {
      offline.value = linked.value
      statusError.value = ''
      return
    }
    try {
      status.value = await client.status(selected.value)
      linked.value = status.value.connected
      syncEnabled.value = status.value.favorites_enabled || Boolean(linked.value && syncEnabled.value && !status.value.features.includes('favorites'))
      offline.value = false
      statusError.value = ''
      onFlags?.(selected.value, { interaction_connected: linked.value, interaction_sync_enabled: syncEnabled.value })
    } catch (err) {
      status.value = undefined
      const errCode = (err as { code?: string })?.code
      const isOffline = !errCode || errCode === 'store_fetch'
      offline.value = isOffline
      statusError.value = isOffline ? '' : errorMessage(err)
    }
  }
  async function connect() {
    if (!offer.value) return
    status.value = await client.connect(selected.value, code.value.trim() || undefined)
    linked.value = status.value.connected
    syncEnabled.value = status.value.favorites_enabled
    code.value = ''
    expanded.value = false
    onFlags?.(selected.value, { interaction_connected: linked.value, interaction_sync_enabled: syncEnabled.value })
  }
  async function leave(erase: boolean, forget = false) {
    if (erase) await client.deleteIdentity(selected.value)
    else await client.disconnect(selected.value, forget)
    const info = offer.value
    reset()
    onFlags?.(selected.value, { interaction_connected: false, interaction_sync_enabled: false })
    await load(info)
  }
  async function toggleSync() {
    const state = status.value
    if (!state && !syncEnabled.value) return
    const result = await client.sync(selected.value, !syncEnabled.value)
    syncEnabled.value = result.favorites_enabled
    onFlags?.(selected.value, { interaction_connected: linked.value, interaction_sync_enabled: syncEnabled.value })
    if (!state) return
    state.favorites_enabled = result.favorites_enabled
    state.favorites = result.favorites
  }
  async function bookmark(id: string) {
    const favorite = !favorites.value.includes(id)
    const state = status.value
    if (state?.favorites_enabled && state.favorites) {
      try {
        state.favorites = (await client.bookmark(selected.value, id, favorite, state.favorites.revision)).favorites
      } catch (err) {
        if ((err as { code?: string })?.code !== 'store_sync_conflict') throw err
        await load(offer.value)
        if (offline.value || statusError.value) throw new Error(statusError.value || t('storeOffline'), { cause: err })
        toast.warning(t('storeSyncConflict'))
      }
      return
    }
    if (!selected.value) return
    const next = favorite ? [...local.value, id] : local.value.filter(item => item !== id)
    try {
      localStorage.setItem(key.value, JSON.stringify(next))
      local.value = next
    } catch { toast.error(t('storeStorageError')) }
  }
  async function vote(id: string, stars?: number) {
    const state = status.value
    if (!state?.connected) return
    const current = state.personal[id]
    const result = stars === undefined
      ? await client.like(selected.value, id, !current?.liked)
      : await client.rate(selected.value, id, stars === current?.rating ? null : stars)
    state.personal[id] = result.personal
    state.stats[id] = result.stats
  }
  function stats(row: Listing) {
    const state = status.value
    const live = state?.stats[row.id]
    const result = { ...row.stats }
    if (live && state?.features.includes('likes')) result.likes = live.likes
    if (live && state?.features.includes('ratings')) {
      result.rating_average = live.rating_average ?? undefined
      result.rating_count = live.rating_count
    }
    return result
  }
  async function generatePair() {
    pair.value = await client.pair(selected.value)
  }
  return {
    linked, syncEnabled, restore, offer, status, expanded, code, pair, offline, statusError, synced, favorites, stats,
    reset, load, connect, leave, toggleSync, bookmark, vote, generatePair,
  }
}
