<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { Bookmark, ChevronDown, ExternalLink, Info, Plus, RefreshCw, Trash2 } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { errorMessage } from '@/api/client'
import { copyToClipboard } from '@/lib/browser'
import { communityStoreGuideUrl } from '@/lib/contentPackSubmission'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import CommunityStoreItem from './CommunityStoreItem.vue'
import { communityStores as client, type Connection, type Listing, type Store } from './communityStores'
import { clearLocalFavorites, safeHttpsUrl, useStoreInteractions } from './useStoreInteractions'

const emit = defineEmits<{ installed: [id: string]; installedView: [] }>()
const toast = useToastStore()
const { t, locale } = useAppLocale()
let mounted = true
let pendingRefresh = false
onBeforeUnmount(() => { mounted = false })
const busy = ref(false)
const adding = ref(false)
const error = ref('')
const url = ref('')
const stores = ref<Store[]>([])
const selected = ref('')
const installingId = ref('')
const active = computed(() => stores.value.find(s => s.id === selected.value))
function safeHost(raw: string): string {
  try { return new URL(raw).host } catch { return raw }
}
function syncStoreFlags(storeId: string, flags: Connection) {
  stores.value = stores.value.map(s => s.id === storeId ? { ...s, ...flags } : s)
}
const options = computed(() => [
  { label: t('storeChoose'), value: '' },
  ...stores.value.map(s => ({ label: s.id === selected.value ? s.name : s.name + ' · ' + safeHost(s.url), value: s.id })),
])
const entries = ref<Listing[]>([])
const query = ref('')
const savedOnly = ref(false)
const {
  linked, syncEnabled, restore, offer, status, expanded, code, pair, offline, statusError, synced, favorites, stats,
  reset, load, connect, leave, toggleSync, bookmark, vote, generatePair,
} = useStoreInteractions(selected, syncStoreFlags)
const privacyUrl = computed(() => safeHttpsUrl(offer.value?.privacy_url))
const filtered = computed(() => entries.value.filter(row =>
  (!savedOnly.value || favorites.value.includes(row.id))
  && [row.name, row.id, row.description].join(' ').toLowerCase().includes(query.value.trim().toLowerCase()),
))

async function run(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await task() } catch (err) {
    if ((err as { code?: string })?.code === 'store_unauthorized' && linked.value) {
      const info = offer.value
      reset()
      syncStoreFlags(selected.value, { interaction_connected: false, interaction_sync_enabled: false })
      await load(info)
    }
    error.value = errorMessage(err)
    toast.error(error.value)
  } finally {
    busy.value = false
    if (pendingRefresh && mounted) {
      pendingRefresh = false
      void refreshActive()
    }
  }
}

onMounted(() => run(async () => { stores.value = (await client.list()).stores }))

async function browse(id: string) {
  const switching = id !== selected.value
  if (!id) {
    query.value = ''
    savedOnly.value = false
    selected.value = ''
    entries.value = []
    adding.value = false
    reset()
    return
  }
  const catalog = await client.browse(id)
  if (!mounted) return
  if (switching) {
    query.value = ''
    savedOnly.value = false
    selected.value = id
    adding.value = false
    reset(active.value)
  }
  restore(catalog)
  syncStoreFlags(id, catalog)
  entries.value = catalog.entries
  await load(catalog.interactions)
}

async function copyCode() {
  if (!pair.value) return
  if (await copyToClipboard(pair.value.pair_code)) toast.success(t('copied'))
  else toast.error(t('copyFailed'))
}

async function subscribe() {
  if (busy.value) return
  const target = url.value.trim()
  if (!target) return
  let info: Awaited<ReturnType<typeof client.preview>> | undefined
  await run(async () => { info = await client.preview(target) })
  if (!info || !mounted) return
  if (!await toast.confirm({
    title: t('storeSubscribe'),
    content: t('storeConfirm', { name: info.name, url: info.url, count: info.count }),
  })) return
  const confirmed = info
  await run(async () => {
    const store = await client.add(confirmed)
    stores.value.push(store)
    url.value = ''
    if (mounted) await browse(store.id)
  })
}

async function remove() {
  const store = active.value
  if (!store || busy.value) return
  if (!await toast.confirm({
    title: t('remove'), content: t('storeRemove', { url: store.url }), danger: true,
  })) return
  await run(async () => {
    await client.remove(store.id)
    clearLocalFavorites(store.id)
    stores.value = stores.value.filter(s => s.id !== store.id)
    await browse('')
  })
}

async function install(row: Listing) {
  const store = active.value
  if (!store || busy.value) return
  if (!await toast.confirm({
    title: row.state === 'update' ? t('update') : t('install'),
    content: t('storeInstall', { id: row.id, version: row.version, url: store.url }),
  })) return
  await run(async () => {
    installingId.value = row.id
    try {
      await client.install(store.id, row)
      emit('installed', row.id)
      toast.success(t('installed'))
      if (mounted) await browse(store.id)
    } finally {
      installingId.value = ''
    }
  })
}

async function onConnect() {
  if (!offer.value || busy.value) return
  const host = safeHost(privacyUrl.value || offer.value.privacy_url)
  if (!await toast.confirm({ title: t('storeConnect'), content: t('storeConsent', { host }) })) return
  await run(connect)
}

async function onLeave(erase: boolean, forget = false) {
  if (busy.value) return
  if (!await toast.confirm({
    title: erase ? t('storeErase') : forget ? t('storeForget') : t('storeDisconnect'),
    content: erase ? t('storeEraseNotice') : forget ? t('storeForgetNotice') : t('storeDisconnectNotice'),
    danger: true,
  })) return
  await run(() => leave(erase, forget))
}

async function onToggleSync() {
  if (busy.value || (!status.value && !syncEnabled.value)) return
  if (!syncEnabled.value && !await toast.confirm({
    title: t('storeSync'), content: t('storeSyncNotice', { count: favorites.value.length }),
  })) return
  await run(toggleSync)
}

async function refreshActive() {
  if (busy.value) {
    pendingRefresh = true
    return
  }
  await run(async () => {
    stores.value = (await client.list()).stores
    if (selected.value && stores.value.some(s => s.id === selected.value)) await browse(selected.value)
  })
}

defineExpose({ refreshActive })
</script>

<template>
  <div data-testid="community-market" class="min-w-0 space-y-4">
    <div class="df-glass-panel rounded-2xl space-y-4 p-4">
      <div class="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div class="min-w-0 flex-1 basis-80 space-y-1">
          <h2 class="df-display text-lg font-bold">{{ t('storeCommunity') }}</h2>
          <p class="text-xs leading-relaxed text-[var(--text-muted)]">
            <Info class="mr-1 inline h-3.5 w-3.5 align-[-2px]" aria-hidden="true" />{{ t('storeNotice') }}
            <a :href="communityStoreGuideUrl(locale)" target="_blank" rel="noopener noreferrer" class="ml-1 inline-flex items-center gap-1 font-medium text-[var(--accent-strong)] hover:underline">
              {{ t('storeGuide') }}<ExternalLink class="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          </p>
        </div>
        <div class="flex shrink-0 flex-wrap gap-2">
          <DfButton v-if="active" size="sm" variant="outline" :aria-expanded="adding" :disabled="busy" @click="adding = !adding">
            <Plus class="h-4 w-4" />{{ t('storeSubscribe') }}
          </DfButton>
          <DfButton size="sm" variant="outline" :disabled="busy" @click="emit('installedView')">{{ t('modInstalledTab') }}</DfButton>
        </div>
      </div>
      <form v-if="!active || adding" class="flex flex-wrap gap-2" @submit.prevent="subscribe">
        <DfInput v-model="url" type="url" class="min-w-0 flex-1 basis-48" :placeholder="t('storeAddress')" :aria-label="t('storeAddress')" :disabled="busy" />
        <DfButton type="submit" variant="accent-soft" :disabled="busy || !url.trim()">{{ t('storePreview') }}</DfButton>
      </form>
      <div v-if="stores.length" class="flex flex-wrap items-center gap-2 border-t border-[var(--border-subtle)] pt-4">
        <div class="flex min-w-0 flex-1 basis-64 items-center gap-2" :class="{ 'lg:max-w-md': active }">
          <DfSelect
            size="md" class="min-w-0 flex-1" :aria-label="t('storeChoose')" :options="options" :disabled="busy"
            :model-value="selected" @update:model-value="value => run(() => browse(String(value)))"
          />
          <DfButton size="icon" :title="t('refresh')" :aria-label="t('refresh')" :disabled="busy || !active" @click="run(() => browse(selected))">
            <RefreshCw class="h-4 w-4" :class="{ 'animate-spin': busy }" />
          </DfButton>
          <DfButton size="icon" variant="ghost" :title="t('remove')" :aria-label="t('remove')" :disabled="busy || !active" @click="remove">
            <Trash2 class="h-4 w-4" />
          </DfButton>
        </div>
        <div v-if="active" class="flex min-w-0 flex-1 basis-64 items-center gap-2">
          <DfInput v-model="query" :placeholder="t('search')" :aria-label="t('search')" class="min-w-0 flex-1" />
          <DfButton :aria-pressed="savedOnly" :variant="savedOnly ? 'accent-soft' : 'outline'" @click="savedOnly = !savedOnly">
            <Bookmark class="h-4 w-4" />{{ t('storeSaved') }}
          </DfButton>
        </div>
      </div>
      <DfAlert v-if="error" variant="danger">{{ error }}</DfAlert>
      <p v-if="busy" role="status" :class="{ 'sr-only': active }">{{ t('loading') }}</p>
      <template v-if="active">
        <div class="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl bg-[var(--bg-surface-2)] px-3 py-2">
          <p class="min-w-0 flex-1 basis-44 truncate text-xs text-[var(--text-muted)]" :title="active.url">{{ active.url }}</p>
          <DfBadge :variant="synced ? 'success' : 'neutral'" dot>{{ synced ? t('storeSynced') : t('storeLocal') }}</DfBadge>
          <DfButton v-if="linked || status?.features.length || statusError" size="xs" variant="accent-soft" data-testid="online-settings" :aria-expanded="expanded" :disabled="busy" @click="expanded = !expanded">
            {{ linked ? t('storeSettings') : t('storeOnline') }}<ChevronDown class="h-4 w-4" :class="{ 'rotate-180': expanded }" />
          </DfButton>
        </div>
        <DfAlert v-if="status?.personal_unavailable" variant="warning">
          {{ t('storePersonalUnavailable') }}
          <template #action>
            <DfButton size="xs" :disabled="busy" data-testid="retry-status" @click="run(() => load(offer))">{{ t('refresh') }}</DfButton>
          </template>
        </DfAlert>
        <DfAlert v-if="statusError" variant="warning" data-testid="status-error">
          {{ statusError }}
          <template #action>
            <DfButton size="xs" :disabled="busy" @click="run(() => load(offer))">{{ t('refresh') }}</DfButton>
          </template>
        </DfAlert>
        <DfAlert v-if="offline" variant="warning">{{ t('storeOffline') }}</DfAlert>
        <section v-if="expanded && (linked || offer)" class="space-y-3 rounded-xl bg-[var(--bg-surface-2)] p-3 text-sm">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <strong>{{ linked ? t('storeConnected') : t('storeOnline') }}</strong>
            <a v-if="privacyUrl" :href="privacyUrl" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-1 text-[var(--accent-strong)] hover:underline">
              {{ t('storePrivacy') }}<ExternalLink class="h-3.5 w-3.5" />
            </a>
          </div>
          <template v-if="!linked">
            <p class="text-[var(--text-secondary)]">{{ t('storeOnlineHint') }}</p>
            <form class="flex flex-wrap gap-2" @submit.prevent="onConnect">
              <DfInput v-model="code" class="min-w-0 flex-1 basis-48" :placeholder="t('storePairHint')" :aria-label="t('storePairHint')" :disabled="busy" autocomplete="off" />
              <DfButton data-testid="connect" type="submit" variant="primary" :disabled="busy">{{ code.trim() ? t('storeJoin') : t('storeConnect') }}</DfButton>
            </form>
          </template>
          <template v-else>
            <label v-if="syncEnabled || status?.features.includes('favorites')" class="flex cursor-pointer items-center gap-2">
              <DfSwitch data-testid="sync" :model-value="syncEnabled" :label="t('storeSync')" :disabled="busy" @update:model-value="onToggleSync" />
              <span>{{ t('storeSync') }}</span>
            </label>
            <div class="flex flex-wrap gap-2">
              <DfButton v-if="status?.connected" data-testid="pair" size="xs" :disabled="busy" @click="run(generatePair)">{{ t('storePair') }}</DfButton>
              <DfButton size="xs" variant="outline" :disabled="busy" @click="onLeave(false)">{{ t('storeDisconnect') }}</DfButton>
              <DfButton v-if="offline || statusError || error" data-testid="forget-device" size="xs" variant="outline" :disabled="busy" @click="onLeave(false, true)">{{ t('storeForget') }}</DfButton>
              <DfButton size="xs" variant="danger" :disabled="busy" @click="onLeave(true)">{{ t('storeErase') }}</DfButton>
            </div>
            <div v-if="pair" class="flex flex-wrap items-center gap-2" role="status">
              <p class="min-w-0 flex-1 basis-56 break-all select-text">{{ t('storePairNotice', { code: pair.pair_code, seconds: pair.expires_in }) }}</p>
              <DfButton data-testid="copy-code" size="xs" variant="outline" @click="copyCode">{{ t('copy') }}</DfButton>
            </div>
          </template>
        </section>
      </template>
    </div>
    <template v-if="active">
      <DfEmptyState v-if="!filtered.length && !busy && !error" :title="t('noResults')" />
      <div v-else class="grid grid-cols-[repeat(auto-fill,minmax(min(100%,18rem),1fr))] gap-4">
        <CommunityStoreItem
          v-for="row in filtered" :key="row.id" :store-id="selected" :row="row" :stats="stats(row)" :status="status" :busy="busy" :synced="synced" :installing="installingId === row.id"
          :saved="favorites.includes(row.id)" @bookmark="run(() => bookmark(row.id))"
          @vote="stars => run(() => vote(row.id, stars))" @install="install(row)"
        />
      </div>
    </template>
  </div>
</template>
