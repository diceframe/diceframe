import { computed, onMounted, ref, watch } from 'vue'
import { buildPluginConfigModalState, type PluginConfigModalState } from './pluginConfigSchema'
import { usePluginHubDetail } from './usePluginHubDetail'
import { configApi, lorebookApi, pluginsApi, systemApi } from '@/api/endpoints'
import { errorMessage, peekApiCache } from '@/api/client'
import type { AiProvider, LorebookCard, MarketplaceItem, PluginInfo } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { type PluginThemeEntry, useThemeState } from '@/lib/theme'
import { useInstallTaskStore } from '@/stores/useInstallTaskStore'
import { useToastStore } from '@/stores/useToastStore'
import {
  buildPluginUpdateMap,
  filterInstalledPlugins,
  filterMarketplacePlugins,
  pluginTypeCategory,
  type PluginCategoryFilter,
} from './pluginCatalog'

export function usePluginsPage() {
  const { t, locale } = useAppLocale()
  const toast = useToastStore()
  const installTasks = useInstallTaskStore()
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
  const categoryFilter = ref<PluginCategoryFilter>('all')
  const loading = ref(!cachedPlugins)
  const loaded = ref(Boolean(cachedPlugins))
  const loadError = ref('')
  const busyId = ref('')
  const docsModal = ref<{ title: string; content: string } | null>(null)
  const uninstallTarget = ref<PluginInfo | null>(null)
  const uninstallDeleteData = ref(false)
  const postInstallPrompt = ref<PluginInfo | null>(null)
  const postInstallEnabling = ref(false)
  const updatingAll = ref(false)
  let suppressTickReload = 0

  function pluginInstallKey(id: string): string { return `plugin-install:${id}` }
  function pluginUpdateKey(id: string): string { return `plugin-update:${id}` }
  function pluginTaskRunning(id: string): boolean {
    return installTasks.isRunning(pluginInstallKey(id)) || installTasks.isRunning(pluginUpdateKey(id))
  }
  function pluginBusy(id: string): boolean {
    return busyId.value === id || pluginTaskRunning(id)
  }

  const configModal = ref<PluginConfigModalState | null>(null)
  const localInstallOpen = ref(false)
  const localFile = ref<File | null>(null)
  const localOverwrite = ref(true)
  const toolArgs = ref<Record<string, string>>({})
  const toolResult = ref('')

  function pluginTypeLabel(raw?: string): string {
    const cat = pluginTypeCategory(raw)
    if (cat === 'channel') return t('pluginCatChannel')
    if (cat === 'ruleset') return t('pluginCatRuleset')
    if (cat === 'content') return t('pluginCatContent')
    if (cat === 'theme') return t('pluginCatTheme')
    if (cat === 'tool') return t('pluginCatTool')
    return raw || ''
  }

  // Totals follow the tab's default scope, independent of search and category.
  const installedPlugins = computed(() => filterInstalledPlugins(installed.value, '', 'all'))
  const marketPlugins = computed(() => filterMarketplacePlugins(market.value, '', 'all'))
  const hasFilter = computed(() => Boolean(search.value.trim()) || categoryFilter.value !== 'all')
  const filteredInstalled = computed(() => hasFilter.value
    ? filterInstalledPlugins(installed.value, search.value, categoryFilter.value)
    : installedPlugins.value)
  const filteredMarket = computed(() => hasFilter.value
    ? filterMarketplacePlugins(market.value, search.value, categoryFilter.value)
    : marketPlugins.value)
  const pluginUpdates = computed(() => buildPluginUpdateMap(installed.value, market.value))
  const updatableCount = computed(() =>
    installedPlugins.value.filter(p => pluginUpdates.value[p.id]?.hasUpdate).length,
  )
  const updatablePlugins = computed(() =>
    installedPlugins.value.filter(p => {
      const info = pluginUpdates.value[p.id]
      return Boolean(info?.hasUpdate && !info.blockedReason)
    }),
  )

  const {
    hubDetailModal,
    hubDetailLoading,
    hubDetailBusy,
    openHubDetail,
    closeHubDetail,
    rateHubItem,
    likeHubItem,
  } = usePluginHubDetail({ installed, pluginUpdates, busyId, pluginBusy })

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
    try { await pluginsApi.restartPlugin(p.id); toast.success(t('pluginRestart')); await loadAll() } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
  }
  async function clearPluginCardCache(p: PluginInfo) {
    busyId.value = p.id
    try { await pluginsApi.clearCardCache(p.id); toast.success(t('pluginClearCardCache')) } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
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
      configModal.value = buildPluginConfigModalState(p, detail, initialTab, aiProviders.value)
    } catch (err) { toast.error(errorMessage(err)) }
  }

  async function updatePlugin(p: PluginInfo, skipReload = false) {
    const key = pluginUpdateKey(p.id)
    if (installTasks.isRunning(key)) return
    suppressTickReload += 1
    try {
      const res = await installTasks.start(key, { kind: 'plugin-update', id: p.id, label: String(p.name || p.id) }, () => pluginsApi.updatePlugin(p.id))
      if (res?.up_to_date) {
        toast.info(t('pluginAlreadyUpToDate', { name: p.name || p.id }))
      } else {
        toast.success(t('pluginNamedUpdated', { name: p.name || p.id }))
      }
      if (!skipReload) await loadAll()
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      window.setTimeout(() => { suppressTickReload = Math.max(0, suppressTickReload - 1) }, 120)
    }
  }

  async function updateAllPlugins() {
    if (updatingAll.value) return
    const targets = updatablePlugins.value.filter(p => !pluginTaskRunning(p.id))
    if (!targets.length) return
    updatingAll.value = true
    try {
      for (const p of targets) {
        await updatePlugin(p, true)
      }
      await loadAll()
    } finally {
      updatingAll.value = false
    }
  }

  function maybePromptEnableAfterInstall(pluginId: string, wasInstalled: boolean) {
    if (wasInstalled || !pluginId) return
    const fresh = installed.value.find(p => p.id === pluginId)
    if (fresh && fresh.has_entrypoint && !fresh.running) {
      closeHubDetail()
      postInstallPrompt.value = fresh
    }
  }

  async function submitLocalInstall() {
    if (!localFile.value) return
    busyId.value = 'local'
    const beforeIds = new Set(installed.value.map(p => p.id))
    try {
      const form = new FormData()
      form.append('file', localFile.value)
      form.append('overwrite', localOverwrite.value ? 'true' : 'false')
      const res = await pluginsApi.installLocal(form)
      localInstallOpen.value = false
      localFile.value = null
      toast.success(t('pluginZipInstalled'))
      await loadAll()
      const installedId = String(res?.id || '').trim() || installed.value.find(p => !beforeIds.has(p.id))?.id || ''
      maybePromptEnableAfterInstall(installedId, beforeIds.has(installedId))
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
      const res = await pluginsApi.toggleRunning(p.id, next)
      if (next && (res?.status === 'failed' || res?.running === false)) {
        toast.error(res?.error || t('pluginStartFailed', { name: p.name || p.id }))
      }
      await loadAll()
    } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
  }

  async function installItem(item: { id: string; installed?: boolean; name?: string }) {
    const id = String(item.id || '')
    if (!id) return
    const wasInstalled = Boolean(item.installed || installed.value.some(p => p.id === id))
    const key = wasInstalled ? pluginUpdateKey(id) : pluginInstallKey(id)
    if (pluginTaskRunning(id)) return
    const label = String(item.name || id)
    suppressTickReload += 1
    try {
      const res = await installTasks.start(
        key,
        { kind: wasInstalled ? 'plugin-update' : 'plugin-install', id, label },
        () => (wasInstalled ? pluginsApi.updatePlugin(id) : pluginsApi.installMarket(id, false)),
      )
      if (wasInstalled && res?.up_to_date) {
        toast.info(t('pluginAlreadyUpToDate', { name: label }))
      } else {
        toast.success(wasInstalled ? t('pluginNamedUpdated', { name: label }) : t('pluginNamedInstalled', { name: label }))
      }
      await loadAll()
      if (hubDetailModal.value?.id === id) {
        const refreshed = installed.value.find(p => p.id === id)
        hubDetailModal.value = {
          ...hubDetailModal.value,
          installed: true,
          installed_version: refreshed?.version || hubDetailModal.value.latest_version || hubDetailModal.value.version,
          has_update: false,
        }
      }
      maybePromptEnableAfterInstall(id, wasInstalled)
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      window.setTimeout(() => { suppressTickReload = Math.max(0, suppressTickReload - 1) }, 120)
    }
  }

  async function enablePostInstallPlugin() {
    const target = postInstallPrompt.value
    if (!target || postInstallEnabling.value) return
    postInstallEnabling.value = true
    try {
      const res = await pluginsApi.toggleRunning(target.id, true)
      await loadAll()
      if (res?.status === 'failed' || res?.running === false) {
        toast.error(res?.error || t('pluginStartFailed', { name: target.name || target.id }))
        return
      }
      postInstallPrompt.value = null
      toast.success(t('pluginNamedEnabled', { name: target.name || target.id }))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      postInstallEnabling.value = false
    }
  }

  async function configurePostInstallPlugin() {
    const target = postInstallPrompt.value
    if (!target) return
    postInstallPrompt.value = null
    await openConfig(target)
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
      const res = await pluginsApi.uninstall(p.id, uninstallDeleteData.value) as Record<string, unknown> | undefined
      const ownedTheme = pluginThemes.value.find(th => String(th.plugin_id || '') === p.id)
      if (!res?.reverted_to_builtin && ownedTheme && pluginThemeId.value === String(ownedTheme.id || '')) {
        clearPluginTheme()
      }
      uninstallTarget.value = null
      toast.success(t('pluginNamedUninstalled', { name: p.name || p.id }))
      await loadAll()
    } catch (err) { toast.error(errorMessage(err)) } finally { busyId.value = '' }
  }

  onMounted(loadAll)
  watch(() => installTasks.completionTick, () => {
    if (suppressTickReload > 0) return
    void loadAll()
  })

  return {
    skin, setSkin, activeTab, installedPlugins, marketPlugins, contentItems, lorebooks, targetBookId, pluginThemes,
    tools, uiExtensions, uiDiagnostics, tunnelInfo, search, categoryFilter, loading, loaded, loadError,
    busyId, docsModal, hubDetailModal, hubDetailLoading, hubDetailBusy, uninstallTarget, uninstallDeleteData,
    postInstallPrompt, postInstallEnabling, updatingAll, configModal, localInstallOpen, localFile,
    localOverwrite, toolArgs, toolResult, pluginTaskRunning, pluginTypeLabel, pluginUpdates, updatableCount,
    updatablePlugins, filteredInstalled, filteredMarket, loadAll, restartPlugin, clearPluginCardCache,
    importAllPluginContent, rescanAll, openDocs, openConfig, updatePlugin, updateAllPlugins,
    submitLocalInstall, openHubDetail, closeHubDetail, rateHubItem, likeHubItem, importPluginContentItem,
    runPluginTool, refreshTunnelStatus, togglePlugin, installItem, enablePostInstallPlugin,
    configurePostInstallPlugin, openUninstallModal, confirmUninstallPlugin,
  }
}
