import { computed, ref, type Ref } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { communityStores as client, type Connection, type Interactions, type Listing, type Pair, type StoreStatus } from './communityStores'

export function useStoreInteractions(selected: Ref<string>) {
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
    code.value = ''
    pair.value = undefined
    try {
      const parsed = JSON.parse(localStorage.getItem(key.value) ?? '[]')
      local.value = Array.isArray(parsed) ? parsed : []
    } catch { local.value = [] }
  }
  async function load(info?: Interactions) {
    offer.value = info
    if (!info) {
      offline.value = linked.value
      return
    }
    try {
      status.value = await client.status(selected.value)
      linked.value = status.value.connected
      syncEnabled.value = status.value.favorites_enabled || Boolean(linked.value && syncEnabled.value && !status.value.features.includes('favorites'))
      offline.value = false
    } catch {
      status.value = undefined
      offline.value = true
    }
  }
  async function connect() {
    if (!offer.value || !await toast.confirm({
      title: t('storeConnect'), content: t('storeConsent', { host: new URL(offer.value.privacy_url).host }),
    })) return
    status.value = await client.connect(selected.value, code.value.trim() || undefined)
    linked.value = status.value.connected
    syncEnabled.value = status.value.favorites_enabled
    code.value = ''
    expanded.value = false
  }
  async function leave(erase: boolean, forget = false) {
    if (!await toast.confirm({
      title: erase ? t('storeErase') : forget ? t('storeForget') : t('storeDisconnect'),
      content: erase ? t('storeEraseNotice') : forget ? t('storeForgetNotice') : t('storeDisconnectNotice'),
      danger: true,
    })) return
    if (erase) await client.deleteIdentity(selected.value)
    else await client.disconnect(selected.value, forget)
    const info = offer.value
    reset()
    await load(info)
  }
  async function toggleSync() {
    const state = status.value
    if (!state && !syncEnabled.value) return
    if (!syncEnabled.value && !await toast.confirm({
      title: t('storeSync'), content: t('storeSyncNotice', { count: local.value.length }),
    })) return
    const result = await client.sync(selected.value, !syncEnabled.value)
    syncEnabled.value = result.favorites_enabled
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
        if (offline.value) throw err
        toast.warning(t('storeSyncConflict'))
      }
      return
    }
    const next = favorite ? [...local.value, id] : local.value.filter(key => key !== id)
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
    const stats = { ...row.stats }
    if (live && state?.features.includes('likes')) stats.likes = live.likes
    if (live && state?.features.includes('ratings')) {
      stats.rating_average = live.rating_average ?? undefined
      stats.rating_count = live.rating_count
    }
    return stats
  }
  async function generatePair() {
    pair.value = await client.pair(selected.value)
  }
  return {
    linked, syncEnabled, restore, offer, status, expanded, code, pair, offline, synced, favorites, stats,
    reset, load, connect, leave, toggleSync, bookmark, vote, generatePair,
  }
}
