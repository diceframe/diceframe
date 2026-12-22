<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { ArrowRight, BookOpen, Compass, Copy, Download, Edit3, Globe, Hammer, Package, Play, Plus, RefreshCw, ScrollText, Search, Shield, Sparkles, Trash2, Upload, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import AdventureScriptImportModal from '@/features/adventures/AdventureScriptImportModal.vue'
import AdventureVisualModal from './AdventureVisualModal.vue'
import RuleVisualModal from './RuleVisualModal.vue'
import { catalogApi, lorebookApi } from '@/api/endpoints'
import { errorMessage, invalidateApiCache, peekApiCache } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import type { LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleDescription, resolveRuleTitle } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{ mode: 'library' | 'worlds' | 'rules' | 'adventures' }>()
const router = useRouter()
const { locale, t } = useAppLocale()
const { resolveCoverUrl } = useThemeState()
const toast = useToastStore()

const cachedW = peekApiCache<{ templates?: WorldSummary[]; worlds?: WorldSummary[] }>('/world-templates')
const cachedR = peekApiCache<{ rules?: RuleSummary[] }>('/rules')
const cachedG = peekApiCache<{ gameplays?: Array<Record<string, unknown>> }>('/gameplays')
const cachedA = peekApiCache<{ adventures?: Array<Record<string, unknown>> }>('/adventures')
const cachedM = peekApiCache<{ modules?: Array<Record<string, unknown>> }>('/modules')
const cachedLb = peekApiCache<{ books?: LorebookCard[]; lorebooks?: LorebookCard[] }>('/lorebooks?scope=all')

const worlds = ref<WorldSummary[]>(cachedW?.templates || cachedW?.worlds || [])
const rules = ref<RuleSummary[]>(cachedR?.rules || [])
const gameplays = ref<Array<Record<string, unknown>>>(cachedG?.gameplays || [])
const adventures = ref<Array<Record<string, unknown>>>(cachedA?.adventures || [])
const modules = ref<Array<Record<string, unknown>>>(cachedM?.modules || [])
const lorebooks = ref<LorebookCard[]>(cachedLb?.books || cachedLb?.lorebooks || [])
const modeHasSeed = (m: typeof props.mode) =>
  m === 'rules' ? Boolean(cachedR) : m === 'worlds' ? Boolean(cachedW) : m === 'adventures' ? Boolean(cachedA) : Boolean(cachedW || cachedA)
const loading = ref(!modeHasSeed(props.mode))
const loaded = ref(modeHasSeed(props.mode))
const loadError = ref('')
const saving = ref(false)

// Shared search/filter controls
const search = ref('')
const langFilter = ref('')
const libraryTab = ref<'all' | 'adventures' | 'worlds' | 'lorebooks' | 'modules'>('all')
const rulesSubTab = ref<'rules' | 'gameplays'>('rules')

// World Definition CRUD Modal
const worldModalOpen = ref(false)
const worldDraft = ref<{ id?: string; name: string; description: string; starter_scene: string; gm_style: string }>({
  name: '',
  description: '',
  starter_scene: '',
  gm_style: '',
})

// Visual Adventures & Rules Modals
const advModalOpen = ref(false)
const editingAdventure = ref<Record<string, unknown> | null>(null)
const advScriptImportOpen = ref(false)
const advImportInput = ref<HTMLInputElement | null>(null)

const ruleModalOpen = ref(false)
const editingRule = ref<RuleSummary | null>(null)

const filteredWorlds = computed(() => {
  const q = search.value.trim().toLowerCase()
  return worlds.value.filter(w => {
    if (langFilter.value && String(w.language || '') !== langFilter.value) return false
    if (!q) return true
    return `${w.name || ''} ${w.world_name || ''} ${w.description || ''}`.toLowerCase().includes(q)
  })
})

const filteredRules = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return rules.value
  return rules.value.filter(r =>
    `${resolveRuleTitle(r, locale.value)} ${r.rule_id} ${resolveRuleDescription(r, locale.value)}`.toLowerCase().includes(q),
  )
})

function libraryTabLabel(tab: 'all' | 'adventures' | 'worlds' | 'lorebooks' | 'modules'): string {
  if (tab === 'adventures') return t('contentTabAdventures')
  if (tab === 'worlds') return t('contentTabWorlds')
  if (tab === 'lorebooks') return t('contentTabLorebooks')
  if (tab === 'modules') return t('contentTabModules')
  return t('all')
}

const filteredAdventures = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return adventures.value
  return adventures.value.filter(a => `${a.title || ''} ${a.name || ''} ${a.description || ''}`.toLowerCase().includes(q))
})

const filteredModules = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return modules.value
  return modules.value.filter(m => `${m.name || ''} ${m.title || ''} ${m.description || ''}`.toLowerCase().includes(q))
})

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const m = props.mode
    const needWorlds = m === 'library' || m === 'worlds'
    const needRules = m === 'rules'
    const needAdv = m === 'library' || m === 'adventures'
    const needMod = m === 'library'
    const needLb = m === 'library'
    const [wTpl, wCustom, r, g, a, mod, lb] = await Promise.allSettled([
      needWorlds ? catalogApi.worlds() : Promise.resolve(null),
      needWorlds ? lorebookApi.worlds() : Promise.resolve(null),
      needRules ? catalogApi.rules() : Promise.resolve(null),
      needRules ? catalogApi.gameplays() : Promise.resolve(null),
      needAdv ? catalogApi.adventures() : Promise.resolve(null),
      needMod ? catalogApi.modules() : Promise.resolve(null),
      needLb ? lorebookApi.books(undefined, true) : Promise.resolve(null),
    ])
    const relevant = [needWorlds ? wTpl : null, needRules ? r : null, needAdv ? a : null].filter(Boolean)
    if (relevant.length && relevant.every(x => x?.status === 'rejected') && !loaded.value) {
      loadError.value = errorMessage((relevant[0] as PromiseRejectedResult).reason)
      return
    }
    if (needWorlds) {
      const mergedWorlds = new Map<string, WorldSummary>()
      if (wTpl.status === 'fulfilled' && wTpl.value) {
        for (const item of wTpl.value.templates || wTpl.value.worlds || []) {
          const k = String(item.id || item.world_id || '')
          if (k) mergedWorlds.set(k, item)
        }
      }
      if (wCustom.status === 'fulfilled' && wCustom.value) {
        for (const item of wCustom.value.worlds || wCustom.value.templates || []) {
          const k = String(item.id || item.world_id || '')
          if (k && !mergedWorlds.has(k)) mergedWorlds.set(k, item)
        }
      }
      worlds.value = Array.from(mergedWorlds.values())
    }
    if (r.status === 'fulfilled' && r.value) rules.value = r.value.rules || []
    if (g.status === 'fulfilled' && g.value) gameplays.value = g.value.gameplays || []
    if (a.status === 'fulfilled' && a.value) adventures.value = a.value.adventures || []
    if (mod.status === 'fulfilled' && mod.value) modules.value = mod.value.modules || []
    if (lb.status === 'fulfilled' && lb.value) lorebooks.value = lb.value.books || lb.value.lorebooks || []
    loaded.value = true
  } finally {
    loading.value = false
  }
}

// World CRUD
function openWorldModal(w?: WorldSummary) {
  const rec = (w || {}) as Record<string, unknown>
  worldDraft.value = {
    id: w ? String(w.id || w.world_id || '') : undefined,
    name: String(w?.name || w?.world_name || ''),
    description: String(w?.description || rec.world_setting || ''),
    starter_scene: String(rec.starter_scene || ''),
    gm_style: String(rec.gm_style || ''),
  }
  worldModalOpen.value = true
}

async function saveWorld() {
  if (!worldDraft.value.name.trim()) return
  saving.value = true
  try {
    const gmStyleRaw = worldDraft.value.gm_style.trim()
    const payload = {
      name: worldDraft.value.name.trim(),
      description: worldDraft.value.description.trim(),
      world_setting: worldDraft.value.description.trim(),
      starter_scene: worldDraft.value.starter_scene.trim() || undefined,
    }
    let savedWorldId = worldDraft.value.id || ''
    if (savedWorldId) {
      await lorebookApi.updateWorld(savedWorldId, payload)
    } else {
      const created = await lorebookApi.createWorld(payload)
      savedWorldId = String(created.world_id || created.world?.id || created.world?.world_id || '')
    }
    if (savedWorldId && (gmStyleRaw || worldDraft.value.id)) {
      await lorebookApi.updateWorldGmStyle(
        savedWorldId,
        gmStyleRaw ? { custom_instructions: gmStyleRaw } : null,
      ).catch(() => {})
    }
    worldModalOpen.value = false
    toast.success(t('settingsSaved'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function cloneWorld(id: string) {
  try { await lorebookApi.cloneWorld(id); toast.success(t('settingsSaved')); await load() } catch (err) { toast.error(errorMessage(err)) }
}
async function deleteWorld(id: string, name: string) {
  if (!(await toast.confirm({ title: t('delete'), content: name, danger: true }))) return
  try { await lorebookApi.deleteWorld(id); toast.success(t('deleted')); await load() } catch (err) { toast.error(errorMessage(err)) }
}

// Adventures Structured Editor
function openAdvModal(adv?: Record<string, unknown>) {
  editingAdventure.value = adv || null
  advModalOpen.value = true
}

async function copyAdv(id: string) {
  try {
    await catalogApi.copyAdventure(id)
    toast.success(t('settingsSaved'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function exportAdv(id: string, name: string) {
  try {
    const res = await catalogApi.exportAdventure(id)
    await downloadResponse(res, `${name || id}.dfadventure.zip`)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function deleteAdv(id: string, name: string) {
  const ok = await toast.confirm({ title: t('delete'), content: name, danger: true })
  if (!ok) return
  try {
    await catalogApi.deleteAdventure(id)
    toast.success(t('deleted'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleImportAdventure(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    const form = new FormData()
    form.append('file', file)
    await catalogApi.importAdventure(form)
    toast.success(t('importSuccess'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) } finally { ;(e.target as HTMLInputElement).value = '' }
}

function launchWithAdventure(adv: Record<string, unknown>) {
  const id = String(adv.adventure_id || adv.id || '').trim()
  if (!id) { void router.push({ path: '/create' }); return }
  const sourceKind = String(adv.source_kind || (adv.custom ? 'user' : 'builtin')).trim()
  const sourceId = String(adv.source_id || '').trim()
  void router.push({
    path: '/create',
    query: {
      adventure_id: id,
      source_kind: sourceKind,
      ...(sourceId ? { source_id: sourceId } : {}),
    },
  })
}

function launchWithWorld(w: WorldSummary) {
  const id = String(w.id || w.world_id || '')
  void router.push(id ? { path: '/create', query: { world_id: id } } : { path: '/create' })
}

function openRuleModal(r?: RuleSummary) {
  editingRule.value = r || null
  ruleModalOpen.value = true
}

async function deleteRule(r: RuleSummary) {
  const ok = await toast.confirm({ title: t('delete'), content: resolveRuleTitle(r, locale.value), danger: true })
  if (!ok) return
  try {
    await catalogApi.deleteRule(r.rule_id)
    toast.success(t('deleted'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) }
}

watch(() => props.mode, (next) => {
  search.value = ''
  loaded.value = modeHasSeed(next) || (next === 'rules' ? rules.value.length > 0 : next === 'worlds' ? worlds.value.length > 0 : next === 'adventures' ? adventures.value.length > 0 : worlds.value.length > 0 || adventures.value.length > 0)
  void load()
})
onMounted(load)
</script>

<template>
  <DfPageShell
    :eyebrow="props.mode === 'worlds' ? 'WORLD CHRONICLE' : props.mode === 'rules' ? 'RULESETS' : props.mode === 'adventures' ? 'ADVENTURES' : 'SANCTUARY LIBRARY'"
    :title="props.mode === 'worlds' ? t('worldsTitle') : props.mode === 'rules' ? t('navRules') : props.mode === 'adventures' ? t('adventuresLibrary') : t('contentLibrary')"
  >
    <input ref="advImportInput" type="file" accept=".json,.zip,application/json,application/zip" class="hidden" @change="handleImportAdventure" />

    <template #actions>
      <template v-if="props.mode === 'worlds'">
        <DfButton size="sm" variant="primary" @click="openWorldModal()"><Plus class="h-4 w-4" /><span>{{ t('worldsTitle') }}</span></DfButton>
      </template>
      <template v-else-if="props.mode === 'adventures'">
        <DfButton size="sm" variant="outline" @click="router.push('/modules/import')"><Sparkles class="h-4 w-4" /><span>{{ t('modImportGuideEntry') }}</span></DfButton>
        <DfButton size="sm" variant="outline" @click="advScriptImportOpen = true"><BookOpen class="h-4 w-4" /><span>{{ t('advScriptImportTitle') }}</span></DfButton>
        <DfButton size="sm" variant="outline" @click="advImportInput?.click()"><Upload class="h-4 w-4" /><span>{{ t('importAdventure') }}</span></DfButton>
        <DfButton size="sm" variant="primary" @click="openAdvModal()"><Plus class="h-4 w-4" /><span>{{ t('createAdventure') }}</span></DfButton>
      </template>
      <template v-else-if="props.mode === 'library'">
        <DfButton size="sm" variant="outline" @click="router.push('/modules/import')"><Sparkles class="h-4 w-4" /><span>{{ t('modImportGuideEntry') }}</span></DfButton>
      </template>
      <template v-else-if="props.mode === 'rules'">
        <DfButton size="sm" variant="primary" @click="openRuleModal()"><Plus class="h-4 w-4" /><span>{{ t('createCustomRule') }}</span></DfButton>
      </template>
      <DfButton size="sm" :loading="loading" @click="invalidateApiCache(); load()"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
    </template>

    <!-- Shared Filter Bar -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div v-if="props.mode === 'library'" class="inline-flex flex-wrap rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1 text-xs">
        <button v-for="tab in (['all', 'adventures', 'worlds', 'lorebooks', 'modules'] as const)" :key="tab" type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="libraryTab === tab ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="libraryTab = tab">
          {{ libraryTabLabel(tab) }}
        </button>
      </div>
      <div v-else-if="props.mode === 'rules'" class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1 text-xs">
        <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="rulesSubTab === 'rules' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="rulesSubTab = 'rules'">{{ t('navRules') }} ({{ rules.length }})</button>
        <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="rulesSubTab === 'gameplays' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="rulesSubTab = 'gameplays'">{{ t('rulesGameplayModes') }} ({{ gameplays.length }})</button>
      </div>
      <div v-else />

      <div class="flex items-center gap-2">
        <div class="relative w-56">
          <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input v-model="search" type="search" :placeholder="t('search')" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
        </div>
        <div v-if="props.mode === 'worlds' || props.mode === 'library'" class="w-28">
          <DfSelect v-model="langFilter" size="xs">
            <option value="">{{ t('all') }}</option>
            <option value="zh-CN">中文</option>
            <option value="en">EN</option>
          </DfSelect>
        </div>
      </div>
    </div>

    <DfLoadingState :loading="loading" :loaded="loaded" :error="loadError" variant="cards" :count="6" @retry="load">
      <!-- LIBRARY HUB -->
      <template v-if="props.mode === 'library'">
        <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          <RouterLink to="/worlds" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Globe class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('worldsTitle') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ worlds.length }}</p></RouterLink>
          <RouterLink to="/adventures" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><ScrollText class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('adventuresLibrary') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ adventures.length }}</p></RouterLink>
          <RouterLink to="/modules" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Package class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('modulesLibrary') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ modules.length }}</p></RouterLink>
          <RouterLink to="/lorebook" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><BookOpen class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('lorebook') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ lorebooks.length }}</p></RouterLink>
          <RouterLink to="/characters" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Users class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('characterManagement') }}</h3><p class="text-xs text-[var(--text-muted)] inline-flex items-center gap-1">{{ t('open') }} <ArrowRight class="h-3 w-3" /></p></RouterLink>
          <RouterLink to="/creator" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Hammer class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('creatorStudio') }}</h3><p class="text-xs text-[var(--text-muted)] inline-flex items-center gap-1">{{ t('open') }} <ArrowRight class="h-3 w-3" /></p></RouterLink>
        </div>

        <section v-if="libraryTab === 'all' || libraryTab === 'adventures'" class="space-y-3">
          <div class="flex items-center justify-between"><h2 class="df-display text-base font-bold">{{ t('adventuresLibrary') }} ({{ filteredAdventures.length }})</h2><RouterLink to="/adventures" class="text-xs text-[var(--accent-strong)] hover:underline">{{ t('open') }} →</RouterLink></div>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
            <article v-for="adv in filteredAdventures.slice(0, 6)" :key="String(adv.id || adv.adventure_id)" class="df-glass-panel rounded-2xl p-4 flex flex-col justify-between gap-3">
              <div><strong class="block text-sm font-bold">{{ adv.title || adv.name || adv.id }}</strong><p class="text-xs text-[var(--text-muted)] line-clamp-2 mt-1">{{ adv.description || adv.summary }}</p></div>
              <DfButton size="xs" variant="primary" @click="launchWithAdventure(adv)"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
            </article>
          </div>
        </section>

        <section v-if="libraryTab === 'all' || libraryTab === 'worlds'" class="space-y-3">
          <div class="flex items-center justify-between"><h2 class="df-display text-base font-bold">{{ t('worldsTitle') }} ({{ filteredWorlds.length }})</h2><RouterLink to="/worlds" class="text-xs text-[var(--accent-strong)] hover:underline inline-flex items-center gap-1">{{ t('manageAndEdit') }} →</RouterLink></div>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
            <article v-for="w in filteredWorlds.slice(0, 6)" :key="w.id || w.world_id" class="df-glass-panel rounded-2xl p-4 flex flex-col justify-between gap-2.5">
              <div class="space-y-1">
                <strong class="block text-sm font-bold text-[var(--text-primary)]">{{ w.name || w.world_name || w.id }}</strong>
                <p class="text-xs text-[var(--text-muted)] line-clamp-2">{{ w.description || t('noDescription') }}</p>
              </div>
              <div class="flex items-center justify-between pt-2 border-t border-[var(--border-subtle)]">
                <RouterLink :to="{ name: 'lorebook', query: { world: w.id || w.world_id } }" class="text-[11.5px] font-medium text-[var(--accent-strong)] hover:underline">{{ t('lorebook') }} →</RouterLink>
                <DfButton size="xs" variant="accent-soft" @click="launchWithWorld(w)"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
              </div>
            </article>
          </div>
        </section>

        <section v-if="libraryTab === 'lorebooks'" class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
          <RouterLink v-for="b in lorebooks" :key="b.id" to="/lorebook" class="df-glass-panel rounded-2xl p-4 space-y-1 hover:border-[var(--accent-border)]">
            <strong class="block text-sm font-bold">{{ b.name }}</strong>
            <span class="text-xs text-[var(--text-muted)]">{{ b.id }}</span>
          </RouterLink>
        </section>

        <section v-if="libraryTab === 'modules'" class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
          <RouterLink v-for="mod in filteredModules" :key="String(mod.id || mod.module_id)" :to="{ name: 'module-detail', params: { moduleId: String(mod.id || mod.module_id) } }" class="df-glass-panel rounded-2xl p-4 space-y-1 hover:border-[var(--accent-border)]">
            <strong class="block text-sm font-bold">{{ mod.name || mod.title || mod.id }}</strong>
            <p class="text-xs text-[var(--text-muted)] line-clamp-2">{{ mod.description }}</p>
          </RouterLink>
        </section>
      </template>

      <!-- WORLDS GALLERY WITH FULL CRUD -->
      <div v-else-if="props.mode === 'worlds'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        <article v-for="w in filteredWorlds" :key="w.id || w.world_id" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors">
          <div class="space-y-2">
            <div class="flex items-center gap-2"><Compass class="h-4 w-4 text-[var(--accent-strong)] shrink-0" /><h3 class="df-display text-[17px] font-bold text-[var(--text-primary)]">{{ w.name || w.world_name || w.id }}</h3></div>
            <p class="text-xs text-[var(--text-secondary)] line-clamp-3 leading-relaxed">{{ w.description || t('noDescription') }}</p>
          </div>
          <div class="flex items-center justify-between pt-3 border-t border-[var(--border-subtle)]">
            <div class="flex items-center gap-1">
              <DfButton size="xs" variant="ghost" @click="openWorldModal(w)"><Edit3 class="h-3.5 w-3.5" /></DfButton>
              <DfButton size="xs" variant="ghost" @click="cloneWorld(String(w.id || w.world_id))"><Copy class="h-3.5 w-3.5" /></DfButton>
              <DfButton size="xs" variant="ghost" @click="deleteWorld(String(w.id || w.world_id), String(w.name || w.id))"><Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" /></DfButton>
            </div>
            <div class="flex items-center gap-2">
              <RouterLink :to="{ name: 'lorebook', query: { world: w.id || w.world_id } }" class="text-xs font-semibold text-[var(--accent-strong)] hover:underline">{{ t('lorebook') }} →</RouterLink>
              <DfButton size="xs" variant="accent-soft" @click="launchWithWorld(w)"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
            </div>
          </div>
        </article>
      </div>

      <!-- ADVENTURES DIRECTORY WITH DIRECT LAUNCH + 4-TAB EDITOR -->
      <div v-else-if="props.mode === 'adventures'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        <div v-if="!loading && !filteredAdventures.length" class="col-span-full df-glass-panel rounded-2xl py-16 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</div>
        <article v-for="adv in filteredAdventures" :key="String(adv.id || adv.adventure_id)" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors">
          <div class="space-y-2">
            <div class="flex flex-wrap items-center gap-2">
              <h3 class="df-display text-base font-bold text-[var(--text-primary)]">{{ adv.title || adv.name || adv.id }}</h3>
              <span v-if="adv.required_rule_id" class="px-2 py-0.5 rounded-md bg-[var(--warning-soft)] text-[10.5px] font-medium text-[var(--warning)]">
                {{ t('createAdventureRequiredRule', { rule: String(adv.required_rule_name || adv.required_rule_id) }) }}
              </span>
            </div>
            <p class="text-xs text-[var(--text-secondary)] line-clamp-3">{{ adv.description || adv.summary || t('noDescription') }}</p>
          </div>
          <div class="flex items-center justify-between gap-1.5 pt-3 border-t border-[var(--border-subtle)]">
            <DfButton size="xs" variant="primary" @click="launchWithAdventure(adv)"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
            <div class="flex items-center gap-1">
              <DfButton size="xs" variant="outline" @click="openAdvModal(adv)"><Edit3 class="h-3.5 w-3.5" /></DfButton>
              <DfButton size="xs" variant="outline" :title="t('copyAdventure')" @click="copyAdv(String(adv.id || adv.adventure_id))"><Copy class="h-3.5 w-3.5" /></DfButton>
              <DfButton size="xs" variant="outline" @click="exportAdv(String(adv.id || adv.adventure_id), String(adv.title || adv.name || adv.id))"><Download class="h-3.5 w-3.5" /></DfButton>
              <DfButton size="xs" variant="danger" @click="deleteAdv(String(adv.id || adv.adventure_id), String(adv.title || adv.name || adv.id))"><Trash2 class="h-3.5 w-3.5" /></DfButton>
            </div>
          </div>
        </article>
      </div>

      <!-- RULES & GAMEPLAY MODES DIRECTORY -->
      <template v-else>
        <div v-if="rulesSubTab === 'rules'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          <article v-for="r in filteredRules" :key="r.rule_id" class="df-on-media group relative rounded-2xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-border)] min-h-[188px] p-5 flex flex-col justify-between gap-3">
            <div class="pointer-events-none absolute inset-0 bg-cover bg-center opacity-50 transition-transform duration-500 group-hover:scale-105" :style="{ backgroundImage: `url('${resolveCoverUrl(null, r.rule_id)}')` }" />
            <div class="pointer-events-none absolute inset-0" style="background: linear-gradient(180deg, rgba(10,14,24,0.58) 0%, rgba(10,14,24,0.95) 100%);" />
            <div class="relative z-10 flex items-start justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                <Shield class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
                <strong class="df-display text-base font-bold text-white truncate">{{ resolveRuleTitle(r, locale) }}</strong>
              </div>
              <div class="flex gap-1 shrink-0">
                <button type="button" class="h-7 w-7 rounded-lg bg-black/45 hover:bg-black/70 grid place-items-center text-white cursor-pointer" @click="openRuleModal(r)"><Edit3 class="h-3.5 w-3.5" /></button>
                <button v-if="r.custom" type="button" class="h-7 w-7 rounded-lg bg-black/45 hover:bg-rose-900/70 grid place-items-center text-rose-300 cursor-pointer" @click="deleteRule(r)"><Trash2 class="h-3.5 w-3.5" /></button>
              </div>
            </div>
            <p class="relative z-10 text-xs text-slate-300/90 leading-relaxed line-clamp-3">{{ resolveRuleDescription(r, locale) || t('noDescription') }}</p>
            <div class="relative z-10 flex flex-wrap items-center gap-1.5 pt-1 text-[10.5px]">
              <span v-if="r.gm_title" class="px-2 py-0.5 rounded-full bg-white/12 text-amber-200 border border-white/15">{{ r.gm_title }}</span>
              <span v-if="r.dice || r.mechanics" class="px-2 py-0.5 rounded-full bg-white/12 text-slate-200 border border-white/15 font-mono">{{ r.dice || r.mechanics }}</span>
              <span v-if="r.combat_model" class="px-2 py-0.5 rounded-full bg-white/10 text-slate-300 border border-white/10">{{ r.combat_model }}</span>
              <span v-if="r.ruleset_runtime?.id" class="px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-200 border border-emerald-400/25 font-mono">{{ r.ruleset_runtime.id }}</span>
            </div>
          </article>
        </div>
        <div v-else class="grid grid-cols-1 md:grid-cols-3 gap-4">
          <p v-if="!gameplays.length" class="col-span-full df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
          <article v-for="(gp, i) in gameplays" :key="String(gp.mode_id || gp.id || i)" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-3">
            <div class="space-y-2">
              <div class="flex items-center justify-between gap-2">
                <strong class="df-display text-base font-bold text-[var(--text-primary)]">
                  {{ gp.name || gp.title || (gp.mode_id === 'free' ? t('gameplayModeFreeTitle') : gp.mode_id === 'adventure' ? t('gameplayModeAdventureTitle') : gp.mode_id === 'gal' ? t('gameplayModeGalTitle') : String(gp.mode_id || gp.id || '')) }}
                </strong>
                <span class="px-2 py-0.5 rounded-full text-[10.5px] font-medium" :class="gp.status === 'unavailable' ? 'bg-[var(--warning-soft)] text-[var(--warning)]' : 'bg-[var(--success-soft)] text-[var(--success)]'">
                  {{ gp.source === 'builtin' ? t('gameplaySourceBuiltin') : String(gp.source || t('ready')) }}
                </span>
              </div>
              <p class="text-xs text-[var(--text-secondary)] leading-relaxed">
                {{ gp.description || (gp.mode_id === 'free' ? t('gameplayModeFreeDesc') : gp.mode_id === 'adventure' ? t('gameplayModeAdventureDesc') : gp.mode_id === 'gal' ? t('gameplayModeGalDesc') : t('noDescription')) }}
              </p>
              <div class="flex flex-wrap gap-1.5 text-[10.5px] font-mono text-[var(--text-muted)]">
                <span v-if="gp.mode_id" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)]">{{ gp.mode_id }}</span>
                <span v-if="gp.progression_mode" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)]">{{ gp.progression_mode }}</span>
              </div>
            </div>
            <div class="pt-2 border-t border-[var(--border-subtle)] flex justify-end">
              <DfButton size="xs" variant="accent-soft" @click="router.push({ name: 'create', query: gp.mode_id === 'gal' ? { rule: 'gal' } : gp.mode_id === 'adventure' ? { mode: 'adventure' } : {} })">
                <span>{{ t('startAdventure') }}</span>
              </DfButton>
            </div>
          </article>
        </div>
      </template>
    </DfLoadingState>

    <!-- World Definition Modal -->
    <DfModal :open="worldModalOpen" :title="t('worldsTitle')" width="max-w-lg" @close="worldModalOpen = false">
      <div class="space-y-3 text-xs">
        <div class="space-y-1"><label>{{ t('worldName') }}</label><DfInput v-model="worldDraft.name" /></div>
        <div class="space-y-1"><label>{{ t('description') }}</label><textarea v-model="worldDraft.description" rows="4" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
        <div class="space-y-1"><label>{{ t('worldFieldStarterScene') }}</label><DfInput v-model="worldDraft.starter_scene" /></div>
        <div class="space-y-1"><label>{{ t('worldFieldGmStyle') }}</label><DfInput v-model="worldDraft.gm_style" /></div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="worldModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" :disabled="!worldDraft.name.trim()" @click="saveWorld">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <AdventureVisualModal :open="advModalOpen" :adventure="editingAdventure" @close="advModalOpen = false" @saved="load" />
    <RuleVisualModal :open="ruleModalOpen" :rule="editingRule" :all-rules="rules" @close="ruleModalOpen = false" @saved="load" />
    <AdventureScriptImportModal v-model:open="advScriptImportOpen" @committed="load" />
  </DfPageShell>
</template>
