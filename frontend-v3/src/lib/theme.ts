import { reactive, ref } from 'vue'
import { BACKGROUND_PRESETS, backgroundPresetFor, defaultBackgroundPresetId, persistBackgroundPresetSelection, readBackgroundPresetSelection } from './backgroundPresets'

export type ThemeMode = 'dark' | 'light'
export type SkinId = 'midnight' | 'royal' | 'jade' | 'crimson' | 'cyber' | 'eldritch'
export type VisualEffects = 'full' | 'low'
export type BackgroundSlot =
  | 'atmosphere'
  | 'login'
  | 'scene-dnd5e'
  | 'scene-freeform-fantasy'
  | 'scene-freeform-coc'
  | 'scene-freeform-cyberpunk'
  | 'scene-freeform-wuxia'
  | 'scene-tavern-free'
  | 'ruins'

export interface BuiltinSkin {
  id: SkinId
  nameKey: string
  descKey: string
  swatches: [string, string, string]
}

export const BUILTIN_SKINS: readonly BuiltinSkin[] = [
  { id: 'midnight', nameKey: 'skinMidnight', descKey: 'skinMidnightHelp', swatches: ['#0b0f17', '#171e2d', '#dfa048'] },
  { id: 'royal', nameKey: 'skinRoyal', descKey: 'skinRoyalHelp', swatches: ['#0e0d1a', '#1b1830', '#8b7cf6'] },
  { id: 'jade', nameKey: 'skinJade', descKey: 'skinJadeHelp', swatches: ['#091412', '#132420', '#2ea888'] },
  { id: 'crimson', nameKey: 'skinCrimson', descKey: 'skinCrimsonHelp', swatches: ['#140c0f', '#25151a', '#e05a65'] },
  { id: 'cyber', nameKey: 'skinCyber', descKey: 'skinCyberHelp', swatches: ['#071019', '#0f2336', '#22d3ee'] },
  { id: 'eldritch', nameKey: 'skinEldritch', descKey: 'skinEldritchHelp', swatches: ['#0c1211', '#1b2623', '#c7a265'] },
]

export const BACKGROUND_OPTIONS: ReadonlyArray<{ id: BackgroundSlot; titleKey: string; descKey: string }> = [
  { id: 'login', titleKey: 'backgroundLogin', descKey: 'backgroundLoginHint' },
  { id: 'atmosphere', titleKey: 'backgroundAtmosphere', descKey: 'backgroundAtmosphereHint' },
  { id: 'scene-dnd5e', titleKey: 'backgroundRuleDnd5e', descKey: 'backgroundRuleSceneHint' },
  { id: 'scene-freeform-fantasy', titleKey: 'backgroundRuleFantasy', descKey: 'backgroundRuleSceneHint' },
  { id: 'scene-freeform-coc', titleKey: 'backgroundRuleCoc', descKey: 'backgroundRuleSceneHint' },
  { id: 'scene-freeform-cyberpunk', titleKey: 'backgroundRuleCyberpunk', descKey: 'backgroundRuleSceneHint' },
  { id: 'scene-freeform-wuxia', titleKey: 'backgroundRuleWuxia', descKey: 'backgroundRuleSceneHint' },
  { id: 'scene-tavern-free', titleKey: 'backgroundRuleTavern', descKey: 'backgroundRuleSceneHint' },
  { id: 'ruins', titleKey: 'backgroundRuins', descKey: 'backgroundRuinsHint' },
]


const BUILTIN_SCENE_URLS: Record<string, string> = {
  dnd5e: '/shared-assets/ui/campaign-mountain-city.jpg',
  ashen_throne: '/shared-assets/ui/dnd-ashen-throne.webp',
  mountain_city: '/shared-assets/ui/campaign-mountain-city.jpg',
  moonlit_ruins: '/shared-assets/ui/campaign-moonlit-ruins.jpg',
  dark_fantasy: '/shared-assets/ui/dark-fantasy-atmosphere.jpg',
  freeform_fantasy: '/shared-assets/ui/rules/rule-freeform-fantasy.webp',
  freeform_coc: '/shared-assets/ui/rules/rule-freeform-coc.webp',
  freeform_coc_harbor: '/shared-assets/ui/rules/rule-freeform-coc-harbor.webp',
  freeform_coc_town: '/shared-assets/ui/rules/rule-freeform-coc-town.webp',
  freeform_cyberpunk: '/shared-assets/ui/rules/rule-freeform-cyberpunk.webp',
  freeform_cyberpunk_alley: '/shared-assets/ui/rules/rule-freeform-cyberpunk-alley.webp',
  freeform_cyberpunk_rooftops: '/shared-assets/ui/rules/rule-freeform-cyberpunk-rooftops.webp',
  freeform_wuxia: '/shared-assets/ui/rules/rule-freeform-wuxia.webp',
  freeform_wuxia_mountains: '/shared-assets/ui/rules/rule-freeform-wuxia-mountains.webp',
  freeform_wuxia_riverside: '/shared-assets/ui/rules/rule-freeform-wuxia-riverside.webp',
  tavern_free: '/shared-assets/ui/rules/rule-tavern-free.webp',
}

const DB_NAME = 'diceframe-local-appearance-v1'
const STORE_NAME = 'backgrounds'
const MAX_IMAGE_BYTES = 8 * 1024 * 1024
const PLUGIN_THEME_KEY = 'diceframe_plugin_theme_v3'
const LEGACY_PLUGIN_THEME_KEY = 'diceframe_plugin_theme'
const SAFE_TOKEN_NAME_RE = /^--[a-zA-Z0-9_-]+$/
const UNSAFE_TOKEN_VALUE_RE = /url\(|image-set\(|@import|expression\(|javascript:|\\/i

export interface PluginThemeEntry {
  id: string
  name?: string
  title?: string
  description?: string
  plugin_id?: string
  schema_version?: number
  target_ui?: string
  tokens?: {
    base?: Record<string, string>
    dark?: Record<string, string>
    light?: Record<string, string>
  }
  css?: string
  styles?: string[]
  stylesheets?: string[]
  [key: string]: unknown
}

export function isV3CompatibleTheme(theme: PluginThemeEntry | null | undefined): boolean {
  if (!theme) return false
  const target = String(theme.target_ui || '').trim().toLowerCase()
  if (target === 'v3') return true
  if (target === 'v2') return false
  return Number(theme.schema_version) >= 4
}

function normalizeThemeStylesheetUrl(raw: unknown): string | null {
  if (typeof raw !== 'string') return null
  const href = raw.trim()
  if (href.startsWith('/api/plugins/assets/')) return href
  if (href.startsWith('/plugins/assets/')) return `/api${href}`
  return null
}

const mode = ref<ThemeMode>('dark')
const skin = ref<SkinId>('midnight')
const ornaments = ref(true)
const effects = ref<VisualEffects>('full')
const pluginThemeId = ref('')
const pluginThemes = ref<PluginThemeEntry[]>([])
const pluginThemeError = ref('')
const appliedPluginVars = new Set<string>()
let appliedPluginStyleNodes: HTMLStyleElement[] = []
let pluginStyleGeneration = 0
const selectedPresets = reactive<Record<BackgroundSlot, string>>(readBackgroundPresetSelection())
const previews = reactive<Record<BackgroundSlot, string>>(
  Object.fromEntries(BACKGROUND_OPTIONS.map(o => [o.id, backgroundPresetFor(o.id, selectedPresets[o.id]).url])) as Record<BackgroundSlot, string>,
)
const customFlags = reactive<Record<BackgroundSlot, boolean>>(
  Object.fromEntries(BACKGROUND_OPTIONS.map(o => [o.id, false])) as Record<BackgroundSlot, boolean>,
)
const objectUrls = new Map<BackgroundSlot, string>()
let bgInitialized = false

export interface ThemePreferenceMutation {
  ornaments?: boolean
  effects?: VisualEffects
}

type ThemePreferenceListener = (mutation: ThemePreferenceMutation) => void
const preferenceListeners = new Set<ThemePreferenceListener>()

export function onThemePreferenceChange(listener: ThemePreferenceListener): () => void {
  preferenceListeners.add(listener)
  return () => { preferenceListeners.delete(listener) }
}

function notifyPreferenceListeners(mutation: ThemePreferenceMutation) {
  for (const listener of preferenceListeners) {
    try {
      listener(mutation)
    } catch { /* ignore listener errors */ }
  }
}

function applyDomTheme() {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  root.classList.toggle('dark', mode.value === 'dark')
  root.classList.toggle('light', mode.value === 'light')
  root.dataset.skin = skin.value
  root.dataset.ornaments = ornaments.value ? 'on' : 'off'
  root.dataset.effects = effects.value
}

function clearPluginTokenVars() {
  if (typeof document === 'undefined') return
  const style = document.documentElement.style
  for (const key of appliedPluginVars) style.removeProperty(key)
  appliedPluginVars.clear()
}

export function clearPluginThemeStyles() {
  pluginStyleGeneration += 1
  for (const node of appliedPluginStyleNodes) node.remove()
  appliedPluginStyleNodes = []
  clearPluginTokenVars()
  if (typeof document !== 'undefined') {
    document.querySelectorAll('style[data-df-plugin-theme]').forEach(el => el.remove())
    delete document.documentElement.dataset.pluginTheme
  }
}

export async function applyPluginThemeEntry(theme: PluginThemeEntry | undefined) {
  pluginThemeError.value = ''
  clearPluginThemeStyles()
  if (!theme || typeof document === 'undefined') return
  if (!isV3CompatibleTheme(theme)) {
    pluginThemeError.value = 'pluginThemeV2Incompatible'
    return
  }
  const generation = ++pluginStyleGeneration
  const rootStyle = document.documentElement.style
  if (theme.tokens) {
    const merged = {
      ...(theme.tokens.base || {}),
      ...(mode.value === 'dark' ? theme.tokens.dark || {} : theme.tokens.light || {}),
    }
    for (const [key, value] of Object.entries(merged)) {
      if (typeof value !== 'string') continue
      if (!SAFE_TOKEN_NAME_RE.test(key) || UNSAFE_TOKEN_VALUE_RE.test(value)) continue
      rootStyle.setProperty(key, value)
      appliedPluginVars.add(key)
    }
  }
  const styleNodes: HTMLStyleElement[] = []
  try {
    if (typeof theme.css === 'string' && theme.css.trim()) {
      const style = document.createElement('style')
      style.dataset.dfPluginTheme = theme.id
      style.textContent = theme.css
      styleNodes.push(style)
    }
    const rawSheets = [
      ...(Array.isArray(theme.styles) ? theme.styles : []),
      ...(Array.isArray(theme.stylesheets) ? theme.stylesheets : []),
    ]
    const seenUrls = new Set<string>()
    for (const rawHref of rawSheets) {
      const href = normalizeThemeStylesheetUrl(rawHref)
      if (!href || seenUrls.has(href)) continue
      seenUrls.add(href)
      const res = await fetch(href)
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const css = await res.text()
      if (generation !== pluginStyleGeneration) return
      const style = document.createElement('style')
      style.dataset.dfPluginTheme = theme.id
      style.textContent = css
      styleNodes.push(style)
    }
    if (generation !== pluginStyleGeneration) return
    for (const node of styleNodes) document.head.appendChild(node)
    appliedPluginStyleNodes = styleNodes
    document.documentElement.dataset.pluginTheme = theme.id
  } catch {
    if (generation === pluginStyleGeneration) {
      clearPluginThemeStyles()
      pluginThemeError.value = 'pluginThemeLoadFailed'
    }
  }
}

export function setPluginThemesCatalog(themes: PluginThemeEntry[]) {
  pluginThemes.value = themes
  if (!pluginThemeId.value) return
  const selected = themes.find(t => t.id === pluginThemeId.value)
  if (selected && isV3CompatibleTheme(selected)) void applyPluginThemeEntry(selected)
  else clearPluginTheme()
}

export function applyPluginTheme(id: string | null) {
  const next = String(id || '').trim()
  if (!next) {
    clearPluginTheme()
    return
  }
  const selected = pluginThemes.value.find(t => t.id === next)
  if (!selected || !isV3CompatibleTheme(selected)) {
    clearPluginTheme()
    if (selected) pluginThemeError.value = 'pluginThemeV2Incompatible'
    return
  }
  pluginThemeId.value = next
  try {
    localStorage.setItem(PLUGIN_THEME_KEY, next)
  } catch { /* ignore */ }
  void applyPluginThemeEntry(selected)
}

export function clearPluginTheme() {
  pluginThemeId.value = ''
  pluginThemeError.value = ''
  try {
    localStorage.removeItem(PLUGIN_THEME_KEY)
    localStorage.removeItem(LEGACY_PLUGIN_THEME_KEY)
  } catch { /* ignore */ }
  clearPluginThemeStyles()
}

export function initTheme() {
  try {
    const savedMode = localStorage.getItem('diceframe_theme_mode') || localStorage.getItem('trpg_theme')
    if (savedMode === 'light' || savedMode === 'dark') mode.value = savedMode
    const savedSkin = localStorage.getItem('diceframe_theme_skin')
    if (savedSkin && BUILTIN_SKINS.some(s => s.id === savedSkin)) skin.value = savedSkin as SkinId
    const savedPluginTheme = localStorage.getItem(PLUGIN_THEME_KEY)
    if (savedPluginTheme) pluginThemeId.value = savedPluginTheme
    const savedOrnaments = localStorage.getItem('diceframe_ornaments')
    if (savedOrnaments === 'off') ornaments.value = false
    const savedEffects = localStorage.getItem('diceframe_effects')
    if (savedEffects === 'low' || savedEffects === 'full') effects.value = savedEffects
  } catch { /* ignore */ }
  applyDomTheme()
  const savedPresets = readBackgroundPresetSelection()
  for (const opt of BACKGROUND_OPTIONS) {
    selectedPresets[opt.id] = savedPresets[opt.id]
    if (!customFlags[opt.id]) previews[opt.id] = backgroundPresetFor(opt.id, savedPresets[opt.id]).url
  }
  void initBackgrounds()
}

export function setOrnaments(next: boolean, options?: { silent?: boolean }) {
  ornaments.value = next
  try { localStorage.setItem('diceframe_ornaments', next ? 'on' : 'off') } catch { /* ignore */ }
  applyDomTheme()
  if (!options?.silent) notifyPreferenceListeners({ ornaments: next })
}

export function setEffects(next: VisualEffects, options?: { silent?: boolean }) {
  effects.value = next
  try { localStorage.setItem('diceframe_effects', next) } catch { /* ignore */ }
  applyDomTheme()
  if (!options?.silent) notifyPreferenceListeners({ effects: next })
}

export function setThemeMode(next: ThemeMode) {
  mode.value = next
  try {
    localStorage.setItem('diceframe_theme_mode', next)
    localStorage.setItem('trpg_theme', next)
  } catch { /* ignore */ }
  if (typeof document !== 'undefined') {
    document.documentElement.classList.add('theme-switching')
    applyDomTheme()
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        document.documentElement.classList.remove('theme-switching')
      })
    })
  } else {
    applyDomTheme()
  }
  if (pluginThemeId.value) {
    const selected = pluginThemes.value.find(t => t.id === pluginThemeId.value)
    if (selected && isV3CompatibleTheme(selected)) void applyPluginThemeEntry(selected)
    else clearPluginTheme()
  }
}

export function toggleThemeMode() {
  setThemeMode(mode.value === 'dark' ? 'light' : 'dark')
}

export function setSkin(next: SkinId) {
  skin.value = next
  try {
    localStorage.setItem('diceframe_theme_skin', next)
  } catch { /* ignore */ }
  clearPluginTheme()
  applyDomTheme()
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1)
    req.onupgradeneeded = () => {
      if (!req.result.objectStoreNames.contains(STORE_NAME)) req.result.createObjectStore(STORE_NAME)
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

export async function initBackgrounds() {
  if (bgInitialized || typeof indexedDB === 'undefined') return
  bgInitialized = true
  try {
    const db = await openDb()
    const tx = db.transaction(STORE_NAME, 'readonly')
    const store = tx.objectStore(STORE_NAME)
    await Promise.all(
      BACKGROUND_OPTIONS.map(
        opt =>
          new Promise<void>(resolve => {
            const req = store.get(opt.id)
            req.onsuccess = () => {
              const blob = req.result
              if (blob instanceof Blob) {
                const url = URL.createObjectURL(blob)
                objectUrls.set(opt.id, url)
                previews[opt.id] = url
                customFlags[opt.id] = true
              }
              resolve()
            }
            req.onerror = () => resolve()
          }),
      ),
    )
    db.close()
  } catch { /* ignore */ }
}

async function clearStoredBackground(slot: BackgroundSlot) {
  if (typeof indexedDB !== 'undefined') {
    try {
      const db = await openDb()
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction(STORE_NAME, 'readwrite')
        tx.objectStore(STORE_NAME).delete(slot)
        tx.oncomplete = () => resolve()
        tx.onerror = () => reject(tx.error)
      })
      db.close()
    } catch { /* ignore */ }
  }
  const prev = objectUrls.get(slot)
  if (prev) {
    URL.revokeObjectURL(prev)
    objectUrls.delete(slot)
  }
  customFlags[slot] = false
}

export async function setBackgroundImage(slot: BackgroundSlot, file: File) {
  if (file.size > MAX_IMAGE_BYTES) throw new Error('image-too-large')
  const db = await openDb()
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite')
    tx.objectStore(STORE_NAME).put(file, slot)
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
  })
  db.close()
  const prev = objectUrls.get(slot)
  if (prev) URL.revokeObjectURL(prev)
  const url = URL.createObjectURL(file)
  objectUrls.set(slot, url)
  previews[slot] = url
  customFlags[slot] = true
}

export async function selectBackgroundPreset(slot: BackgroundSlot, presetId: string) {
  const preset = backgroundPresetFor(slot, presetId)
  selectedPresets[slot] = preset.id
  persistBackgroundPresetSelection(selectedPresets)
  await clearStoredBackground(slot)
  previews[slot] = preset.url
}

export async function resetBackgroundImage(slot: BackgroundSlot) {
  selectedPresets[slot] = defaultBackgroundPresetId(slot)
  persistBackgroundPresetSelection(selectedPresets)
  await clearStoredBackground(slot)
  previews[slot] = backgroundPresetFor(slot, selectedPresets[slot]).url
}

export async function resetAllBackgroundImages() {
  await Promise.all(BACKGROUND_OPTIONS.map(o => resetBackgroundImage(o.id)))
}

const RULE_SCENE_SLOTS: Record<string, BackgroundSlot> = {
  dnd5e: 'scene-dnd5e', dnd2024_srd: 'scene-dnd5e', freeform_fantasy: 'scene-freeform-fantasy',
  freeform_coc: 'scene-freeform-coc', freeform_cyberpunk: 'scene-freeform-cyberpunk',
  freeform_wuxia: 'scene-freeform-wuxia', tavern_free: 'scene-tavern-free',
}
export function ruleScenePreviewUrl(ruleId?: string | null): string {
  return previews[RULE_SCENE_SLOTS[String(ruleId || '').trim().toLowerCase()] || 'scene-freeform-fantasy']
}

export function resolveCoverUrl(imageId?: string | null, ruleId?: string | null): string {
  const id = String(imageId || '').trim()
  if (id.startsWith('http://') || id.startsWith('https://') || id.startsWith('/')) return id
  if (id && BUILTIN_SCENE_URLS[id]) return BUILTIN_SCENE_URLS[id]
  const rule = String(ruleId || '').trim()
  if (rule === 'dnd5e') return previews['scene-dnd5e']
  if (rule === 'freeform_coc') return previews['scene-freeform-coc']
  if (rule === 'freeform_cyberpunk') return previews['scene-freeform-cyberpunk']
  if (rule === 'freeform_wuxia') return previews['scene-freeform-wuxia']
  if (rule === 'tavern_free') return previews['scene-tavern-free']
  return previews['scene-freeform-fantasy']
}

export function useThemeState() {
  return {
    mode,
    skin,
    ornaments,
    effects,
    pluginThemeId,
    pluginThemes,
    pluginThemeError,
    previews,
    customFlags,
    selectedPresets,
    backgroundPresets: BACKGROUND_PRESETS,
    skins: BUILTIN_SKINS,
    backgroundOptions: BACKGROUND_OPTIONS,
    setThemeMode,
    toggleThemeMode,
    setSkin,
    setOrnaments,
    setEffects,
    setPluginThemesCatalog,
    isV3CompatibleTheme,
    applyPluginTheme,
    clearPluginTheme,
    setBackgroundImage,
    selectBackgroundPreset,
    resetBackgroundImage,
    resetAllBackgroundImages,
    resolveCoverUrl,
    ruleScenePreviewUrl,
  }
}
