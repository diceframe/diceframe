import { computed, onMounted, ref, watch } from 'vue'
import { buildPluginConfigModalState, type PluginConfigModalState } from './pluginConfigSchema'
import type { HubDetailPayload } from './PluginHubDetailModal.vue'
import { configApi, lorebookApi, pluginsApi, systemApi } from '@/api/endpoints'
import { errorMessage, peekApiCache } from '@/api/client'
import type { AiProvider, LorebookCard, MarketplaceItem, PluginInfo } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { type PluginThemeEntry, useThemeState } from '@/lib/theme'
import { useInstallTaskStore } from '@/stores/useInstallTaskStore'
import { useToastStore } from '@/stores/useToastStore'
import { filterInstalledPlugins, filterMarketplacePlugins, pluginTypeCategory, type PluginCategoryFilter } from './pluginCatalog'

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
  const hubDetailModal = ref<HubDetailPayload | null>(null)
  const hubDetailLoading = ref(false)
  const uninstallTarget = ref<PluginInfo | null>(null)
  const uninstallDeleteData = ref(false)

  function pluginInstallKey(id: string): string { return `plugin-install:${id}` }
  function pluginUpdateKey(id: string): string { return `plugin-update:${id}` }
  function pluginTaskRunning(id: string): boolean {
    return installTasks.isRunning(pluginInstallKey(id)) || installTasks.isRunning(pluginUpdateKey(id))
  }
  function pluginBusy(id: string): boolean {
    return busyId.value === id || pluginTaskRunning(id)
  }
  const hubDetailBusy = computed(() => Boolean(hubDetailModal.value && pluginBusy(String(hubDetailModal.value.id || ''))))

  const configModal = ref<PluginConfigModalState | null>(null)

  // Local .dfplugin install modal
  const localInstallOpen = ref(false)
  const localFile = ref<File | null>(null)
  const localOverwrite = ref(true)

  // Tools runner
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

  const filteredInstalled = computed(() => filterInstalledPlugins(installed.value, search.value, categoryFilter.value))
  const filteredMarket = computed(() => filterMarketplacePlugins(market.value, search.value, categoryFilter.value))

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
      configModal.value = buildPluginConfigModalState(p, detail, initialTab, aiProviders.value)
    } catch (err) { toast.error(errorMessage(err)) }
  }

  async function updatePlugin(p: PluginInfo) {
    const key = pluginUpdateKey(p.id)
    if (installTasks.isRunning(key)) return
    try {
      await installTasks.start(key, { kind: 'plugin-update', id: p.id, label: String(p.name || p.id) }, () => pluginsApi.updatePlugin(p.id))
      toast.success(t('settingsSaved'))
    } catch (err) { toast.error(errorMessage(err)) }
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

  async function installItem(item: { id: string; installed?: boolean; name?: string }) {
    const id = String(item.id || '')
    if (!id) return
    const key = pluginInstallKey(id)
    if (installTasks.isRunning(key)) return
    try {
      await installTasks.start(key, { kind: 'plugin-install', id, label: String(item.name || id) }, () => pluginsApi.installMarket(id, Boolean(item.installed)))
      toast.success(t('installed'))
      if (hubDetailModal.value?.id === id) {
        hubDetailModal.value = { ...hubDetailModal.value, installed: true, has_update: false }
      }
    } catch (err) { toast.error(errorMessage(err)) }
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
  watch(() => installTasks.completionTick, () => { void loadAll() })

  return {
    skin,
    setSkin,
    activeTab,
    installed,
    market,
    contentItems,
    lorebooks,
    targetBookId,
    pluginThemes,
    tools,
    uiExtensions,
    uiDiagnostics,
    tunnelInfo,
    search,
    categoryFilter,
    loading,
    loaded,
    loadError,
    busyId,
    docsModal,
    hubDetailModal,
    hubDetailLoading,
    hubDetailBusy,
    uninstallTarget,
    uninstallDeleteData,
    configModal,
    localInstallOpen,
    localFile,
    localOverwrite,
    toolArgs,
    toolResult,
    pluginTaskRunning,
    pluginTypeLabel,
    filteredInstalled,
    filteredMarket,
    loadAll,
    restartPlugin,
    clearPluginCardCache,
    importAllPluginContent,
    rescanAll,
    openDocs,
    openConfig,
    updatePlugin,
    submitLocalInstall,
    openHubDetail,
    rateHubItem,
    likeHubItem,
    importPluginContentItem,
    runPluginTool,
    refreshTunnelStatus,
    togglePlugin,
    installItem,
    openUninstallModal,
    confirmUninstallPlugin,
  }
}
