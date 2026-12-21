<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { BookOpen, CloudDownload, ExternalLink, Package, Palette, Play, Puzzle, RefreshCw, Search, Settings2, Shield, Star, Trash2, Upload, Wrench } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import PluginConfigModal, { type PluginConfigModalState } from './PluginConfigModal.vue'
import PluginHubDetailModal, { type HubDetailPayload } from './PluginHubDetailModal.vue'
import PluginThemesPicker from '@/components/common/PluginThemesPicker.vue'
import TunnelStatusCard from '@/components/common/TunnelStatusCard.vue'
import { extractSecretMeta, type PluginPermissionDetail } from './pluginConfigSchema'
import { configApi, lorebookApi, pluginsApi, systemApi } from '@/api/endpoints'
import { errorMessage, peekApiCache } from '@/api/client'
import type { AiProvider, LorebookCard, MarketplaceItem, PluginInfo } from '@/api/types'
import { renderMarkdown } from '@/lib/markdown'
import { useAppLocale } from '@/lib/i18n'
import { BUILTIN_SKINS, type PluginThemeEntry, useThemeState } from '@/lib/theme'
import { useToastStore } from '@/stores/useToastStore'

const { t, locale } = useAppLocale()
const toast = useToastStore()
const { skin, pluginThemeId, setSkin, setPluginThemesCatalog, clearPluginTheme } = useThemeState()

const cachedPlugins = peekApiCache<{ plugins?: PluginInfo[] }>('/plugins')
const cachedMarket = peekApiCache<{ items?: MarketplaceItem[]; plugins?: MarketplaceItem[] }>('/plugins/marketplace')
const cachedContent = peekApiCache<{ items?: Array<Record<string, unknown>> }>('/plugins/content')
const cachedThemes = peekApiCache<{ themes?: PluginThemeEntry[] }>('/plugins/themes')
const cachedTools = peekApiCache<{ tools?: Array<Record<string, unknown>> }>('/plugins/tools')

const activeTab = ref<'installed' | 'marketplace' | 'content' | 'themes' | 'tools' | 'ui'>('installed')
const installed = ref<PluginInfo[]>(cachedPlugins?.plugins || [])
const market = ref<MarketplaceItem[]>(cachedMarket?.items || cachedMarket?.plugins || [])
const contentItems = ref<Array<Record<string, unknown>>>(cachedContent?.items || [])
const lorebooks = ref<LorebookCard[]>([])
const targetBookId = ref('')
const pluginThemes = ref<PluginThemeEntry[]>(cachedThemes?.themes || [])
const tools = ref<Array<Record<string, unknown>>>(cachedTools?.tools || [])
const uiExtensions = ref<Array<Record<string, unknown>>>([])
const uiDiagnostics = ref<Array<Record<string, unknown>>>([])
const tunnelInfo = ref<Record<string, unknown> | null>(null)
const aiProviders = ref<AiProvider[]>([])

const search = ref('')
const categoryFilter = ref<'all' | 'channel' | 'ruleset' | 'content' | 'tool' | 'theme'>('all')
const loading = ref(!cachedPlugins)
const loaded = ref(Boolean(cachedPlugins))
const loadError = ref('')
const busyId = ref('')
const docsModal = ref<{ title: string; content: string } | null>(null)
const hubDetailModal = ref<HubDetailPayload | null>(null)
const hubDetailLoading = ref(false)
const uninstallTarget = ref<PluginInfo | null>(null)
const uninstallDeleteData = ref(false)

const configModal = ref<PluginConfigModalState | null>(null)

// Local .dfplugin install modal
const localInstallOpen = ref(false)
const localFile = ref<File | null>(null)
const localOverwrite = ref(true)

// Tools runner
const toolArgs = ref<Record<string, string>>({})
const toolResult = ref('')

function pluginTypeCategory(raw?: string): 'channel' | 'ruleset' | 'content' | 'tool' | 'theme' | 'other' {
  const s = String(raw || '').toLowerCase()
  if (s.includes('channel') || s.includes('bridge') || s.includes('adapter')) return 'channel'
  if (s.includes('rule')) return 'ruleset'
  if (s.includes('content') || s.includes('pack') || s.includes('module')) return 'content'
  if (s.includes('theme') || s.includes('skin')) return 'theme'
  if (s.includes('tool')) return 'tool'
  return 'other'
}

function pluginTypeLabel(raw?: string): string {
  const cat = pluginTypeCategory(raw)
  if (cat === 'channel') return t('pluginCatChannel')
  if (cat === 'ruleset') return t('pluginCatRuleset')
  if (cat === 'content') return t('pluginCatContent')
  if (cat === 'theme') return t('pluginCatTheme')
  if (cat === 'tool') return t('pluginCatTool')
  return raw || ''
}

const filteredInstalled = computed(() => {
  const q = search.value.trim().toLowerCase()
  return installed.value.filter(p => {
    if (String(p.plugin_type || '').toLowerCase() === 'content-pack') return false
    if (categoryFilter.value !== 'all' && pluginTypeCategory(p.plugin_type) !== categoryFilter.value) return false
    if (!q) return true
    return `${p.name} ${p.id} ${p.description || ''}`.toLowerCase().includes(q)
  })
})

const filteredMarket = computed(() => {
  const q = search.value.trim().toLowerCase()
  return market.value.filter(p => {
    const rawType = String((p as unknown as Record<string, unknown>).plugin_type || (p as unknown as Record<string, unknown>).category || '').toLowerCase()
    if (rawType === 'content-pack') return false
    if (categoryFilter.value !== 'all' && pluginTypeCategory(rawType) !== categoryFilter.value) return false
    if (!q) return true
    return `${p.name || ''} ${p.id} ${p.description || ''}`.toLowerCase().includes(q)
  })
})

async function loadAll() {
  loading.value = true
  loadError.value = ''
  try {
    const [ins, mkt, cnt, thm, tls, tun, uiRes, lbRes, cfgRes] = await Promise.allSettled([
      pluginsApi.list(), pluginsApi.marketplace(), pluginsApi.content(),
      pluginsApi.themes(), pluginsApi.tools(), systemApi.tunnelStatus(),
      pluginsApi.uiExtensions(), lorebookApi.books(undefined, true), configApi.get(),
    ])
    if (ins.status === 'rejected' && mkt.status === 'rejected' && !loaded.value) {
      loadError.value = errorMessage(ins.reason)
      return
    }
    if (ins.status === 'fulfilled') installed.value = ins.value.plugins || []
    if (mkt.status === 'fulfilled') market.value = mkt.value.items || mkt.value.plugins || []
    if (cnt.status === 'fulfilled') contentItems.value = cnt.value.resources && typeof cnt.value.resources === 'object' ? Object.entries(cnt.value.resources).flatMap(([kind, arr]) => (Array.isArray(arr) ? arr.map(item => ({ kind, ...item })) : [])) : (cnt.value.items || [])
    loaded.value = true
    if (thm.status === 'fulfilled') {
      pluginThemes.value = (thm.value.themes || []) as unknown as PluginThemeEntry[]
      setPluginThemesCatalog(pluginThemes.value)
    }
    if (tls.status === 'fulfilled') tools.value = tls.value.tools || []
    if (tun.status === 'fulfilled') tunnelInfo.value = tun.value
    if (uiRes.status === 'fulfilled') {
      uiExtensions.value = uiRes.value.views || uiRes.value.extensions || []
      uiDiagnostics.value = uiRes.value.diagnostics || []
    }
    if (lbRes.status === 'fulfilled') {
      lorebooks.value = lbRes.value.books || lbRes.value.lorebooks || []
      if (!targetBookId.value && lorebooks.value.length) targetBookId.value = lorebooks.value[0].id
    }
    if (cfgRes.status === 'fulfilled' && Array.isArray(cfgRes.value.ai_providers)) {
      aiProviders.value = cfgRes.value.ai_providers
    }
  } finally {
    loading.value = false
  }
}

async function restartPlugin(p: PluginInfo) {
  busyId.value = p.id
  try { await pluginsApi.restartPlugin(p.id); toast.success(t('settingsSaved')); await loadAll() } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}
async function clearPluginCardCache(p: PluginInfo) {
  busyId.value = p.id
  try { await pluginsApi.clearCardCache(p.id); toast.success(t('settingsSaved')) } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function importAllPluginContent() {
  busyId.value = '__import_all__'
  try {
    await pluginsApi.importAllContent(targetBookId.value ? { target_book_id: targetBookId.value } : {})
    toast.success(t('importSuccess'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function rescanAll() {
  loading.value = true
  try {
    await pluginsApi.rescan()
    await loadAll()
    toast.success(t('rescanPlugins'))
  } catch (err) { toast.error(errorMessage(err)) } finally { loading.value = false }
}

async function openDocs(p: PluginInfo) {
  try {
    const res = await pluginsApi.docs(p.id, locale.value)
    docsModal.value = { title: p.name, content: res.markdown || res.docs || res.content || t('noDescription') }
  } catch (err) { toast.error(errorMessage(err)) }
}

async function openConfig(p: PluginInfo, initialTab: 'config' | 'docs' = 'config') {
  try {
    const detail = await pluginsApi.detail(p.id)
    const cfg = (detail.config && typeof detail.config === 'object' ? detail.config : {}) as Record<string, unknown>
    const rawSchema = (detail.schema && typeof detail.schema === 'object'
      ? detail.schema
      : (detail.config_schema && typeof detail.config_schema === 'object' ? detail.config_schema : null)) as Record<string, unknown> | null
    const { editableValues, secretMeta } = extractSecretMeta(cfg, rawSchema)
    const rawPermDetails = Array.isArray(detail.permission_details) ? detail.permission_details : []
    const permissionDetails: PluginPermissionDetail[] = rawPermDetails
      .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
      .map(item => ({ id: String(item.id || ''), description: String(item.description || item.id || '') }))
      .filter(item => item.id)
    configModal.value = {
      id: p.id,
      name: p.name,
      hasEntrypoint: Boolean(detail.has_entrypoint ?? p.has_entrypoint),
      hasDocs: Boolean(detail.docs || (p as unknown as Record<string, unknown>).docs),
      initialTab,
      schema: rawSchema,
      values: editableValues,
      secretMeta,
      rawJson: JSON.stringify(editableValues, null, 2),
      permissions: Array.isArray(detail.permissions) ? detail.permissions.map(String) : (Array.isArray(p.permissions) ? p.permissions : []),
      permissionDetails,
      aiProviders: aiProviders.value,
    }
  } catch (err) { toast.error(errorMessage(err)) }
}

async function updatePlugin(p: PluginInfo) {
  busyId.value = p.id
  try { await pluginsApi.updatePlugin(p.id); toast.success(t('settingsSaved')); await loadAll() } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function submitLocalInstall() {
  if (!localFile.value) return
  busyId.value = 'local'
  try {
    const form = new FormData()
    form.append('file', localFile.value)
    form.append('overwrite', localOverwrite.value ? 'true' : 'false')
    await pluginsApi.installLocal(form)
    localInstallOpen.value = false
    localFile.value = null
    toast.success(t('installed'))
    await loadAll()
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function openHubDetail(item: MarketplaceItem) {
  hubDetailModal.value = { ...(item as unknown as HubDetailPayload) }
  hubDetailLoading.value = true
  try {
    const [detail, readme, ratings] = await Promise.allSettled([
      pluginsApi.hubDetail(item.id),
      pluginsApi.hubReadme(item.id),
      pluginsApi.hubRatings(item.id),
    ])
    const detailData = detail.status === 'fulfilled' ? { ...detail.value } : {}
    // Hub detail returns `readme` as a metadata object ({ available, status, ... }); never let it overwrite markdown text.
    if (detailData.readme && typeof detailData.readme !== 'string') delete detailData.readme
    const readmeVal = readme.status === 'fulfilled' ? readme.value : null
    const readmeText = typeof readmeVal?.markdown === 'string' && readmeVal.markdown.trim()
      ? readmeVal.markdown
      : typeof readmeVal?.readme === 'string' && readmeVal.readme.trim()
        ? readmeVal.readme
        : typeof readmeVal?.content === 'string' && readmeVal.content.trim()
          ? readmeVal.content
          : ''
    const ratingsData = ratings.status === 'fulfilled' ? ratings.value : {}
    const ownRatingRaw = (ratingsData.own_rating as Record<string, unknown> | undefined)?.stars ?? ratingsData.user_rating ?? detailData.own_rating ?? null
    hubDetailModal.value = {
      ...(item as unknown as HubDetailPayload),
      ...(detailData as Partial<HubDetailPayload>),
      readme: readmeText || (typeof item.description === 'string' ? item.description : ''),
      own_rating: ownRatingRaw === null || ownRatingRaw === undefined ? null : Number(ownRatingRaw),
      rating_summary: (ratingsData.summary || ratingsData.rating_summary || detailData.rating_summary) as HubDetailPayload['rating_summary'],
    }
  } finally {
    hubDetailLoading.value = false
  }
}

async function rateHubItem(id: string, rating: number | null) {
  busyId.value = `rate:${id}`
  try {
    if (rating === null) {
      await pluginsApi.deletePluginRating(id)
      if (hubDetailModal.value?.id === id) hubDetailModal.value = { ...hubDetailModal.value, own_rating: null }
      toast.success(t('hubClearRating'))
    } else {
      const res = await pluginsApi.ratePlugin(id, rating)
      if (hubDetailModal.value?.id === id) {
        hubDetailModal.value = {
          ...hubDetailModal.value,
          own_rating: rating,
          ...(res.summary ? { rating_summary: res.summary as HubDetailPayload['rating_summary'] } : {}),
        }
      }
      toast.success(`★ ${rating}`)
    }
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function likeHubItem(id: string, nextLiked: boolean) {
  busyId.value = `like:${id}`
  try {
    const res = await pluginsApi.likePlugin(id, nextLiked)
    if (hubDetailModal.value?.id === id) {
      hubDetailModal.value = {
        ...hubDetailModal.value,
        liked: res.liked ?? nextLiked,
        stats: {
          ...(hubDetailModal.value.stats || {}),
          likes: res.likes_count ?? Math.max(0, (hubDetailModal.value.stats?.likes || 0) + (nextLiked ? 1 : -1)),
        },
      }
    }
    toast.success(nextLiked ? t('likedSuccess') : t('hubUnlike'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function importPluginContentItem(item: Record<string, unknown>) {
  busyId.value = String(item.id || item.name)
  try {
    await pluginsApi.importContent({
      kind: item.kind || 'lore',
      id: item.id || item.name,
      plugin_id: item.plugin_id,
      ...(targetBookId.value ? { target_book_id: targetBookId.value } : {}),
    })
    toast.success(t('importSuccess'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function runPluginTool(tool: Record<string, unknown>) {
  const pid = String(tool.plugin_id || '')
  const name = String(tool.name || tool.tool_name || '')
  if (!pid || !name) return
  const key = `${pid}:${name}`
  busyId.value = key
  try {
    const raw = toolArgs.value[key]?.trim()
    const args = raw ? (JSON.parse(raw) as Record<string, unknown>) : {}
    const res = await pluginsApi.runTool(pid, name, args)
    toolResult.value = JSON.stringify(res, null, 2)
    toast.success(name)
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function refreshTunnelStatus() {
  busyId.value = 'tunnel'
  try {
    tunnelInfo.value = await systemApi.tunnelStatus()
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function togglePlugin(p: PluginInfo, next: boolean) {
  busyId.value = p.id
  try {
    await pluginsApi.toggleRunning(p.id, next)
    await loadAll()
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function installItem(item: { id: string; installed?: boolean }) {
  busyId.value = item.id
  try {
    await pluginsApi.installMarket(item.id, Boolean(item.installed))
    toast.success(t('installed'))
    if (hubDetailModal.value?.id === item.id) {
      hubDetailModal.value = { ...hubDetailModal.value, installed: true, has_update: false }
    }
    await loadAll()
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

function openUninstallModal(p: PluginInfo) {
  uninstallTarget.value = p
  uninstallDeleteData.value = false
}

async function confirmUninstallPlugin() {
  const p = uninstallTarget.value
  if (!p) return
  busyId.value = p.id
  try {
    await pluginsApi.uninstall(p.id, uninstallDeleteData.value)
    const ownedTheme = pluginThemes.value.find(th => String(th.plugin_id || '') === p.id)
    if (ownedTheme && pluginThemeId.value === String(ownedTheme.id || '')) {
      clearPluginTheme()
    }
    uninstallTarget.value = null
    toast.success(t('deleted'))
    await loadAll()
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

onMounted(loadAll)
</script>

<template>
  <DfPageShell eyebrow="EXTENSIONS & PLUGINS" :title="t('settingsSectionPlugins')" :subtitle="t('pluginsLead')">
    <template #actions>
      <DfButton size="sm" variant="outline" @click="localInstallOpen = true"><Upload class="h-4 w-4" /><span>{{ t('pluginInstallLocal') }}</span></DfButton>
      <RouterLink to="/settings?section=network">
        <DfButton size="sm" variant="outline"><span>{{ t('pluginMirrorSettingsLink') }}</span><ExternalLink class="h-3.5 w-3.5" /></DfButton>
      </RouterLink>
      <DfButton size="sm" variant="outline" :loading="loading" @click="rescanAll"><Wrench class="h-4 w-4" /><span>{{ t('rescanPlugins') }}</span></DfButton>
      <DfButton size="sm" :loading="loading" @click="loadAll"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
    </template>

    <!-- Dedicated Content Packs Boundary Notice -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
      <span class="text-[var(--text-secondary)] inline-flex items-center gap-2">
        <Package class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
        <span>{{ t('pluginContentPackBoundary') }}</span>
      </span>
      <RouterLink to="/modules" class="font-semibold text-[var(--accent-strong)] hover:underline inline-flex items-center gap-1">
        <span>{{ t('openModulesCenter') }}</span>
        <ExternalLink class="h-3 w-3" />
      </RouterLink>
    </div>

    <!-- 5 Segmented Tabs + Search -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="inline-flex flex-wrap items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1">
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'installed' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'installed'">{{ t('pluginsInstalledTab') }} ({{ installed.length }})</button>
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'marketplace' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'marketplace'">{{ t('pluginMarketplaceTab') }} ({{ market.length }})</button>
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'content' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'content'">{{ t('pluginContentTab') }} ({{ contentItems.length }})</button>
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'themes' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'themes'">{{ t('pluginThemesTab') }}</button>
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'tools' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'tools'">{{ t('pluginToolsTab') }} ({{ tools.length }})</button>
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'ui' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'ui'">{{ t('pluginUiTab') }} ({{ uiExtensions.length }})</button>
      </div>

      <div class="relative w-full sm:w-64">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
        <input v-model="search" type="search" :placeholder="t('pluginSearchPlaceholder')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
      </div>
    </div>

    <DfLoadingState :loading="loading" :loaded="loaded" :error="loadError" variant="cards" :count="6" @retry="loadAll">

      <!-- Category Filter Pills for Installed & Marketplace -->
      <div v-if="activeTab === 'installed' || activeTab === 'marketplace'" class="flex flex-wrap items-center gap-1.5">
        <button
          v-for="cat in ([
            { id: 'all', label: t('pluginCatAll') },
            { id: 'channel', label: t('pluginCatChannel') },
            { id: 'ruleset', label: t('pluginCatRuleset') },
            { id: 'content', label: t('pluginCatContent') },
            { id: 'tool', label: t('pluginCatTool') },
            { id: 'theme', label: t('pluginCatTheme') },
          ] as const)"
          :key="cat.id"
          type="button"
          class="h-7 px-3 rounded-lg border text-xs transition-colors cursor-pointer"
          :class="categoryFilter === cat.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="categoryFilter = cat.id"
        >
          {{ cat.label }}
        </button>
      </div>

      <!-- TAB 1: Installed -->
      <div v-if="activeTab === 'installed'" class="space-y-2.5">
        <p v-if="!filteredInstalled.length" class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-1)] py-12 text-center text-xs text-[var(--text-muted)]">{{ t('noPluginsAvailable') }}</p>
        <article v-for="p in filteredInstalled" :key="p.id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 py-3.5 flex flex-wrap sm:flex-nowrap items-center justify-between gap-4">
          <div class="flex items-start gap-3 min-w-0">
            <span class="h-9 w-9 rounded-lg bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] grid place-items-center text-[var(--accent-strong)] shrink-0"><Puzzle class="h-4 w-4" /></span>
            <div class="min-w-0">
              <div class="flex items-center gap-2 flex-wrap">
                <strong class="text-[14px] font-semibold text-[var(--text-primary)]">{{ p.name }}</strong>
                <span v-if="p.version" class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">v{{ p.version }}</span>
                <span v-if="p.plugin_type" class="text-[11px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)]">{{ pluginTypeLabel(p.plugin_type) }}</span>
              </div>
              <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ p.description || p.id }}</p>
              <div v-if="p.permissions?.length" class="flex flex-wrap gap-1 mt-1.5">
                <span v-for="perm in p.permissions" :key="perm" class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10px] font-mono text-[var(--text-muted)]">
                  <Shield class="h-2.5 w-2.5" />{{ perm }}
                </span>
              </div>
            </div>
          </div>
          <div class="flex flex-wrap items-center gap-1.5 shrink-0">
            <DfButton v-if="p.id.includes('napcat')" size="xs" variant="outline" :loading="busyId === p.id" @click="clearPluginCardCache(p)">{{ t('pluginClearCardCache') }}</DfButton>
            <DfButton size="xs" variant="outline" @click="openDocs(p)"><BookOpen class="h-3.5 w-3.5" /><span>{{ t('pluginDocs') }}</span></DfButton>
            <DfButton size="xs" variant="outline" @click="openConfig(p)"><Settings2 class="h-3.5 w-3.5" /><span>{{ t('pluginConfig') }}</span></DfButton>
            <DfButton v-if="p.has_entrypoint && p.running" size="xs" variant="outline" :loading="busyId === p.id" @click="restartPlugin(p)"><RefreshCw class="h-3.5 w-3.5" /><span>{{ t('pluginRestart') }}</span></DfButton>
            <DfButton size="xs" variant="outline" :loading="busyId === p.id" @click="updatePlugin(p)"><CloudDownload class="h-3.5 w-3.5" /></DfButton>
            <DfSwitch v-if="p.has_entrypoint" :model-value="Boolean(p.running)" :disabled="busyId === p.id" @update:model-value="togglePlugin(p, $event)" />
            <DfButton size="xs" variant="danger" :loading="busyId === p.id" @click="openUninstallModal(p)"><Trash2 class="h-3.5 w-3.5" /></DfButton>
          </div>
        </article>
      </div>

      <!-- TAB 2: Marketplace -->
      <div v-else-if="activeTab === 'marketplace'" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        <article v-for="item in filteredMarket" :key="item.id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 flex flex-col justify-between gap-3.5 hover:border-[var(--accent-border)] transition-colors cursor-pointer" @click="openHubDetail(item)">
          <div class="space-y-2">
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0">
                <h3 class="text-[14px] font-semibold text-[var(--text-primary)] truncate">{{ item.name || item.id }}</h3>
                <p class="text-[11.5px] text-[var(--text-muted)] truncate">{{ item.id }} · {{ item.version || '-' }}</p>
              </div>
              <span v-if="item.stars || item.stats?.rating_average" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[11px] text-[var(--accent-strong)] shrink-0">
                <Star class="h-3 w-3" />{{ item.stars || item.stats?.rating_average }}
              </span>
            </div>
            <p class="text-xs text-[var(--text-secondary)] line-clamp-3 leading-relaxed">{{ item.description || t('noDescription') }}</p>
          </div>
          <div class="flex items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]" @click.stop>
            <DfButton size="xs" :variant="item.installed ? 'outline' : 'primary'" :disabled="item.installed" :loading="busyId === item.id" class="flex-1" @click="installItem(item)">
              <CloudDownload class="h-3.5 w-3.5" /><span>{{ item.installed ? t('installed') : t('install') }}</span>
            </DfButton>
            <DfButton size="xs" variant="outline" @click="openHubDetail(item)">{{ t('open') }}</DfButton>
          </div>
        </article>
      </div>

      <!-- TAB 3: Plugin Content with Target Lorebook & Import All -->
      <div v-else-if="activeTab === 'content'" class="space-y-3.5">
        <div v-if="contentItems.length" class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 text-xs">
          <div class="flex items-center gap-2">
            <span class="text-[var(--text-secondary)]">{{ t('pluginTargetBook') }}:</span>
            <div class="w-52">
              <DfSelect v-model="targetBookId" size="xs">
                <option value="">{{ t('optional') }}</option>
                <option v-for="b in lorebooks" :key="b.id" :value="b.id">{{ b.name }}</option>
              </DfSelect>
            </div>
          </div>
          <DfButton size="xs" variant="primary" :loading="busyId === '__import_all__'" @click="importAllPluginContent">
            <CloudDownload class="h-3.5 w-3.5" /><span>{{ t('pluginImportAll') }}</span>
          </DfButton>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
          <p v-if="!contentItems.length" class="col-span-full df-glass-panel rounded-2xl py-12 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
          <article v-for="(item, idx) in contentItems" :key="idx" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 flex flex-col justify-between gap-3">
            <div class="space-y-1">
              <div class="flex items-center gap-2"><Package class="h-4 w-4 text-[var(--accent-strong)]" /><strong class="text-sm text-[var(--text-primary)] truncate">{{ item.name || item.title || item.id }}</strong></div>
              <p class="text-xs text-[var(--text-muted)] line-clamp-2">{{ item.description || item.kind || '' }}</p>
            </div>
            <DfButton size="xs" variant="primary" :loading="busyId === String(item.id || item.name)" @click="importPluginContentItem(item)">{{ t('import') }}</DfButton>
          </article>
        </div>
      </div>

      <!-- TAB 4: Themes & Skins -->
      <div v-else-if="activeTab === 'themes'" class="space-y-4">
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
          <button
            v-for="s in BUILTIN_SKINS"
            :key="s.id"
            type="button"
            class="rounded-2xl border p-4 text-left space-y-2 transition-all cursor-pointer"
            :class="skin === s.id ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/45 ring-2 ring-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)]'"
            @click="setSkin(s.id)"
          >
            <div class="flex items-center justify-between">
              <strong class="text-sm font-bold text-[var(--text-primary)] inline-flex items-center gap-1.5"><Palette class="h-4 w-4 text-[var(--accent-strong)]" />{{ t(s.nameKey) }}</strong>
              <span class="flex gap-1">
                <span v-for="(sw, i) in s.swatches" :key="i" class="h-3.5 w-3.5 rounded-full border border-white/20" :style="{ backgroundColor: sw }" />
              </span>
            </div>
            <p class="text-xs text-[var(--text-muted)]">{{ t(s.descKey) }}</p>
          </button>
        </div>
        <PluginThemesPicker :themes="pluginThemes" variant="cards" />
      </div>

      <!-- TAB 5: Plugin Tools + Tunnel Status Card -->
      <div v-else-if="activeTab === 'tools'" class="space-y-4">
        <TunnelStatusCard :tunnel-info="tunnelInfo" :loading="busyId === 'tunnel'" surface="glass" @refresh="refreshTunnelStatus" />

        <p v-if="!tools.length" class="df-glass-panel rounded-2xl py-12 text-center text-xs text-[var(--text-muted)]">{{ t('pluginNoToolsHint') }}</p>
        <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <article v-for="(tool, idx) in tools" :key="idx" class="df-glass-panel rounded-2xl p-4 space-y-2.5">
            <div class="flex items-start justify-between gap-3">
              <div class="min-w-0">
                <strong class="block text-sm font-semibold text-[var(--text-primary)] truncate">{{ tool.name || tool.tool_name }}</strong>
                <p class="text-xs text-[var(--text-muted)]">{{ tool.description || tool.plugin_id }}</p>
              </div>
              <DfButton size="xs" variant="primary" :loading="busyId === `${tool.plugin_id}:${tool.name || tool.tool_name}`" @click="runPluginTool(tool)">
                <Play class="h-3.5 w-3.5" /><span>{{ t('pluginRunTool') }}</span>
              </DfButton>
            </div>
            <DfInput v-model="toolArgs[`${tool.plugin_id}:${tool.name || tool.tool_name}`]" :placeholder="t('pluginJsonArgsPlaceholder')" />
          </article>
        </div>
        <pre v-if="toolResult" class="df-glass-panel rounded-2xl p-4 text-xs font-mono text-[var(--text-secondary)] overflow-x-auto">{{ toolResult }}</pre>
      </div>

      <!-- TAB 6: Plugin UI Extensions & Diagnostics -->
      <div v-else class="space-y-4">
        <p v-if="!uiExtensions.length && !uiDiagnostics.length" class="df-glass-panel rounded-2xl py-12 text-center text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-if="uiExtensions.length" class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <article v-for="(ext, idx) in uiExtensions" :key="idx" class="df-glass-panel rounded-2xl p-4 space-y-1.5 text-xs">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-sm font-semibold text-[var(--text-primary)]">{{ ext.title || ext.name || ext.id }}</strong>
              <span class="px-2 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-mono text-[10.5px]">{{ ext.slot || ext.plugin_id }}</span>
            </div>
            <p class="text-[var(--text-muted)]">{{ ext.description || ext.url || ext.component || '' }}</p>
          </article>
        </div>
        <div v-if="uiDiagnostics.length" class="rounded-2xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-4 space-y-1.5 text-xs">
          <strong class="text-[var(--warning)]">{{ t('modWarningsTitle') }} ({{ uiDiagnostics.length }})</strong>
          <pre class="font-mono text-[11px] text-[var(--text-secondary)] overflow-auto max-h-44">{{ JSON.stringify(uiDiagnostics, null, 2) }}</pre>
        </div>
      </div>
    </DfLoadingState>

    <!-- Docs Modal -->
    <DfModal :open="Boolean(docsModal)" :title="docsModal?.title || ''" width="max-w-2xl" @close="docsModal = null">
      <div class="df-prose text-sm" v-html="renderMarkdown(docsModal?.content || '')" />
    </DfModal>

    <!-- Hub Detail Modal (Stats, Star Rating, Like, Security, README) -->
    <PluginHubDetailModal
      :item="hubDetailModal"
      :loading="hubDetailLoading"
      :busy="busyId"
      :plugin-type-label="pluginTypeLabel"
      @close="hubDetailModal = null"
      @install="installItem"
      @rate="rateHubItem"
      @toggle-like="likeHubItem"
    />

    <!-- Uninstall Plugin Confirmation Modal with delete_data option -->
    <DfModal :open="Boolean(uninstallTarget)" :title="t('uninstallPlugin')" width="max-w-md" @close="uninstallTarget = null">
      <div v-if="uninstallTarget" class="space-y-3 text-xs">
        <p class="text-[var(--text-primary)]">
          {{ t('confirmUninstallPlugin', { name: uninstallTarget.name || uninstallTarget.id }) }}
        </p>
        <p class="font-mono text-[11px] text-[var(--text-muted)]">{{ uninstallTarget.id }}</p>
        <label class="flex items-start gap-2 rounded-lg border border-[var(--danger)]/35 bg-[var(--danger-soft)]/60 p-2.5 cursor-pointer">
          <input v-model="uninstallDeleteData" type="checkbox" class="mt-0.5 accent-[var(--danger)]" />
          <span class="text-[var(--text-primary)] leading-relaxed">{{ t('pluginUninstallDeleteData') }}</span>
        </label>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="uninstallTarget = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="danger" :loading="Boolean(uninstallTarget && busyId === uninstallTarget.id)" @click="confirmUninstallPlugin">
          <Trash2 class="h-3.5 w-3.5" /><span>{{ t('uninstallPlugin') }}</span>
        </DfButton>
      </template>
    </DfModal>

    <!-- Schema-driven + JSON Config Modal -->
    <PluginConfigModal :config="configModal" @close="configModal = null" @saved="loadAll" />

    <!-- Local Plugin Package Installer Modal -->
    <DfModal :open="localInstallOpen" :title="t('pluginInstallLocal')" width="max-w-md" @close="localInstallOpen = false">
      <div class="space-y-3 text-xs">
        <DfFilePicker v-model:file="localFile" accept=".dfplugin,.zip" />
        <label class="inline-flex items-center gap-2 cursor-pointer">
          <input v-model="localOverwrite" type="checkbox" class="accent-[var(--accent)]" />
          <span>{{ t('pluginOverwriteExisting') }}</span>
        </label>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="localInstallOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="busyId === 'local'" :disabled="!localFile" @click="submitLocalInstall">{{ t('install') }}</DfButton>
      </template>
    </DfModal>
  </DfPageShell>
</template>
