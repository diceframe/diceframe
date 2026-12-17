<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { BookOpen, CloudDownload, ExternalLink, Globe, Heart, Package, Palette, Play, Puzzle, RefreshCw, Search, Settings2, Shield, Star, Trash2, Upload, Wrench } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { lorebookApi, pluginsApi, systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { LorebookCard, MarketplaceItem, PluginInfo } from '@/api/types'
import { renderMarkdown } from '@/lib/markdown'
import { useAppLocale } from '@/lib/i18n'
import { BUILTIN_SKINS, useThemeState } from '@/lib/theme'
import { useToastStore } from '@/stores/useToastStore'

const { t } = useAppLocale()
const toast = useToastStore()
const { skin, setSkin } = useThemeState()

const activeTab = ref<'installed' | 'marketplace' | 'content' | 'themes' | 'tools' | 'ui'>('installed')
const installed = ref<PluginInfo[]>([])
const market = ref<MarketplaceItem[]>([])
const contentItems = ref<Array<Record<string, unknown>>>([])
const lorebooks = ref<LorebookCard[]>([])
const targetBookId = ref('')
const pluginThemes = ref<Array<Record<string, unknown>>>([])
const tools = ref<Array<Record<string, unknown>>>([])
const uiExtensions = ref<Array<Record<string, unknown>>>([])
const uiDiagnostics = ref<Array<Record<string, unknown>>>([])
const tunnelInfo = ref<Record<string, unknown> | null>(null)
const napcatGuideOpen = ref(false)

const search = ref('')
const categoryFilter = ref<'all' | 'channel' | 'ruleset' | 'content' | 'tool' | 'theme'>('all')
const loading = ref(false)
const busyId = ref('')
const docsModal = ref<{ title: string; content: string } | null>(null)
const hubDetailModal = ref<Record<string, unknown> | null>(null)

// Schema-driven + JSON Config Modal
const configModal = ref<{
  id: string
  name: string
  schemaFields: Array<{ key: string; label: string; type: string; options?: string[]; sensitive?: boolean }>
  values: Record<string, unknown>
  rawJson: string
  rawMode: boolean
  permissions: string[]
} | null>(null)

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
  try {
    const [ins, mkt, cnt, thm, tls, tun, uiRes, lbRes] = await Promise.allSettled([
      pluginsApi.list(),
      pluginsApi.marketplace(),
      pluginsApi.content(),
      pluginsApi.themes(),
      pluginsApi.tools(),
      systemApi.tunnelStatus(),
      pluginsApi.uiExtensions(),
      lorebookApi.books(undefined, true),
    ])
    if (ins.status === 'fulfilled') installed.value = ins.value.plugins || []
    if (mkt.status === 'fulfilled') market.value = mkt.value.items || mkt.value.plugins || []
    if (cnt.status === 'fulfilled') contentItems.value = cnt.value.items || []
    if (thm.status === 'fulfilled') pluginThemes.value = thm.value.themes || []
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
    const res = await pluginsApi.docs(p.id)
    docsModal.value = { title: p.name, content: res.markdown || res.docs || res.content || t('noDescription') }
  } catch (err) { toast.error(errorMessage(err)) }
}

async function openConfig(p: PluginInfo) {
  try {
    const detail = await pluginsApi.detail(p.id)
    const cfg = (detail.config && typeof detail.config === 'object' ? detail.config : {}) as Record<string, unknown>
    const schemaObj = (detail.config_schema && typeof detail.config_schema === 'object' ? detail.config_schema : null) as Record<string, unknown> | null
    const propsObj = (schemaObj?.properties && typeof schemaObj.properties === 'object' ? schemaObj.properties : {}) as Record<string, Record<string, unknown>>
    const schemaFields = Object.entries(propsObj).map(([key, def]) => ({
      key,
      label: String(def.title || def.label || key),
      type: String(def.type || 'string'),
      options: Array.isArray(def.enum) ? def.enum.map(String) : undefined,
      sensitive: Boolean(def.sensitive || def.format === 'password'),
    }))
    configModal.value = {
      id: p.id,
      name: p.name,
      schemaFields,
      values: { ...cfg },
      rawJson: JSON.stringify(cfg, null, 2),
      rawMode: schemaFields.length === 0,
      permissions: Array.isArray(p.permissions) ? p.permissions : [],
    }
  } catch (err) { toast.error(errorMessage(err)) }
}

const configSaving = ref(false)
function toggleConfigRawMode() {
  if (!configModal.value) return
  if (!configModal.value.rawMode) {
    configModal.value.rawJson = JSON.stringify(configModal.value.values, null, 2); configModal.value.rawMode = true
  } else {
    try {
      const parsed = JSON.parse(configModal.value.rawJson || '{}')
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) configModal.value.values = parsed as Record<string, unknown>
      configModal.value.rawMode = false
    } catch (err) { toast.error(errorMessage(err)) }
  }
}
async function saveConfig() {
  if (!configModal.value || configSaving.value) return
  configSaving.value = true
  try {
    let payload: Record<string, unknown>
    if (configModal.value.rawMode) payload = JSON.parse(configModal.value.rawJson || '{}') as Record<string, unknown>
    else {
      payload = { ...configModal.value.values }
      for (const f of configModal.value.schemaFields) {
        const v = payload[f.key]
        if ((f.type === 'number' || f.type === 'integer') && typeof v === 'string' && v.trim() !== '') {
          const n = Number(v); if (Number.isFinite(n)) payload[f.key] = f.type === 'integer' ? Math.trunc(n) : n
        } else if ((f.type === 'array' || f.type === 'object') && typeof v === 'string' && v.trim()) payload[f.key] = JSON.parse(v)
      }
    }
    await pluginsApi.updateConfig(configModal.value.id, payload); configModal.value = null; toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { configSaving.value = false }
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
  try {
    const [detail, readme] = await Promise.allSettled([
      pluginsApi.hubDetail(item.id),
      pluginsApi.hubReadme(item.id),
    ])
    hubDetailModal.value = {
      ...item,
      ...(detail.status === 'fulfilled' ? detail.value : {}),
      ...(readme.status === 'fulfilled' && (readme.value.readme || readme.value.content)
        ? { readme: readme.value.readme || readme.value.content }
        : {}),
    }
  } catch {
    hubDetailModal.value = { ...item }
  }
}

async function rateHubItem(id: string, rating: number) {
  try {
    await pluginsApi.ratePlugin(id, rating)
    toast.success(`★ ${rating}`)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function likeHubItem(id: string) {
  try {
    await pluginsApi.likePlugin(id)
    toast.success(t('likedSuccess'))
  } catch (err) { toast.error(errorMessage(err)) }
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

async function toggleTunnel(publish: boolean) {
  busyId.value = 'tunnel'
  try {
    tunnelInfo.value = publish ? await systemApi.tunnelPublish() : await systemApi.tunnelRelease()
    toast.success(publish ? t('tunnelPublish') : t('tunnelRelease'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function togglePlugin(p: PluginInfo, next: boolean) {
  busyId.value = p.id
  try {
    await pluginsApi.toggleRunning(p.id, next)
    await loadAll()
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function installItem(item: MarketplaceItem) {
  busyId.value = item.id
  try {
    await pluginsApi.installMarket(item.id)
    toast.success(t('installed'))
    await loadAll()
  } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
}

async function uninstallPlugin(p: PluginInfo) {
  const ok = await toast.confirm({ title: t('uninstallPlugin'), content: `${p.name} (${p.id})`, danger: true })
  if (!ok) return
  busyId.value = p.id
  try {
    await pluginsApi.uninstall(p.id)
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
          <DfButton v-if="p.id.includes('napcat')" size="xs" variant="accent-soft" @click="napcatGuideOpen = true">{{ t('pluginNapcatGuideTitle') }}</DfButton>
          <DfButton v-if="p.id.includes('napcat')" size="xs" variant="outline" :loading="busyId === p.id" @click="clearPluginCardCache(p)">{{ t('pluginClearCardCache') }}</DfButton>
          <DfButton size="xs" variant="outline" @click="openDocs(p)"><BookOpen class="h-3.5 w-3.5" /><span>{{ t('pluginDocs') }}</span></DfButton>
          <DfButton size="xs" variant="outline" @click="openConfig(p)"><Settings2 class="h-3.5 w-3.5" /><span>{{ t('pluginConfig') }}</span></DfButton>
          <DfButton v-if="p.has_entrypoint && p.running" size="xs" variant="outline" :loading="busyId === p.id" @click="restartPlugin(p)"><RefreshCw class="h-3.5 w-3.5" /><span>{{ t('pluginRestart') }}</span></DfButton>
          <DfButton size="xs" variant="outline" :loading="busyId === p.id" @click="updatePlugin(p)"><CloudDownload class="h-3.5 w-3.5" /></DfButton>
          <DfSwitch v-if="p.has_entrypoint" :model-value="Boolean(p.running)" :disabled="busyId === p.id" @update:model-value="togglePlugin(p, $event)" />
          <DfButton size="xs" variant="danger" :loading="busyId === p.id" @click="uninstallPlugin(p)"><Trash2 class="h-3.5 w-3.5" /></DfButton>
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
      <div v-if="pluginThemes.length" class="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <article v-for="(th, idx) in pluginThemes" :key="idx" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 text-xs">
          <strong class="block text-[var(--text-primary)]">{{ th.name || th.id }}</strong>
          <span class="text-[var(--text-muted)]">{{ th.description || th.plugin_id }}</span>
        </article>
      </div>
    </div>

    <!-- TAB 5: Plugin Tools + Tunnel Card -->
    <div v-else-if="activeTab === 'tools'" class="space-y-4">
      <section class="df-glass-panel rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div class="space-y-0.5">
          <strong class="text-sm font-semibold inline-flex items-center gap-2"><Globe class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('tunnelTitle') }}</strong>
          <p class="text-xs font-mono text-[var(--accent-strong)]">{{ tunnelInfo?.public_url || tunnelInfo?.url || t('pluginOffline') }}</p>
        </div>
        <div class="flex gap-2">
          <DfButton size="xs" variant="primary" :loading="busyId === 'tunnel'" @click="toggleTunnel(true)">{{ t('tunnelPublish') }}</DfButton>
          <DfButton size="xs" variant="outline" :loading="busyId === 'tunnel'" @click="toggleTunnel(false)">{{ t('tunnelRelease') }}</DfButton>
        </div>
      </section>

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

    <!-- NapCat / QQ Channel Quick Command Reference Modal -->
    <DfModal :open="napcatGuideOpen" :title="t('pluginNapcatGuideTitle')" width="max-w-lg" @close="napcatGuideOpen = false">
      <div class="space-y-2 text-xs text-[var(--text-secondary)] font-mono">
        <p>/start · /join · /action · /roll · /status · /party · /scene · /pause · /resume · /bind</p>
        <p class="font-sans text-[var(--text-muted)] leading-relaxed">{{ t('botApiHelp') }}</p>
      </div>
    </DfModal>

    <!-- Docs Modal -->
    <DfModal :open="Boolean(docsModal)" :title="docsModal?.title || ''" width="max-w-2xl" @close="docsModal = null">
      <div class="df-prose text-sm" v-html="renderMarkdown(docsModal?.content || '')" />
    </DfModal>

    <!-- Hub Detail Modal (Stats, Star Rating, Like, README) -->
    <DfModal :open="Boolean(hubDetailModal)" :title="String(hubDetailModal?.name || hubDetailModal?.id || '')" width="max-w-2xl" @close="hubDetailModal = null">
      <div v-if="hubDetailModal" class="space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span class="font-mono text-[var(--text-muted)]">{{ hubDetailModal.id }} · v{{ hubDetailModal.version || '-' }} · {{ hubDetailModal.author || '' }}</span>
          <div class="flex items-center gap-1.5">
            <button v-for="n in 5" :key="n" type="button" class="text-[var(--accent-strong)] hover:scale-110 cursor-pointer" @click="rateHubItem(String(hubDetailModal.id), n)">
              <Star class="h-4 w-4" />
            </button>
            <DfButton size="xs" variant="outline" @click="likeHubItem(String(hubDetailModal.id))"><Heart class="h-3.5 w-3.5 text-[var(--danger)]" /></DfButton>
          </div>
        </div>
        <div class="df-prose text-xs max-h-[50vh] overflow-y-auto" v-html="renderMarkdown(String(hubDetailModal.readme || hubDetailModal.description || t('noDescription')))" />
      </div>
    </DfModal>

    <!-- Schema-driven + JSON Config Modal -->
    <DfModal :open="Boolean(configModal)" :title="`${configModal?.name || ''} · ${t('pluginConfig')}`" width="max-w-lg" @close="configModal = null">
      <div v-if="configModal" class="space-y-3 text-xs">
        <div class="flex justify-end">
          <button type="button" class="text-[11px] text-[var(--accent-strong)] underline cursor-pointer" @click="toggleConfigRawMode">
            {{ configModal.rawMode ? t('pluginFormView') : t('pluginJsonView') }}
          </button>
        </div>
        <template v-if="!configModal.rawMode && configModal.schemaFields.length">
          <div v-for="f in configModal.schemaFields" :key="f.key" class="space-y-1">
            <div v-if="f.type === 'boolean'" class="flex items-center justify-between">
              <label>{{ f.label }}</label>
              <DfSwitch :model-value="Boolean(configModal.values[f.key])" @update:model-value="configModal.values[f.key] = $event" />
            </div>
            <template v-else-if="f.options?.length">
              <label>{{ f.label }}</label>
              <select v-model="configModal.values[f.key]" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2">
                <option v-for="opt in f.options" :key="opt" :value="opt">{{ opt }}</option>
              </select>
            </template>
            <template v-else>
              <label>{{ f.label }}</label>
              <DfInput
                :type="f.sensitive ? 'password' : (f.type === 'number' || f.type === 'integer' ? 'number' : 'text')"
                :model-value="typeof configModal.values[f.key] === 'object' && configModal.values[f.key] !== null ? JSON.stringify(configModal.values[f.key]) : String(configModal.values[f.key] ?? '')"
                @update:model-value="configModal.values[f.key] = $event"
              />
            </template>
          </div>
        </template>
        <textarea v-else v-model="configModal.rawJson" rows="10" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono text-xs text-[var(--text-primary)] outline-none" />
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="configModal = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="configSaving" @click="saveConfig">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <!-- Local Plugin Package Installer Modal -->
    <DfModal :open="localInstallOpen" :title="t('pluginInstallLocal')" width="max-w-md" @close="localInstallOpen = false">
      <div class="space-y-3 text-xs">
        <input type="file" accept=".dfplugin,.zip" @change="localFile = ($event.target as HTMLInputElement).files?.[0] || null" />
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
