<script setup lang="ts">
import StoreCover from './StoreCover.vue'
import { canApplyMarketVersion } from './marketActions'
import { dedupeMarketItems } from './marketCompat'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, BookOpen, CloudDownload, Hammer, Heart, Play, Search, Shuffle, SlidersHorizontal, Sparkles, Star, Store as StoreIcon, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import CompendiumImportDialog from '@/components/modules/CompendiumImportDialog.vue'
import ModuleInstalledGrid from './ModuleInstalledGrid.vue'
import ModuleMarketDetailModal from './ModuleMarketDetailModal.vue'
import ModuleMarketHotShelves from './ModuleMarketHotShelves.vue'
import CommunityStores from './CommunityStores.vue'
import ModuleSubmissionGuide from './ModuleSubmissionGuide.vue'
import ModuleStoreCardGrid from './ModuleStoreCardGrid.vue'
import { modulesFeatureApi, type ModuleMarketItem, type ModuleSummary } from './api'
import { useModuleLocalImport } from './useModuleLocalImport'
import { pickSpotlightPool, sortModuleMarketItems, type ModuleSortMode } from './moduleSort'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import { errorMessage, invalidateApiCache, peekApiCache } from '@/api/client'
import { usePageRefresh } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { useInstallTaskStore } from '@/stores/useInstallTaskStore'
import { useModuleEnable } from './useModuleEnable'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const toast = useToastStore()
const enableModule = useModuleEnable()
const installTasks = useInstallTaskStore()

const cachedInstalled = peekApiCache<{ modules?: ModuleSummary[] }>('/modules')
const cachedMarket = peekApiCache<{ modules?: ModuleMarketItem[]; items?: ModuleMarketItem[] }>('/modules/marketplace')
const communityOpened = ref(false)
const communityDirty = ref(false)
const communityRef = ref<{ refreshActive: () => Promise<void> } | null>(null)
const activeTab = ref<'store' | 'installed' | 'community'>('store')
const installed = ref<ModuleSummary[]>(cachedInstalled?.modules || [])
const market = ref<ModuleMarketItem[]>(dedupeMarketItems(cachedMarket?.modules || cachedMarket?.items || []))
const loading = ref(!(cachedInstalled || cachedMarket))
const loaded = ref(Boolean(cachedInstalled || cachedMarket))
const loadError = ref('')
const search = ref('')
const filterKind = ref<'all' | 'adventure' | 'rules' | 'pack' | 'official'>('all')
const filterRuleset = ref('all')
const filterLanguage = ref('all')
const filterTag = ref('all')
const sortMode = ref<ModuleSortMode>('recommended')
const showAdvancedFilters = ref(false)
const detailItem = ref<ModuleMarketItem | null>(null)
const spotlightIndex = ref(0)
const coverUrls = ref<Record<string, string>>({})

// Local 2-step .dfplugin import modal
const { importOpen, importFile, importPreview, importBusy, canCommitImport, onPickPackage, commitLocalPackage } = useModuleLocalImport({ onImported: () => loadAll() })
const compendiumOpen = ref(false)

const recoveryGame = computed(() => String(route.query.game || ''))
const recoveryAdventure = computed(() => String(route.query.adventure || ''))
const updatableById = computed<Record<string, ModuleMarketItem>>(() =>
  Object.fromEntries(market.value.filter(m => m.installed && m.update_available).map(m => [m.id, m])))
const updatableItems = computed(() => Object.values(updatableById.value).filter(canApplyMarketVersion))
const updatableCount = computed(() => updatableItems.value.length)
const moduleRunningIds = computed(() => installTasks.runningTasks(['module-install', 'module-update']).map(task => task.id))
const modulesBusy = computed(() => installTasks.hasRunning(['module-install', 'module-update']))

function shortRuleset(target: string): string {
  const s = String(target || '').trim()
  return s.includes(':') ? s.split(':').slice(1).join(':') : s
}

const rulesetOptions = computed(() => {
  const set = new Set<string>()
  for (const item of market.value) {
    for (const rt of item.ruleset_targets || []) set.add(shortRuleset(rt))
  }
  return Array.from(set).filter(Boolean).sort((a, b) => a.localeCompare(b))
})

const languageOptions = computed(() => {
  const set = new Set<string>()
  for (const item of market.value) {
    for (const lang of item.languages || []) set.add(lang)
  }
  return Array.from(set).filter(Boolean).sort((a, b) => a.localeCompare(b))
})

const tagOptions = computed(() => {
  const set = new Set<string>()
  for (const item of market.value) {
    for (const tag of item.tags || []) set.add(tag)
  }
  return Array.from(set).filter(Boolean).sort((a, b) => a.localeCompare(b))
})

// Randomized spotlight candidates (current language & official/verified preferred)
const spotlightPool = computed(() => pickSpotlightPool(market.value, locale.value))

const featuredPack = computed(() => {
  const pool = spotlightPool.value
  if (!pool.length) return null
  return pool[spotlightIndex.value % pool.length] || pool[0] || null
})

function shuffleSpotlight() {
  const len = spotlightPool.value.length
  if (len <= 1) return
  let next = Math.floor(Math.random() * len)
  if (next === spotlightIndex.value % len) next = (next + 1) % len
  spotlightIndex.value = next
}

const hasActiveFilter = computed(() => Boolean(
  search.value.trim()
  || filterKind.value !== 'all'
  || filterRuleset.value !== 'all'
  || filterLanguage.value !== 'all'
  || filterTag.value !== 'all',
))

function resetFilters() {
  search.value = ''
  filterKind.value = 'all'
  filterRuleset.value = 'all'
  filterLanguage.value = 'all'
  filterTag.value = 'all'
  sortMode.value = 'recommended'
}

const filteredMarket = computed(() => {
  const q = search.value.trim().toLowerCase()
  const list = market.value.filter((m) => {
    const caps = m.capabilities || []
    if (filterKind.value === 'adventure' && !caps.includes('adventure') && m.content_profile !== 'adventure-module' && !(m.adventure_count && m.adventure_count > 0)) return false
    if (filterKind.value === 'rules' && !caps.includes('rules')) return false
    if (filterKind.value === 'pack' && (m.content_profile === 'adventure-module' || caps.includes('rules'))) return false
    if (filterKind.value === 'official' && m.trust_level !== 'official' && m.trust_level !== 'verified') return false
    if (filterRuleset.value !== 'all' && !(m.ruleset_targets || []).some(rt => shortRuleset(rt) === filterRuleset.value)) return false
    if (filterLanguage.value !== 'all' && !(m.languages || []).includes(filterLanguage.value)) return false
    if (filterTag.value !== 'all' && !(m.tags || []).includes(filterTag.value)) return false
    if (!q) return true
    return `${m.name} ${m.id} ${m.description} ${m.author || ''} ${(m.tags || []).join(' ')}`.toLowerCase().includes(q)
  })
  return sortModuleMarketItems(list, sortMode.value, locale.value)
})

const showHotShelves = computed(() =>
  activeTab.value === 'store'
  && !hasActiveFilter.value
  && sortMode.value === 'recommended'
  && market.value.length >= 2,
)

const catalogSectionEl = ref<HTMLElement | null>(null)
function viewAllBySort(nextMode: ModuleSortMode) {
  sortMode.value = nextMode
  catalogSectionEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

const coverVersions = new Map<string, string>()
function loadInstalledCovers(list: ModuleSummary[]) {
  const next: Record<string, string> = {}
  const pending: Array<{ id: string; ver: string }> = []
  for (const mod of list) {
    if (!mod.cover) { coverVersions.delete(mod.id); continue }
    const ver = mod.version || '1'
    if (coverVersions.get(mod.id) === ver && coverUrls.value[mod.id]) next[mod.id] = coverUrls.value[mod.id]!
    else pending.push({ id: mod.id, ver })
  }
  coverUrls.value = next
  for (const { id, ver } of pending) {
    const path = `/modules/${encodeURIComponent(id)}/cover?v=${encodeURIComponent(ver)}`
    void resolveAuthBlobUrl(path).then((url) => {
      if (list === installed.value) { coverVersions.set(id, ver); coverUrls.value = { ...coverUrls.value, [id]: url } }
    }).catch(() => {})
  }
}

const filteredInstalled = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return installed.value
  return installed.value.filter(m => `${m.name} ${m.id} ${m.description || ''}`.toLowerCase().includes(q))
})

async function loadAll() {
  loading.value = true
  loadError.value = ''
  try {
    const [ins, mkt] = await Promise.allSettled([modulesFeatureApi.list(), modulesFeatureApi.marketplace()])
    if (ins.status === 'fulfilled') {
      installed.value = ins.value.modules || []
      loadInstalledCovers(installed.value)
    } else toast.error(errorMessage(ins.reason))
    if (mkt.status === 'fulfilled') {
      market.value = dedupeMarketItems(mkt.value.modules || mkt.value.items || [])
      if (spotlightPool.value.length > 1) spotlightIndex.value = Math.floor(Math.random() * spotlightPool.value.length)
    } else toast.error(errorMessage(mkt.reason))
    if (ins.status === 'rejected' && mkt.status === 'rejected' && !loaded.value) {
      loadError.value = errorMessage(mkt.reason)
      return
    }
    loaded.value = true
    if (activeTab.value === 'store' && !market.value.length && installed.value.length) activeTab.value = 'installed'
  } finally { loading.value = false }
}

function toggleCommunity() {
  const wasOpened = communityOpened.value
  communityOpened.value = true
  activeTab.value = activeTab.value === 'community' ? 'store' : 'community'
  if (activeTab.value === 'community' && wasOpened && communityDirty.value) {
    communityDirty.value = false
    void communityRef.value?.refreshActive?.()
  }
}
async function refreshInstalled(id: string) {
  market.value = market.value.map(item => item.id === id ? { ...item, installed: true, installable: false, source_conflict: true, update_available: false } : item)
  invalidateApiCache()
  const [ins, mkt] = await Promise.allSettled([modulesFeatureApi.list(), modulesFeatureApi.marketplace()])
  if (ins.status === 'fulfilled') { installed.value = ins.value.modules || []; loadInstalledCovers(installed.value) }
  else toast.error(errorMessage(ins.reason))
  if (mkt.status === 'fulfilled') market.value = dedupeMarketItems(mkt.value.modules || mkt.value.items || [])
}
const moduleTaskKey = (id: string, updating: boolean) => `${updating ? 'module-update' : 'module-install'}:${id}`

async function installOrUpdate(item: ModuleMarketItem) {
  if (!canApplyMarketVersion(item)) return
  const updating = Boolean(item.installed && item.update_available)
  const key = moduleTaskKey(item.id, updating)
  if (installTasks.isRunning(key)) return
  const meta = { kind: updating ? 'module-update' as const : 'module-install' as const, id: item.id, label: String(item.name || item.id) }
  try {
    if (updating) {
      await installTasks.start(key, meta, () => modulesFeatureApi.update(item.id))
      toast.success(t('saved'))
    } else {
      const res = await installTasks.start(key, meta, () => modulesFeatureApi.installMarket(item.id, false))
      if (res.enabled === false) {
        const enableNow = await toast.confirm({ title: item.name, content: t('modInstallEnablePrompt', { name: item.name }) })
        if (enableNow) {
          await enableModule(item.id)
          await loadAll()
        }
      }
      toast.success(t('installed'))
    }
    detailItem.value = null
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function updateAll() {
  const targets = updatableItems.value.filter(item => !installTasks.isRunning(moduleTaskKey(item.id, true)))
  if (!targets.length) return
  const results = await Promise.allSettled(targets.map(item => installTasks.start(
    moduleTaskKey(item.id, true),
    { kind: 'module-update', id: item.id, label: String(item.name || item.id) },
    () => modulesFeatureApi.update(item.id),
  )))
  const failed = results.filter(r => r.status === 'rejected').length
  if (failed) toast.warning(`${results.length - failed}/${results.length}`)
  else toast.success(t('saved'))
}

const headerMoreItems = computed<DfMoreMenuItem[]>(() => [
  { id: 'creator', label: t('creatorStudio'), icon: Hammer, onSelect: () => { void router.push('/creator') } },
  { id: 'compendium', label: t('modCompendiumImport'), icon: BookOpen, onSelect: () => { compendiumOpen.value = true } },
  { id: 'guide-import', label: t('modImportGuideEntry'), icon: Sparkles, onSelect: () => { void router.push('/modules/import') } },
])

onMounted(() => { void loadAll(); if (String(route.query.import || '') === '1') importOpen.value = true })
watch(() => installTasks.completionTick, () => { communityDirty.value = true; void loadAll() })
usePageRefresh(() => activeTab.value === 'community' ? communityRef.value?.refreshActive?.() : loadAll())
</script>

<template>
  <DfPageShell eyebrow="CONTENT PACKS" :title="t('modulesLibrary')" :subtitle="t('modulesMarketLead')">
    <template #actions>
      <DfButton v-if="activeTab !== 'community'" size="sm" variant="primary" @click="importOpen = true">
        <Upload class="h-4 w-4" />
        <span>{{ t('import') }}</span>
      </DfButton>
      <DfButton size="sm" variant="outline" data-testid="community-switch" @click="toggleCommunity">
        <StoreIcon class="h-4 w-4" />{{ activeTab === 'community' ? t('storeHome') : t('storeCommunity') }}
      </DfButton>
      <ModuleSubmissionGuide v-if="activeTab !== 'community'" />
      <DfMoreMenu v-if="activeTab !== 'community'" :items="headerMoreItems" size="sm" width="w-48" :busy="loading" />
    </template>

    <div v-if="communityOpened" v-show="activeTab === 'community'" data-testid="community-panel"><CommunityStores ref="communityRef" @installed="refreshInstalled" @installed-view="activeTab = 'installed'" /></div>

    <!-- Archive Missing Module Recovery Mode Banner -->
    <section
      v-if="activeTab !== 'community' && (recoveryGame || recoveryAdventure)"
      class="rounded-2xl border border-[var(--warning)]/50 bg-[var(--warning-soft)] px-5 py-4 flex flex-wrap items-center justify-between gap-3 text-xs"
    >
      <div class="flex items-start gap-2.5">
        <AlertTriangle class="h-4 w-4 text-[var(--warning)] shrink-0 mt-0.5" />
        <div>
          <strong class="block text-[var(--text-primary)]">{{ recoveryAdventure || recoveryGame }}</strong>
          <p class="text-[var(--text-secondary)] mt-0.5">{{ t('modRecoveryBanner') }}</p>
        </div>
      </div>
      <DfButton v-if="recoveryGame" size="xs" variant="primary" @click="router.push({ name: 'play', query: { game: recoveryGame } })">
        <Play class="h-3.5 w-3.5" />
        <span>{{ t('continueAdventure') }}</span>
      </DfButton>
    </section>

    <!-- Updates Available Banner -->
    <div v-if="activeTab !== 'community' && updatableCount > 0" role="status" data-testid="module-updates-banner" class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs">
      <span class="font-medium text-[var(--warning)]">{{ t('modUpdatesAvailableBanner', { count: updatableCount }) }}</span>
      <DfButton size="xs" variant="primary" :loading="modulesBusy" @click="updateAll">
        <CloudDownload class="h-3.5 w-3.5" /><span>{{ t('modUpdateAll') }} ({{ updatableCount }})</span>
      </DfButton>
    </div>

    <!-- Randomized Featured Pack Spotlight -->
    <section
      v-if="activeTab === 'store' && featuredPack"
      class="df-hero-frame df-corner-ornaments relative overflow-hidden rounded-2xl p-6 flex flex-wrap items-center justify-between gap-5 df-on-media bg-[var(--module-spotlight-bg)]"
      data-testid="module-spotlight"
    >
      <StoreCover backdrop :row="featuredPack" :installed-url="coverUrls?.[featuredPack.id]" />
      <div
        class="pointer-events-none absolute inset-0 bg-gradient-to-r from-[var(--overlay-scrim-base)]/92 via-[var(--overlay-scrim-base)]/75 to-[var(--overlay-scrim-base)]/55"
        aria-hidden="true"
      />
      <div class="relative z-10 space-y-2 max-w-2xl">
        <div class="flex flex-wrap items-center gap-2 text-xs">
          <span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-strong)] font-semibold">
            <Sparkles class="h-3 w-3" />
            {{ featuredPack.trust_level === 'official' ? t('modFilterOfficial') : t('modSpotlightTag') }}
          </span>
          <span class="font-mono text-slate-200/80">v{{ featuredPack.latest_version || featuredPack.version }}</span>
          <span v-if="featuredPack.stats?.downloads_total" class="inline-flex items-center gap-1 font-mono text-slate-100">
            <CloudDownload class="h-3 w-3" />{{ featuredPack.stats.downloads_total }}
          </span>
          <span v-if="featuredPack.stats?.likes" class="inline-flex items-center gap-1 text-rose-400 font-mono">
            <Heart class="h-3 w-3" />{{ featuredPack.stats.likes }}
          </span>
          <span v-if="featuredPack.stats?.rating_average || featuredPack.stars" class="inline-flex items-center gap-1 text-[var(--accent-strong)]">
            <Star class="h-3 w-3" />{{ featuredPack.stats?.rating_average ? featuredPack.stats.rating_average.toFixed(1) : featuredPack.stars }}
          </span>
        </div>
        <h2 class="df-display text-2xl font-bold text-white drop-shadow-sm">{{ featuredPack.name }}</h2>
        <p class="text-sm leading-relaxed line-clamp-2 text-slate-100/90">{{ featuredPack.description || t('noDescription') }}</p>
      </div>
      <div class="relative z-10 flex flex-wrap items-center gap-2">
        <DfButton v-if="spotlightPool.length > 1" size="sm" variant="outline" data-testid="module-spotlight-shuffle" @click="shuffleSpotlight">
          <Shuffle class="h-3.5 w-3.5" />
          <span>{{ t('modShuffleSpotlight') }}</span>
        </DfButton>
        <DfButton size="sm" variant="outline" @click="detailItem = featuredPack">{{ t('details') }}</DfButton>
        <DfButton size="md" variant="primary" :loading="moduleRunningIds.includes(featuredPack.id)" :disabled="!canApplyMarketVersion(featuredPack)" @click="installOrUpdate(featuredPack)">
          <CloudDownload class="h-4 w-4" />
          <span>{{ featuredPack.installed ? (featuredPack.update_available ? t('update') : t('installed')) : t('install') }}</span>
        </DfButton>
      </div>
    </section>

    <!-- Tabs + Search + Category Chips + Multi-Facet Filter Bar -->
    <div v-if="activeTab !== 'community'" class="space-y-2.5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1 text-xs">
          <button type="button" class="h-8 px-3.5 rounded-lg font-semibold cursor-pointer" :class="activeTab === 'store' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'store'">
            {{ t('modStoreTab') }} ({{ market.length }})
          </button>
          <button type="button" class="h-8 px-3.5 rounded-lg font-semibold cursor-pointer inline-flex items-center gap-1.5" :class="activeTab === 'installed' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'installed'">
            <span>{{ t('modInstalledTab') }} ({{ installed.length }})</span>
            <span v-if="updatableCount > 0" class="px-1.5 py-0.2 rounded-full bg-[var(--warning-soft)] text-[10px] font-bold font-mono text-[var(--warning)]">{{ updatableCount }}</span>
          </button>
        </div>

        <div class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
          <div class="relative w-full sm:w-56">
            <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input v-model="search" type="search" :placeholder="`${t('search')}…`" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-9 pr-3 text-[16px] sm:text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]">
          </div>
          <template v-if="activeTab === 'store'">
            <div class="w-36 shrink-0">
              <DfSelect v-model="sortMode" size="sm">
                <option value="recommended">{{ t('modSortRecommended') }}</option>
                <option value="newest">{{ t('modSortNewest') }}</option>
                <option value="downloads">{{ t('modSortDownloads') }}</option>
                <option value="likes">{{ t('modSortLikes') }}</option>
                <option value="rating">{{ t('modSortStars') }}</option>
                <option value="name">{{ t('sortName') }}</option>
              </DfSelect>
            </div>
            <DfButton size="sm" class="shrink-0" :variant="showAdvancedFilters || hasActiveFilter ? 'accent-soft' : 'outline'" @click="showAdvancedFilters = !showAdvancedFilters">
              <SlidersHorizontal class="h-3.5 w-3.5" />
              <span>{{ t('modFilterToggle') }}</span>
            </DfButton>
          </template>
        </div>
      </div>

      <!-- Category Chips + Advanced Facets -->
      <div v-if="activeTab === 'store'" class="flex flex-wrap items-center gap-1.5 text-xs">
        <button
          v-for="chip in ([
            { id: 'all' as const, label: t('all') },
            { id: 'adventure' as const, label: t('modFilterAdventure') },
            { id: 'rules' as const, label: t('ruleSystem') },
            { id: 'pack' as const, label: t('modFilterPack') },
            { id: 'official' as const, label: t('modFilterOfficial') },
          ])"
          :key="chip.id"
          type="button"
          class="h-7 px-3 rounded-full border transition-colors cursor-pointer"
          :class="filterKind === chip.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
          @click="filterKind = chip.id"
        >
          {{ chip.label }}
        </button>
        <button v-if="hasActiveFilter" type="button" class="ml-auto text-[11.5px] text-[var(--accent-strong)] hover:underline cursor-pointer" @click="resetFilters">
          {{ t('clearSearch') }}
        </button>
      </div>

      <div v-if="activeTab === 'store' && showAdvancedFilters" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
        <label class="space-y-1">
          <span class="text-[11px] text-[var(--text-muted)]">{{ t('ruleSystem') }}</span>
          <DfSelect v-model="filterRuleset" size="sm">
            <option value="all">{{ t('all') }}</option>
            <option v-for="rt in rulesetOptions" :key="rt" :value="rt">{{ rt }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[11px] text-[var(--text-muted)]">{{ t('language') }}</span>
          <DfSelect v-model="filterLanguage" size="sm">
            <option value="all">{{ t('all') }}</option>
            <option v-for="lg in languageOptions" :key="lg" :value="lg">{{ lg }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[11px] text-[var(--text-muted)]">{{ t('loreTags') }}</span>
          <DfSelect v-model="filterTag" size="sm">
            <option value="all">{{ t('all') }}</option>
            <option v-for="tg in tagOptions" :key="tg" :value="tg">#{{ tg }}</option>
          </DfSelect>
        </label>
      </div>
    </div>

    <DfLoadingState v-if="activeTab !== 'community'" :loading="loading" :loaded="loaded" :error="loadError" variant="cards" :count="6" @retry="loadAll">
      <div v-if="activeTab === 'store'" class="space-y-6">
        <ModuleMarketHotShelves v-if="showHotShelves" :items="market" :cover-urls="coverUrls" :busy-ids="moduleRunningIds" @detail="detailItem = $event" @install="installOrUpdate" @see-all="viewAllBySort" />
        <div ref="catalogSectionEl" class="space-y-3">
          <div v-if="showHotShelves" class="flex items-center justify-between pt-2 border-t border-[var(--border-subtle)]">
            <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ t('modAllPacksTitle') }} ({{ filteredMarket.length }})</h3>
          </div>
          <ModuleStoreCardGrid :items="filteredMarket" :cover-urls="coverUrls" :loading="loading" :busy-ids="moduleRunningIds" @detail="detailItem = $event" @install="installOrUpdate" />
        </div>
      </div>
      <ModuleInstalledGrid v-else :items="filteredInstalled" :cover-urls="coverUrls" :updates-by-id="updatableById" :busy-ids="moduleRunningIds" :loading="loading" @update="installOrUpdate" />
    </DfLoadingState>

    <ModuleMarketDetailModal :installed-url="detailItem ? coverUrls[detailItem.id] : undefined" :item="detailItem" :busy="Boolean(detailItem && moduleRunningIds.includes(detailItem.id))" @close="detailItem = null" @install="installOrUpdate" />
    <!-- Local 2-Step .dfplugin Import Modal -->
    <DfModal :open="importOpen" :title="t('import')" width="max-w-md" @close="importOpen = false">
      <div class="space-y-3 text-xs">
        <p class="text-[var(--text-secondary)]">{{ t('modLocalImportHint') }}</p>
        <DfFilePicker :file="importFile" accept=".dfplugin,.zip,application/zip" @change="onPickPackage" />
        <div v-if="importPreview" class="space-y-2">
          <div v-if="importPreview.blockers.length" class="rounded-xl border border-[var(--danger)]/45 bg-[var(--danger-soft)] p-3 text-[var(--danger)] space-y-1">
            <strong>{{ t('modImportBlockers') }}</strong>
            <div v-for="(b, idx) in importPreview.blockers" :key="idx">• {{ b }}</div>
          </div>
          <div v-if="importPreview.warnings.length" class="rounded-xl border border-[var(--warning)]/45 bg-[var(--warning-soft)] p-3 text-[var(--warning)] space-y-1">
            <div v-for="(w, idx) in importPreview.warnings" :key="idx">• {{ w }}</div>
          </div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="importOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="importBusy" :disabled="!canCommitImport" @click="commitLocalPackage">
          {{ t('import') }}
        </DfButton>
      </template>
    </DfModal>

    <CompendiumImportDialog :open="compendiumOpen" @close="compendiumOpen = false" @imported="loadAll" />
  </DfPageShell>
</template>
