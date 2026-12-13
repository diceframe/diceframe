import { computed, ref } from 'vue'
import { darkTheme, type GlobalTheme } from 'naive-ui'
import { api, apiBlob } from '@/api/client'
import type { PluginTheme, PluginThemesResponse } from '@/api/types'
import { applyThemeCopyOverrides, clearThemeCopyOverrides } from '@/i18n'
import { createThemeOverrides, readThemePalette } from '@/styles/theme'
import { playThemeArrivalPulse, refreshAllPills } from '@/lib/motion'
import { buildThemeLayoutCss } from './themeLayout'

export type ThemeName = 'dark' | 'light'
export type SkinName = 'midnight' | 'royal' | 'jade' | 'crimson'
export type EffectsLevel = 'full' | 'low'
export type IconStyle = 'etched' | 'painterly'

export const DEFAULT_THEME_MODE: ThemeName = 'dark'
export const DEFAULT_THEME_SKIN: SkinName = 'midnight'

export interface BuiltinSkin {
  id: SkinName
  name: string
  description: string
  swatches: readonly [string, string, string]
}

export const builtinSkins: readonly BuiltinSkin[] = [
  {
    id: 'midnight',
    name: '星海秘典',
    description: '深海蓝、古铜金与星光蓝交互光。',
    swatches: ['#0d1520', '#c7a362', '#4d9bc9'],
  },
  {
    id: 'royal',
    name: '王廷鎏金',
    description: '炭黑与纯金，适合古典史诗。',
    swatches: ['#090908', '#c99a43', '#f1c96d'],
  },
  {
    id: 'jade',
    name: '翡翠远境',
    description: '幽绿与柔金，适合自然与秘境。',
    swatches: ['#07100f', '#83b99c', '#55c5a2'],
  },
  {
    id: 'crimson',
    name: '绯红余烬',
    description: '暗红与铜金，适合阴谋和战争。',
    swatches: ['#10090c', '#c78d5b', '#d46359'],
  },
] as const

const MODE_STORAGE_KEY = 'diceframe_mode_v2'
const SKIN_STORAGE_KEY = 'diceframe_skin_v2'
const ORNAMENTS_STORAGE_KEY = 'diceframe_ornaments_v2'
const EFFECTS_STORAGE_KEY = 'diceframe_effects_v2'
const ICON_STYLE_STORAGE_KEY = 'diceframe_icon_style_v2'
const PLUGIN_THEME_KEY = 'diceframe_plugin_theme_v2'
const PLUGIN_THEME_TOKEN_NAMES = new Set([
  '--df-font-title', '--df-font-body', '--df-font-mono',
  '--df-canvas', '--df-canvas-glow',
  '--df-surface-1', '--df-surface-2', '--df-surface-3', '--df-surface-raised', '--df-control-bg',
  '--df-border', '--df-border-soft', '--df-focus',
  '--df-accent', '--df-accent-strong', '--df-interactive', '--df-interactive-strong',
  '--df-success', '--df-success-strong', '--df-warning', '--df-danger', '--df-danger-strong', '--df-info',
  '--df-text', '--df-text-secondary', '--df-text-muted', '--df-on-accent', '--df-hover',
  '--df-shadow', '--df-shadow-strong', '--df-radius-sm', '--df-radius-md', '--df-radius-lg',
])

function readMode(): ThemeName {
  if (typeof localStorage === 'undefined') return DEFAULT_THEME_MODE
  return localStorage.getItem(MODE_STORAGE_KEY) === 'light' ? 'light' : DEFAULT_THEME_MODE
}

function isSkinName(value: string | null): value is SkinName {
  return builtinSkins.some(skin => skin.id === value)
}

function readSkin(): SkinName {
  if (typeof localStorage === 'undefined') return DEFAULT_THEME_SKIN
  const stored = localStorage.getItem(SKIN_STORAGE_KEY)
  return isSkinName(stored) ? stored : DEFAULT_THEME_SKIN
}

function readOrnaments(safeMode: boolean): boolean {
  if (safeMode) return false
  if (typeof localStorage === 'undefined') return true
  const stored = localStorage.getItem(ORNAMENTS_STORAGE_KEY)
  return stored === null ? true : stored !== '0'
}

function readEffects(): EffectsLevel {
  if (typeof localStorage === 'undefined') return 'full'
  return localStorage.getItem(EFFECTS_STORAGE_KEY) === 'low' ? 'low' : 'full'
}

function readIconStyle(): IconStyle {
  if (typeof localStorage === 'undefined') return 'etched'
  return localStorage.getItem(ICON_STYLE_STORAGE_KEY) === 'painterly' ? 'painterly' : 'etched'
}

/** Trusted recovery flag: #/overview?df_theme=safe starts without plugin styling. */
function readThemeSafeMode(): boolean {
  if (typeof window === 'undefined') return false
  try {
    const read = (params: URLSearchParams | undefined) => params?.get('df_theme') === 'safe'
    const hashQuery = window.location.hash.includes('?')
      ? new URLSearchParams(window.location.hash.slice(window.location.hash.indexOf('?') + 1))
      : undefined
    return read(new URLSearchParams(window.location.search)) || read(hashQuery)
  } catch {
    return false
  }
}

const current = ref<ThemeName>(readMode())
const skin = ref<SkinName>(readSkin())
const pluginThemes = ref<PluginTheme[]>([])
const pluginThemeId = ref(
  typeof localStorage === 'undefined' ? '' : localStorage.getItem(PLUGIN_THEME_KEY) || '',
)
const pluginThemeError = ref('')
const appliedPluginVars = new Set<string>()
const appliedPluginStyles: HTMLStyleElement[] = []
const appliedPluginStyleUrls = new Set<string>()
let appliedPluginStyleKey = ''
let pendingPluginStyleKey = ''
let appliedPluginCopyKey = ''
let appliedPluginLayoutKey = ''
let appliedPluginLayoutStyle: HTMLStyleElement | null = null
let pluginStyleGeneration = 0
const pluginStyleAborters = new Set<AbortController>()
let pluginContextGeneration = 0
let pluginThemeRequestGeneration = 0
let pluginSelectionEpoch = 0
let pluginThemeListRevision = 0
let pluginThemeSafeMode = readThemeSafeMode()
let pluginThemeSuspended = pluginThemeSafeMode
const ornaments = ref<boolean>(readOrnaments(pluginThemeSafeMode))
const effects = ref<EffectsLevel>(readEffects())
const iconStyle = ref<IconStyle>(readIconStyle())
const themePanelOpen = ref(false)
const themeRevision = ref(0)
const V3_TOKEN_NAME_PATTERN = /^--[a-zA-Z0-9][\w-]*$/
const CSS_URL_PATTERN = /url\(\s*(['"]?)([^'")]+)\1\s*\)/gi
const MAX_THEME_ASSET_REFS = 32
const MAX_THEME_ASSET_BYTES = 16 * 1024 * 1024

function applyThemeAttributes() {
  if (typeof document === 'undefined') return
  document.documentElement.dataset.mode = current.value
  document.documentElement.dataset.skin = skin.value
  document.documentElement.dataset.ornaments = ornaments.value ? 'true' : 'false'
  document.documentElement.dataset.effects = effects.value
  document.documentElement.dataset.iconStyle = iconStyle.value
  document.body.classList.toggle('light', current.value === 'light')
}

applyThemeAttributes()

function bumpThemeRevision() {
  themeRevision.value += 1
}

function releasePluginStyleUrls(urls: Iterable<string>) {
  if (typeof URL.createObjectURL !== 'function') return
  for (const url of urls) URL.revokeObjectURL(url)
}

/** Cancel in-flight stylesheet work and make every older generation stale. */
function invalidatePluginStyleTasks() {
  pluginStyleGeneration += 1
  for (const controller of pluginStyleAborters) controller.abort()
  pluginStyleAborters.clear()
  return pluginStyleGeneration
}

function detachPluginStyles() {
  for (const style of appliedPluginStyles) style.remove()
  appliedPluginStyles.length = 0
  releasePluginStyleUrls(appliedPluginStyleUrls)
  appliedPluginStyleUrls.clear()
  appliedPluginStyleKey = ''
}

function clearPluginStyles() {
  invalidatePluginStyleTasks()
  detachPluginStyles()
  pendingPluginStyleKey = ''
  pluginThemeError.value = ''
}

function resolveThemeAssetPath(stylePath: string, reference: string): string {
  const base = stylePath.slice(0, stylePath.lastIndexOf('/') + 1)
  return new URL(reference, `http://df.local${base}`).pathname
}

interface ThemeAssetContext {
  allowed: Set<string>
  generation: number
  collected: Set<string>
  signal: AbortSignal
  budget: { refs: number; bytes: number }
}

async function inlineThemeAssetUrls(
  css: string,
  stylePath: string,
  context: ThemeAssetContext,
): Promise<string> {
  const replacements = new Map<string, string>()
  const fetched = new Map<string, string>()
  for (const match of css.matchAll(CSS_URL_PATTERN)) {
    const token = match[0]
    const reference = match[2]
    if (replacements.has(token) || !reference) continue
    if (reference.startsWith('#')) continue
    const assetPath = resolveThemeAssetPath(stylePath, reference)
    const alreadyFetched = fetched.get(assetPath)
    if (alreadyFetched) {
      replacements.set(token, `url("${alreadyFetched}")`)
      continue
    }
    const allowed = context.allowed.has(assetPath)
    if (
      !allowed
      || context.budget.refs >= MAX_THEME_ASSET_REFS
      || context.budget.bytes >= MAX_THEME_ASSET_BYTES
      || context.generation !== pluginStyleGeneration
    ) {
      // Never keep an unverified network reference in the injected stylesheet.
      replacements.set(token, 'url("about:blank")')
      continue
    }
    try {
      const response = await apiBlob(assetPath, { signal: context.signal })
      if (!response.ok || typeof URL.createObjectURL !== 'function') throw new Error('asset unavailable')
      const blob = await response.blob()
      if (context.budget.bytes + blob.size > MAX_THEME_ASSET_BYTES) {
        replacements.set(token, 'url("about:blank")')
        continue
      }
      context.budget.refs += 1
      context.budget.bytes += blob.size
      const objectUrl = URL.createObjectURL(blob)
      context.collected.add(objectUrl)
      fetched.set(assetPath, objectUrl)
      replacements.set(token, `url("${objectUrl}")`)
    } catch {
      // A missing optional asset must not blank the theme or leak the original URL.
      replacements.set(token, 'url("about:blank")')
    }
  }
  for (const [token, value] of replacements) css = css.split(token).join(value)
  return css
}

async function applyPluginStyles(theme: PluginTheme | undefined) {
  if (typeof document === 'undefined') return
  const isV3 = theme?.schema_version === 3
  const prefix = isV3 ? `/plugins/assets/${encodeURIComponent(theme.plugin_id)}/` : ''
  const paths = isV3 && Array.isArray(theme.styles)
    ? theme.styles
      .filter((value): value is string => typeof value === 'string' && value.startsWith(prefix))
      .slice(0, 8)
    : []
  const allowed = new Set(
    isV3 && Array.isArray(theme.assets)
      ? theme.assets.filter((value): value is string => typeof value === 'string' && value.startsWith(prefix))
      : [],
  )
  const revision = theme?.revision || `list${pluginThemeListRevision}`
  const key = paths.length && theme ? `${theme.plugin_id}|${theme.id}|${revision}|${paths.join('\n')}` : 'none'
  if (key === appliedPluginStyleKey || key === pendingPluginStyleKey) return
  const generation = invalidatePluginStyleTasks()
  pendingPluginStyleKey = key
  detachPluginStyles()
  pluginThemeError.value = ''
  if (!paths.length || !theme) {
    appliedPluginStyleKey = 'none'
    pendingPluginStyleKey = ''
    bumpThemeRevision()
    return
  }
  const controller = new AbortController()
  pluginStyleAborters.add(controller)
  const collected = new Set<string>()
  const styleNodes: HTMLStyleElement[] = []
  const budget = { refs: 0, bytes: 0 }
  const discard = () => {
    for (const style of styleNodes) style.remove()
    releasePluginStyleUrls(collected)
  }
  try {
    for (const path of paths) {
      if (generation !== pluginStyleGeneration) {
        discard()
        return
      }
      const response = await apiBlob(path, { signal: controller.signal })
      if (!response.ok) throw new Error('theme stylesheet unavailable')
      let css = await response.text()
      if (generation !== pluginStyleGeneration) {
        discard()
        return
      }
      if (/@import|image-set\(/i.test(css) || css.includes('\\')) throw new Error('unsupported theme stylesheet')
      css = await inlineThemeAssetUrls(css, path, {
        allowed,
        generation,
        collected,
        signal: controller.signal,
        budget,
      })
      if (generation !== pluginStyleGeneration) {
        discard()
        return
      }
      const style = document.createElement('style')
      style.dataset.dfPluginTheme = theme.id
      style.textContent = css
      styleNodes.push(style)
    }
    if (generation !== pluginStyleGeneration) {
      discard()
      return
    }
    // Commit only a complete theme; a partially loaded set never reaches the DOM.
    for (const style of styleNodes) document.head.appendChild(style)
    appliedPluginStyles.push(...styleNodes)
    for (const url of collected) appliedPluginStyleUrls.add(url)
    appliedPluginStyleKey = key
    pendingPluginStyleKey = ''
    bumpThemeRevision()
  } catch {
    discard()
    if (generation === pluginStyleGeneration) {
      // A failed stylesheet must not leave a half-themed surface behind.
      clearPluginTokenVars()
      clearPluginCopy()
      clearPluginLayout()
      appliedPluginStyleKey = 'none'
      pendingPluginStyleKey = ''
      pluginThemeError.value = 'pluginThemeLoadFailed'
      bumpThemeRevision()
    }
  } finally {
    pluginStyleAborters.delete(controller)
  }
}

function clearPluginCopy() {
  if (!appliedPluginCopyKey) return
  appliedPluginCopyKey = ''
  clearThemeCopyOverrides()
}

function applyPluginCopy(theme: PluginTheme | undefined) {
  const copy = theme?.schema_version === 3 ? theme.copy : undefined
  const key = copy ? JSON.stringify(copy) : ''
  if (key === appliedPluginCopyKey) return
  appliedPluginCopyKey = key
  applyThemeCopyOverrides(copy)
}

function clearPluginLayout() {
  appliedPluginLayoutStyle?.remove()
  appliedPluginLayoutStyle = null
  appliedPluginLayoutKey = ''
}

function applyPluginLayout(theme: PluginTheme | undefined) {
  if (typeof document === 'undefined') return
  const css = theme?.schema_version === 3 ? buildThemeLayoutCss(theme.layout) : ''
  if (css === appliedPluginLayoutKey) return
  clearPluginLayout()
  if (!css) return
  const style = document.createElement('style')
  style.dataset.dfThemeLayout = ''
  style.textContent = css
  document.head.appendChild(style)
  appliedPluginLayoutStyle = style
  appliedPluginLayoutKey = css
}

function clearPluginTokenVars() {
  if (typeof document === 'undefined') return
  const style = document.documentElement.style
  for (const key of appliedPluginVars) style.removeProperty(key)
  appliedPluginVars.clear()
  themeRevision.value += 1
}

function clearPluginVars() {
  clearPluginTokenVars()
  clearPluginStyles()
  clearPluginCopy()
  clearPluginLayout()
}

function applyPluginVars(theme: PluginTheme | undefined) {
  clearPluginTokenVars()
  if (pluginThemeSuspended) {
    clearPluginStyles()
    clearPluginCopy()
    clearPluginLayout()
    return
  }
  if ((theme?.schema_version !== 2 && theme?.schema_version !== 3) || typeof document === 'undefined') {
    clearPluginStyles()
    clearPluginCopy()
    clearPluginLayout()
    bumpThemeRevision()
    return
  }
  if (theme.tokens) {
    const values = {
      ...(theme.tokens.base || {}),
      ...(current.value === 'dark' ? theme.tokens.dark || {} : theme.tokens.light || {}),
    }
    const style = document.documentElement.style
    for (const [key, value] of Object.entries(values)) {
      if (typeof value !== 'string') continue
      const allowed = theme.schema_version === 3 ? V3_TOKEN_NAME_PATTERN.test(key) : PLUGIN_THEME_TOKEN_NAMES.has(key)
      if (!allowed) continue
      if (theme.schema_version === 3 && /url\(|image-set\(|@import|expression\(|javascript:|\\/i.test(value)) continue
      style.setProperty(key, value)
      appliedPluginVars.add(key)
    }
  }
  void applyPluginStyles(theme)
  applyPluginCopy(theme)
  applyPluginLayout(theme)
  bumpThemeRevision()
}

function selectedPluginTheme() {
  return pluginThemes.value.find(theme => theme.id === pluginThemeId.value)
}

export function useTheme() {
  const naiveTheme = computed<GlobalTheme | null>(() => (current.value === 'dark' ? darkTheme : null))
  const overrides = computed(() => {
    void themeRevision.value
    return createThemeOverrides(readThemePalette())
  })

  function apply(name: ThemeName) {
    current.value = name
    applyThemeAttributes()
    localStorage.setItem(MODE_STORAGE_KEY, name)
    applyPluginVars(selectedPluginTheme())
    refreshAllPills()
  }

  function toggle() {
    apply(current.value === 'dark' ? 'light' : 'dark')
  }

  function applySkin(name: SkinName) {
    const changed = skin.value !== name
    skin.value = name
    applyThemeAttributes()
    localStorage.setItem(SKIN_STORAGE_KEY, name)
    applyPluginVars(selectedPluginTheme())
    refreshAllPills()
    if (changed) playThemeArrivalPulse()
  }

  function setOrnaments(enabled: boolean) {
    ornaments.value = enabled
    applyThemeAttributes()
    localStorage.setItem(ORNAMENTS_STORAGE_KEY, enabled ? '1' : '0')
    refreshAllPills()
  }

  function setEffects(level: EffectsLevel) {
    effects.value = level
    applyThemeAttributes()
    localStorage.setItem(EFFECTS_STORAGE_KEY, level)
    refreshAllPills()
  }

  function setIconStyle(style: IconStyle) {
    iconStyle.value = style
    applyThemeAttributes()
    localStorage.setItem(ICON_STYLE_STORAGE_KEY, style)
    refreshAllPills()
  }

  function openThemePanel() { themePanelOpen.value = true }
  function closeThemePanel() { themePanelOpen.value = false }
  function toggleThemePanel() { themePanelOpen.value = !themePanelOpen.value }

  async function loadPluginThemesResult(): Promise<boolean> {
    const context = pluginContextGeneration
    const request = ++pluginThemeRequestGeneration
    const response = await api<PluginThemesResponse>('/plugins/themes')
    // A public/suspended context or a newer directory request must win.
    if (context !== pluginContextGeneration || request !== pluginThemeRequestGeneration) return false
    pluginThemeListRevision += 1
    pluginThemes.value = (response.themes || []).filter(theme => theme.schema_version === 2 || theme.schema_version === 3)
    if (pluginThemeSuspended) return false
    const selected = selectedPluginTheme()
    if (selected) {
      applyPluginVars(selected)
    } else if (pluginThemeId.value) {
      clearPluginTheme()
    } else {
      applyPluginVars(undefined)
    }
    return true
  }

  async function loadPluginThemes(): Promise<void> {
    await loadPluginThemesResult()
  }

  function applyPluginTheme(id: string | null) {
    const next = id || ''
    pluginSelectionEpoch += 1
    pluginThemeSafeMode = false
    pluginThemeSuspended = false
    pluginContextGeneration += 1
    pluginThemeId.value = next
    if (next) localStorage.setItem(PLUGIN_THEME_KEY, next)
    else localStorage.removeItem(PLUGIN_THEME_KEY)
    applyPluginVars(selectedPluginTheme())
  }

  function clearPluginTheme() {
    pluginSelectionEpoch += 1
    pluginThemeSafeMode = false
    pluginThemeId.value = ''
    localStorage.removeItem(PLUGIN_THEME_KEY)
    clearPluginVars()
  }

  /**
   * Enabling a theme plugin should show that theme immediately, not just list
   * it. This is an automatic path: it must never leave safe mode, un-suspend a
   * public page, or overwrite a selection the user made while it was waiting.
   */
  async function applyThemesFromPlugin(pluginId: string): Promise<PluginTheme | null> {
    const id = String(pluginId || '').trim()
    if (!id) return null
    if (pluginThemeSuspended || pluginThemeSafeMode) return null
    const context = pluginContextGeneration
    const epoch = pluginSelectionEpoch
    let loaded = false
    try {
      loaded = await loadPluginThemesResult()
    } catch {
      // Enabling succeeded; a failed directory refresh is not an enable failure.
      return null
    }
    if (
      !loaded
      || context !== pluginContextGeneration
      || epoch !== pluginSelectionEpoch
      || pluginThemeSuspended
      || pluginThemeSafeMode
    ) return null
    const theme = pluginThemes.value.find(item => item.plugin_id === id)
    if (!theme) return null
    pluginSelectionEpoch += 1
    pluginThemeId.value = theme.id
    localStorage.setItem(PLUGIN_THEME_KEY, theme.id)
    applyPluginVars(theme)
    return theme
  }

  function suspendPluginTheme() {
    pluginSelectionEpoch += 1
    pluginContextGeneration += 1
    pluginThemeSuspended = true
    clearPluginVars()
  }

  function restorePluginTheme() {
    if (pluginThemeSafeMode) return
    pluginContextGeneration += 1
    pluginThemeSuspended = false
    applyPluginVars(selectedPluginTheme())
  }

  return {
    current,
    skin,
    ornaments,
    effects,
    iconStyle,
    themePanelOpen,
    builtinSkins,
    naiveTheme,
    overrides,
    pluginThemes,
    pluginThemeId,
    pluginThemeError,
    apply,
    toggle,
    applySkin,
    setOrnaments,
    setEffects,
    setIconStyle,
    openThemePanel,
    closeThemePanel,
    toggleThemePanel,
    loadPluginThemes,
    applyPluginTheme,
    applyThemesFromPlugin,
    clearPluginTheme,
    suspendPluginTheme,
    restorePluginTheme,
  }
}