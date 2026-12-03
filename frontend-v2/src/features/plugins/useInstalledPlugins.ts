import { computed, ref, type Ref } from 'vue'
import { errorMessage } from '@/api/client'
import { pluginApi } from '@/api/plugins'
import { useConfirm } from '@/composables/useConfirm'
import { useLocale } from '@/composables/useLocale'
import { useTheme } from '@/composables/useTheme'
import { useToast } from '@/composables/useToast'
import { promptEnableAfterInstall } from './installEnable'
import type { MessageKey } from '@/i18n'
import type { PluginDependency, PluginField, PluginInfo } from '@/api/types'

export function useInstalledPlugins(
  busy: Ref<string>,
  afterLoad: () => Promise<unknown>,
  refreshSurfaces: () => Promise<void>,
  typeFilter: Ref<string>,
) {
  const toast = useToast()
  const { t } = useLocale()
  const { confirm } = useConfirm()
  const plugins = ref<PluginInfo[]>([])
  const expandedPluginNames = ref<string[]>([])
  const loading = ref(false)
  const installFile = ref<File | null>(null)
  const overwriteInstall = ref(false)

  // 扩展中心默认只管理技术扩展；内容包转到内容库/模组页管理。
  // 具体类型筛选仍保留给兼容旧安装记录的维护入口。
  const filteredPlugins = computed(() => {
    const type = typeFilter.value
    return type
      ? plugins.value.filter(p => p.plugin_type === type)
      : plugins.value.filter(p => p.plugin_type !== 'content-pack')
  })

  async function load() {
    loading.value = true
    try {
      const response = await pluginApi.list()
      plugins.value = response.plugins || []
      // 默认收起全部插件，避免插件多时页面过长；用户展开的保持展开。
      await afterLoad()
    } catch (error: unknown) {
      toast.error(errorMessage(error))
    } finally {
      loading.value = false
    }
  }

  const ordered = (plugin: PluginInfo): [string, PluginField][] =>
    Object.entries(plugin.schema?.properties || {})
      .sort((left, right) => (left[1].ui?.order || 0) - (right[1].ui?.order || 0))

  function value(plugin: PluginInfo, key: string, field: PluginField): unknown {
    const current = plugin.config?.[key]
    return typeof current === 'object' && field.ui?.sensitive ? '' : current ?? field.default ?? ''
  }

  function textValue(plugin: PluginInfo, key: string, field: PluginField): string {
    const current = value(plugin, key, field)
    return typeof current === 'string' ? current : current == null ? '' : String(current)
  }

  function selectValue(plugin: PluginInfo, key: string, field: PluginField): string | number | null {
    const current = value(plugin, key, field)
    return typeof current === 'string' || typeof current === 'number' ? current : null
  }

  function numberValue(plugin: PluginInfo, key: string, field: PluginField): number | null {
    const current = value(plugin, key, field)
    return typeof current === 'number' ? current : current === '' || current == null ? null : Number(current)
  }

  function set(plugin: PluginInfo, key: string, next: unknown) {
    if (!plugin.config) plugin.config = {}
    plugin.config[key] = next
  }

  function listValue(plugin: PluginInfo, key: string, field: PluginField): string[] {
    const current = value(plugin, key, field)
    return Array.isArray(current) ? current.map(item => String(item)) : []
  }

  function secretPlaceholder(plugin: PluginInfo, key: string, field: PluginField): string {
    const configured = plugin.config?.[key] as { configured?: boolean; masked?: string } | undefined
    return field.ui?.sensitive && configured?.configured
      ? t('secretConfiguredPlaceholder', { masked: configured.masked || '' })
      : ''
  }

  const parseList = (input: string) =>
    Array.from(new Set(input.split(/[\n,]+/).map(item => item.trim()).filter(Boolean)))

  function validate(plugin: PluginInfo): string {
    for (const [key, field] of ordered(plugin)) {
      const current = value(plugin, key, field)
      if (field.type === 'number' || field.type === 'integer') {
        const numeric = Number(current)
        if (field.exclusiveMinimum !== undefined && numeric <= field.exclusiveMinimum) return t('validationGreaterThan', { field: field.title || key, value: field.exclusiveMinimum })
        if (field.minimum !== undefined && numeric < field.minimum) return t('validationAtLeast', { field: field.title || key, value: field.minimum })
        if (field.maximum !== undefined && numeric > field.maximum) return t('validationAtMost', { field: field.title || key, value: field.maximum })
      }
      if (field.type === 'string') {
        const text = String(current || '')
        if (field.minLength !== undefined && text.length > 0 && text.length < field.minLength) return t('validationMinLength', { field: field.title || key, value: field.minLength })
        if (field.maxLength !== undefined && text.length > field.maxLength) return t('validationMaxLength', { field: field.title || key, value: field.maxLength })
      }
    }
    return ''
  }

  async function save(plugin: PluginInfo): Promise<boolean> {
    const validationError = validate(plugin)
    if (validationError) { toast.error(validationError); return false }
    busy.value = plugin.id
    try {
      const payload: Record<string, unknown> = {}
      for (const [key, field] of ordered(plugin)) {
        const current = plugin.config?.[key]
        if (field.ui?.sensitive && current === '') continue
        payload[key] = current
      }
      await pluginApi.updateConfig(plugin.id, payload)
      toast.success(t('pluginNamedSaved', { name: plugin.name }))
      await load()
      return true
    } catch (error: unknown) {
      toast.error(errorMessage(error))
      return false
    } finally {
      busy.value = ''
    }
  }

  async function restart(plugin: PluginInfo) {
    busy.value = plugin.id
    try {
      await pluginApi.restart(plugin.id)
      toast.success(t('pluginNamedRestartRequested', { name: plugin.name }))
      await load()
    } catch (error: unknown) {
      toast.error(errorMessage(error))
    } finally {
      busy.value = ''
    }
  }

  async function clearCardCache(plugin: PluginInfo) {
    const ok = await confirm({
      title: t('confirmClearCardCacheTitle'),
      content: t('confirmClearCardCache'),
      positiveText: t('confirmDelete'),
      type: 'error',
    })
    if (!ok) return
    busy.value = `${plugin.id}:card-cache`
    try {
      const response = await pluginApi.clearCardCache(plugin.id)
      const deleted = response.deleted || 0
      const mb = ((response.bytes_deleted || 0) / 1024 / 1024).toFixed(2)
      toast.success(t('cardCacheCleared', { count: deleted, mb }))
    } catch (error: unknown) {
      toast.error(errorMessage(error))
    } finally {
      busy.value = ''
    }
  }

  // 硬依赖（requires.plugins）的就绪判定：装了但没启用也算没就绪——插件之间
  // 的契约要靠运行时活着，光有目录没进程一样用不了。本地安装包不走商店的
  // 「下载前提示」，所以启用这一步必须自己说清楚。
  function dependencyIssue(dep: PluginDependency): MessageKey | '' {
    if (!dep.available) return 'pluginDependencyMissing'
    if (!dep.satisfied) return 'pluginDependencyOutdated'
    const installed = plugins.value.find(item => item.id === dep.id)
    const live = Boolean(installed && (installed.enabled || installed.running))
    return live ? '' : 'pluginDependencyDisabled'
  }

  function unmetDependencies(plugin: PluginInfo): string[] {
    const issues: string[] = []
    for (const dep of plugin.dependencies || []) {
      const key = dependencyIssue(dep)
      if (!key) continue
      issues.push(t(key, { id: dep.id, version: dep.minimum_version }))
    }
    return issues
  }

  async function confirmDependencies(plugin: PluginInfo): Promise<boolean> {
    const issues = unmetDependencies(plugin)
    if (!issues.length) return true
    return confirm({
      title: t('pluginDependencyWarningTitle'),
      content: t('pluginDependencyWarningBody', { name: plugin.name, dependencies: issues.join(t('listSeparator')) }),
      positiveText: t('pluginEnableAnyway'),
      negativeText: t('cancel'),
      type: 'warning',
    })
  }

  async function toggleRunning(plugin: PluginInfo, running: boolean) {
    if (running && !(await confirmDependencies(plugin))) return
    busy.value = plugin.id
    try {
      await pluginApi.setRunning(plugin.id, running)
      toast.success(t(running ? 'pluginNamedStarted' : 'pluginNamedStopped', { name: plugin.name }))
      await load()
    } catch (error: unknown) {
      toast.error(errorMessage(error))
    } finally {
      busy.value = ''
    }
  }

  // 静态插件（内容包/主题）没有进程开关，用 config 的 enabled 作为列表开关，勾选即保存生效。
  async function toggleEnabled(plugin: PluginInfo, enabled: boolean) {
    if (enabled && !(await confirmDependencies(plugin))) return
    if (!plugin.config) plugin.config = {}
    plugin.config.enabled = enabled
    const saved = await save(plugin)
    // The optimistic config mutation is not proof the server accepted it.
    if (!saved) {
      await load()
      return
    }
    if (plugin.plugin_type !== 'theme') return
    const live = plugins.value.find(item => item.id === plugin.id)
    if (live?.config?.enabled !== enabled) return
    const theme = useTheme()
    if (enabled) {
      try {
        await theme.applyThemesFromPlugin(plugin.id)
      } catch {
        // Enable succeeded; applying the contributed theme is best-effort.
      }
    } else {
      const selected = theme.pluginThemes.value.find(item => item.id === theme.pluginThemeId.value)
      if (selected?.plugin_id === plugin.id) theme.clearPluginTheme()
    }
  }

  function onPluginFile(event: Event) {
    installFile.value = (event.target as HTMLInputElement).files?.[0] || null
  }

  async function installPlugin() {
    if (!installFile.value) {
      toast.error(t('selectPluginZip'))
      return
    }
    busy.value = 'install'
    try {
      const body = new FormData()
      body.append('file', installFile.value)
      body.append('overwrite', overwriteInstall.value ? 'true' : 'false')
      const installed = await pluginApi.install(body)
      toast.success(t('pluginZipInstalled'))
      installFile.value = null
      overwriteInstall.value = false
      // 新装默认禁用；覆盖安装时宿主会把原本开着的插件重新拉起，此时不再打扰。
      await promptEnableAfterInstall({
        id: installed?.id || '',
        name: installed?.name,
        plugin_type: installed?.plugin_type,
        enabled: installed?.enabled,
      })
      await refreshSurfaces()
    } catch (error: unknown) {
      toast.error(errorMessage(error))
    } finally {
      busy.value = ''
    }
  }

  async function rescanLocalPlugins() {
    busy.value = 'rescan'
    try {
      await pluginApi.rescan()
      toast.success(t('pluginsRescanned'))
      await refreshSurfaces()
    } catch (error: unknown) {
      toast.error(errorMessage(error))
    } finally {
      busy.value = ''
    }
  }

  return {
    plugins,
    filteredPlugins,
    expandedPluginNames,
    loading,
    installFile,
    overwriteInstall,
    load,
    ordered,
    value,
    textValue,
    selectValue,
    numberValue,
    set,
    listValue,
    secretPlaceholder,
    parseList,
    save,
    restart,
    clearCardCache,
    toggleRunning,
    toggleEnabled,
    onPluginFile,
    installPlugin,
    rescanLocalPlugins,
  }
}
