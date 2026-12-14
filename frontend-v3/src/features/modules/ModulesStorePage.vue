<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  CloudDownload,
  ExternalLink,
  Package,
  Play,
  RefreshCw,
  ScrollText,
  Search,
  ShieldCheck,
  Sparkles,
  Star,
  Upload,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { modulesFeatureApi, type ModuleMarketItem, type ModuleSummary } from './api'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<'store' | 'installed'>('store')
const installed = ref<ModuleSummary[]>([])
const market = ref<ModuleMarketItem[]>([])
const loading = ref(false)
const busyId = ref('')
const search = ref('')
const filterKind = ref<'all' | 'adventure' | 'pack' | 'official'>('all')
const sortMode = ref<'recommended' | 'downloads' | 'stars' | 'name'>('recommended')

// Local 2-step .dfplugin import modal
const importOpen = ref(false)
const importFile = ref<File | null>(null)
const importPreview = ref<{ blockers: string[]; warnings: string[] } | null>(null)
const importBusy = ref(false)

// Foundry / External Module Metadata Preview modal
const compendiumOpen = ref(false)
const compendiumFile = ref<File | null>(null)
const compendiumText = ref('')
const compendiumName = ref('')
const compendiumPreview = ref<Record<string, unknown> | null>(null)
const compendiumBusy = ref(false)

const recoveryGame = computed(() => String(route.query.game || ''))
const recoveryAdventure = computed(() => String(route.query.adventure || ''))

const updatableCount = computed(() => market.value.filter(m => m.installed && m.update_available).length)

const featuredPack = computed(() => {
  const candidates = market.value.filter(m => m.trust_level === 'official' || m.trust_level === 'verified')
  return candidates[0] || market.value[0] || null
})

const filteredMarket = computed(() => {
  const q = search.value.trim().toLowerCase()
  const list = market.value.filter(m => {
    if (filterKind.value === 'adventure' && m.content_profile !== 'adventure-module' && !(m.adventure_count && m.adventure_count > 0)) return false
    if (filterKind.value === 'pack' && m.content_profile === 'adventure-module') return false
    if (filterKind.value === 'official' && m.trust_level !== 'official' && m.trust_level !== 'verified') return false
    if (!q) return true
    return `${m.name} ${m.id} ${m.description} ${(m.tags || []).join(' ')}`.toLowerCase().includes(q)
  })
  return [...list].sort((a, b) => {
    if (sortMode.value === 'downloads') return (b.stats?.downloads_total || 0) - (a.stats?.downloads_total || 0)
    if (sortMode.value === 'stars') return (b.stars || 0) - (a.stars || 0)
    if (sortMode.value === 'name') return a.name.localeCompare(b.name)
    const ta = a.trust_level === 'official' ? 2 : a.trust_level === 'verified' ? 1 : 0
    const tb = b.trust_level === 'official' ? 2 : b.trust_level === 'verified' ? 1 : 0
    return tb - ta || (b.stars || 0) - (a.stars || 0)
  })
})

const filteredInstalled = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return installed.value
  return installed.value.filter(m => `${m.name} ${m.id} ${m.description || ''}`.toLowerCase().includes(q))
})

async function loadAll() {
  loading.value = true
  try {
    const [ins, mkt] = await Promise.allSettled([
      modulesFeatureApi.list(),
      modulesFeatureApi.marketplace(),
    ])
    if (ins.status === 'fulfilled') installed.value = ins.value.modules || []
    else toast.error(errorMessage(ins.reason))
    if (mkt.status === 'fulfilled') market.value = mkt.value.modules || mkt.value.items || []
    else toast.error(errorMessage(mkt.reason))
    if (!market.value.length && installed.value.length) activeTab.value = 'installed'
  } finally {
    loading.value = false
  }
}

async function installOrUpdate(item: ModuleMarketItem) {
  busyId.value = item.id
  try {
    if (item.installed && item.update_available) {
      await modulesFeatureApi.update(item.id)
      toast.success(t('settingsSaved'))
    } else {
      const res = await modulesFeatureApi.installMarket(item.id, false)
      if (res.enabled === false) {
        const enableNow = await toast.confirm({ title: item.name, content: t('resume') })
        if (enableNow) await modulesFeatureApi.enable(item.id)
      }
      toast.success(t('installed'))
    }
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyId.value = ''
  }
}

async function updateAll() {
  const targets = market.value.filter(m => m.installed && m.update_available)
  if (!targets.length) return
  busyId.value = '__all__'
  try {
    const results = await Promise.allSettled(targets.map(item => modulesFeatureApi.update(item.id)))
    const failed = results.filter(r => r.status === 'rejected').length
    if (failed) toast.warning(`${results.length - failed}/${results.length}`)
    else toast.success(t('settingsSaved'))
    await loadAll()
  } finally {
    busyId.value = ''
  }
}

async function onPickPackage(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0] || null
  importFile.value = file
  importPreview.value = null
  if (!file) return
  importBusy.value = true
  try {
    const form = new FormData()
    form.append('file', file)
    const res = await modulesFeatureApi.previewImport(form)
    importPreview.value = { blockers: res.blockers || [], warnings: res.warnings || [] }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    importBusy.value = false
  }
}

async function commitLocalPackage() {
  if (!importFile.value) return
  importBusy.value = true
  try {
    const form = new FormData()
    form.append('file', importFile.value)
    const res = await modulesFeatureApi.importPackage(form)
    importOpen.value = false
    importFile.value = null
    importPreview.value = null
    if (res.id && res.enabled === false) {
      const enableNow = await toast.confirm({ title: res.name || res.id, content: t('resume') })
      if (enableNow) await modulesFeatureApi.enable(res.id)
    }
    toast.success(t('importSuccess'))
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    importBusy.value = false
  }
}

async function onPickCompendiumFile(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0] || null
  compendiumFile.value = file
  if (!file) return
  compendiumName.value = file.name
  compendiumText.value = await file.text()
  compendiumPreview.value = null
}

async function previewCompendium() {
  if (!compendiumText.value.trim() && !compendiumFile.value) return
  compendiumBusy.value = true
  try {
    const form = new FormData()
    const fileToSend = compendiumFile.value || new File([compendiumText.value], compendiumName.value || 'module.json', { type: 'application/json' })
    form.append('file', fileToSend)
    compendiumPreview.value = await modulesFeatureApi.externalModulePreview(form)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    compendiumBusy.value = false
  }
}

function closeCompendiumPreview() {
  compendiumOpen.value = false
  compendiumPreview.value = null
  compendiumFile.value = null
  compendiumText.value = ''
}

onMounted(loadAll)
</script>

<template>
  <DfPageShell eyebrow="CONTENT PACKS" :title="t('modulesLibrary')" :subtitle="t('pluginContentPackBoundary')">
    <template #actions>
      <DfButton v-if="updatableCount > 0" size="sm" variant="accent-soft" :loading="busyId === '__all__'" @click="updateAll">
        <CloudDownload class="h-4 w-4" />
        <span>{{ t('modUpdateAll') }} ({{ updatableCount }})</span>
      </DfButton>
      <DfButton size="sm" variant="outline" @click="compendiumOpen = true">
        <BookOpen class="h-4 w-4" />
        <span>{{ t('modCompendiumImport') }}</span>
      </DfButton>
      <DfButton size="sm" variant="outline" @click="importOpen = true">
        <Upload class="h-4 w-4" />
        <span>{{ t('import') }}</span>
      </DfButton>
      <DfButton size="sm" :loading="loading" @click="loadAll">
        <RefreshCw class="h-4 w-4" />
        <span>{{ t('refresh') }}</span>
      </DfButton>
    </template>

    <!-- Archive Missing Module Recovery Mode Banner -->
    <section
      v-if="recoveryGame || recoveryAdventure"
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

    <!-- Featured Pack Spotlight -->
    <section
      v-if="activeTab === 'store' && featuredPack"
      class="df-hero-frame df-corner-ornaments rounded-2xl bg-[var(--bg-surface-1)] p-6 flex flex-wrap items-center justify-between gap-5"
    >
      <div class="space-y-2 max-w-2xl">
        <div class="flex items-center gap-2 text-xs">
          <span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-strong)] font-semibold">
            <Sparkles class="h-3 w-3" />
            {{ featuredPack.trust_level === 'official' ? t('modFilterOfficial') : t('modulesLibrary') }}
          </span>
          <span class="font-mono text-[var(--text-muted)]">v{{ featuredPack.latest_version || featuredPack.version }}</span>
          <span v-if="featuredPack.stars" class="inline-flex items-center gap-1 text-[var(--accent-strong)]"><Star class="h-3 w-3" />{{ featuredPack.stars }}</span>
        </div>
        <h2 class="df-display text-2xl font-bold text-[var(--text-primary)]">{{ featuredPack.name }}</h2>
        <p class="text-sm text-[var(--text-secondary)] leading-relaxed line-clamp-2">{{ featuredPack.description || t('noDescription') }}</p>
      </div>
      <div class="flex items-center gap-2">
        <DfButton size="md" variant="primary" :loading="busyId === featuredPack.id" @click="installOrUpdate(featuredPack)">
          <CloudDownload class="h-4 w-4" />
          <span>{{ featuredPack.installed ? (featuredPack.update_available ? t('modUpdateAll') : t('installed')) : t('install') }}</span>
        </DfButton>
        <RouterLink v-if="featuredPack.installed" :to="{ name: 'module-detail', params: { moduleId: featuredPack.id } }">
          <DfButton size="md" variant="outline"><span>{{ t('open') }}</span><ArrowRight class="h-4 w-4" /></DfButton>
        </RouterLink>
      </div>
    </section>

    <!-- Tabs + Filter Toolbar -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1 text-xs">
        <button type="button" class="h-8 px-3.5 rounded-lg font-semibold cursor-pointer" :class="activeTab === 'store' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'store'">
          {{ t('modStoreTab') }} ({{ market.length }})
        </button>
        <button type="button" class="h-8 px-3.5 rounded-lg font-semibold cursor-pointer" :class="activeTab === 'installed' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'installed'">
          {{ t('modInstalledTab') }} ({{ installed.length }})
        </button>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <div class="relative w-56">
          <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input v-model="search" type="search" :placeholder="t('search')" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
        </div>
        <div v-if="activeTab === 'store'" class="w-36">
          <DfSelect v-model="sortMode" size="sm">
            <option value="recommended">{{ t('modSortRecommended') }}</option>
            <option value="downloads">{{ t('modSortDownloads') }}</option>
            <option value="stars">{{ t('modSortStars') }}</option>
            <option value="name">{{ t('modSortName') }}</option>
          </DfSelect>
        </div>
      </div>
    </div>

    <!-- Category Filter Pills (Store Tab) -->
    <div v-if="activeTab === 'store'" class="flex flex-wrap items-center gap-1.5">
      <button
        v-for="f in ([
          { id: 'all', label: t('modFilterAll') },
          { id: 'adventure', label: t('modFilterAdventure') },
          { id: 'pack', label: t('modFilterPack') },
          { id: 'official', label: t('modFilterOfficial') },
        ] as const)"
        :key="f.id"
        type="button"
        class="h-7 px-3 rounded-lg border text-xs cursor-pointer"
        :class="filterKind === f.id
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
        @click="filterKind = f.id"
      >
        {{ f.label }}
      </button>
    </div>

    <!-- STORE GRID -->
    <div v-if="activeTab === 'store'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <p v-if="!loading && !filteredMarket.length" class="col-span-full df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
      <article v-for="item in filteredMarket" :key="item.id" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors">
        <div class="space-y-2">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <h3 class="df-display text-base font-bold text-[var(--text-primary)] truncate">{{ item.name || item.id }}</h3>
              <p class="text-[11px] font-mono text-[var(--text-muted)] truncate">{{ item.author || item.id }} · v{{ item.latest_version || item.version }}</p>
            </div>
            <span v-if="item.trust_level === 'official' || item.trust_level === 'verified'" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)] text-[10.5px] shrink-0">
              <ShieldCheck class="h-3 w-3" />
              {{ t('modFilterOfficial') }}
            </span>
          </div>
          <p class="text-xs text-[var(--text-secondary)] line-clamp-3 leading-relaxed">{{ item.description || t('noDescription') }}</p>
          <div class="flex flex-wrap gap-1.5 text-[10.5px]">
            <span v-if="item.adventure_count" class="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">
              <ScrollText class="h-3 w-3 text-[var(--accent-strong)]" />{{ item.adventure_count }}
            </span>
            <span v-if="item.stars" class="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--accent-strong)]">
              <Star class="h-3 w-3" />{{ item.stars }}
            </span>
            <span v-for="tag in (item.tags || []).slice(0, 3)" :key="tag" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">{{ tag }}</span>
          </div>
        </div>

        <div class="flex items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]">
          <DfButton
            size="xs"
            :variant="item.installed && !item.update_available ? 'outline' : 'primary'"
            :disabled="Boolean(item.installed && !item.update_available)"
            :loading="busyId === item.id"
            class="flex-1"
            @click="installOrUpdate(item)"
          >
            <CloudDownload class="h-3.5 w-3.5" />
            <span>{{ item.installed ? (item.update_available ? t('modUpdateAll') : t('installed')) : t('install') }}</span>
          </DfButton>
          <RouterLink v-if="item.installed" :to="{ name: 'module-detail', params: { moduleId: item.id } }">
            <DfButton size="xs" variant="outline">{{ t('open') }}</DfButton>
          </RouterLink>
        </div>
      </article>
    </div>

    <!-- INSTALLED PACKS GRID -->
    <div v-else class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <p v-if="!loading && !filteredInstalled.length" class="col-span-full df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
      <RouterLink
        v-for="mod in filteredInstalled"
        :key="mod.id"
        :to="{ name: 'module-detail', params: { moduleId: mod.id } }"
        class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-3 hover:border-[var(--accent-border)] transition-colors"
      >
        <div class="space-y-2">
          <div class="flex items-center justify-between gap-2">
            <h3 class="df-display text-base font-bold text-[var(--text-primary)] inline-flex items-center gap-2 truncate">
              <Package class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
              <span class="truncate">{{ mod.name || mod.id }}</span>
            </h3>
            <span class="text-[11px] font-mono text-[var(--accent-strong)] shrink-0">v{{ mod.version }}</span>
          </div>
          <p class="text-xs text-[var(--text-secondary)] line-clamp-2">{{ mod.description || mod.id }}</p>
        </div>
        <div class="flex items-center justify-between pt-3 border-t border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
          <div class="flex items-center gap-3">
            <span v-if="mod.adventure_count">{{ t('adventuresLibrary') }} {{ mod.adventure_count }}</span>
            <span v-if="mod.lorebook_count">{{ t('lorebook') }} {{ mod.lorebook_count }}</span>
          </div>
          <span class="inline-flex items-center gap-1 font-semibold text-[var(--accent-strong)]">
            {{ t('open') }} <ExternalLink class="h-3 w-3" />
          </span>
        </div>
      </RouterLink>
    </div>

    <!-- Local 2-Step Package Import Modal -->
    <DfModal :open="importOpen" :title="t('modImportPreviewTitle')" width="max-w-md" @close="importOpen = false">
      <div class="space-y-3 text-xs">
        <input type="file" accept=".dfplugin" @change="onPickPackage" />
        <div v-if="importPreview?.blockers?.length" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-3 space-y-1 text-[var(--danger)]">
          <strong>{{ t('modBlockersTitle') }}</strong>
          <ul class="list-disc pl-4 space-y-0.5"><li v-for="(b, i) in importPreview.blockers" :key="i">{{ b }}</li></ul>
        </div>
        <div v-if="importPreview?.warnings?.length" class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 space-y-1 text-[var(--warning)]">
          <strong>{{ t('modWarningsTitle') }}</strong>
          <ul class="list-disc pl-4 space-y-0.5"><li v-for="(w, i) in importPreview.warnings" :key="i">{{ w }}</li></ul>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="importOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="importBusy" :disabled="!importFile || Boolean(importPreview?.blockers?.length)" @click="commitLocalPackage">{{ t('import') }}</DfButton>
      </template>
    </DfModal>

    <!-- Foundry Compendium 2-Step Importer Modal -->
    <DfModal :open="compendiumOpen" :title="t('modCompendiumImport')" width="max-w-lg" @close="compendiumOpen = false">
      <div class="space-y-3 text-xs">
        <p class="text-[var(--text-muted)]">{{ t('modCompendiumHint') }}</p>
        <input type="file" accept=".json,.jsonl,.ndjson,.yaml,.yml" @change="onPickCompendiumFile" />
        <textarea
          v-model="compendiumText"
          rows="5"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 font-mono text-[11px] outline-none"
        />
        <details v-if="compendiumPreview" open class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-canvas)]/70 p-2.5">
          <summary class="text-[11px] font-medium text-[var(--accent-strong)] cursor-pointer">{{ t('viewRawJson') }}</summary>
          <pre class="mt-2 max-h-40 overflow-auto font-mono text-[10.5px] text-[var(--text-secondary)]">{{ JSON.stringify(compendiumPreview, null, 2) }}</pre>
        </details>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="closeCompendiumPreview">{{ t('close') }}</DfButton>
        <DfButton variant="primary" :loading="compendiumBusy" :disabled="!compendiumText.trim()" @click="previewCompendium">{{ t('loreImportPreview') }}</DfButton>
      </template>
    </DfModal>
  </DfPageShell>
</template>
