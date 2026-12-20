import { readonly, ref } from 'vue'
import { systemApi, type UiPreferencesPayload } from '@/api/modules/system'
import {
  onThemePreferenceChange,
  setEffects,
  setIconStyle,
  setOrnaments,
  type IconStyle,
  type ThemePreferenceMutation,
  type VisualEffects,
} from '@/lib/theme'

const DOCK_WIDTH_MIN = 280
const DOCK_WIDTH_MAX = 560

export interface UiPreferencesState {
  dock_side: 'left' | 'right'
  dock_width: number
  ornaments_enabled: boolean
  motion_level: VisualEffects
  badge_style: 'emblem' | 'illustrated'
  completed_tours: string[]
  setup_wizard_done_at: string
}

export interface UiPreferencesClient {
  get: () => Promise<{ ok?: boolean; preferences?: UiPreferencesPayload }>
  update: (patch: UiPreferencesPayload) => Promise<{ ok?: boolean; preferences?: UiPreferencesPayload }>
}

const DEFAULT_PREFS: UiPreferencesState = {
  dock_side: 'left',
  dock_width: 340,
  ornaments_enabled: true,
  motion_level: 'full',
  badge_style: 'emblem',
  completed_tours: [],
  setup_wizard_done_at: '',
}

const state = ref<UiPreferencesState>({ ...DEFAULT_PREFS, completed_tours: [] })
const synced = ref(false)
let bridgeInstalled = false
let unregisterThemeBridge: (() => void) | null = null
let activeClient: UiPreferencesClient = {
  get: () => systemApi.uiPreferences(),
  update: (patch) => systemApi.updateUiPreferences(patch),
}

export function iconStyleToBadgeStyle(style: IconStyle): 'emblem' | 'illustrated' {
  return style === 'painterly' ? 'illustrated' : 'emblem'
}

export function badgeStyleToIconStyle(style: unknown): IconStyle | null {
  if (style === 'illustrated') return 'painterly'
  if (style === 'emblem') return 'etched'
  return null
}

/**
 * Normalize a partial patch strictly to the keys and bounds accepted by
 * `src/webui/ui_preferences_store.py`.
 */
export function sanitizeUiPreferencesPatch(raw: UiPreferencesPayload): UiPreferencesPayload {
  const patch: UiPreferencesPayload = {}
  if (raw.dock_side === 'left' || raw.dock_side === 'right') {
    patch.dock_side = raw.dock_side
  }
  if (typeof raw.dock_width === 'number' && Number.isFinite(raw.dock_width)) {
    patch.dock_width = Math.min(DOCK_WIDTH_MAX, Math.max(DOCK_WIDTH_MIN, Math.round(raw.dock_width)))
  }
  if (typeof raw.ornaments_enabled === 'boolean') {
    patch.ornaments_enabled = raw.ornaments_enabled
  }
  if (raw.motion_level === 'full' || raw.motion_level === 'low') {
    patch.motion_level = raw.motion_level
  }
  if (raw.badge_style === 'emblem' || raw.badge_style === 'illustrated') {
    patch.badge_style = raw.badge_style
  }
  if (Array.isArray(raw.completed_tours)) {
    const clean = Array.from(
      new Set(raw.completed_tours.filter((s): s is string => typeof s === 'string').map(s => s.trim().slice(0, 64)).filter(Boolean)),
    ).slice(0, 32)
    patch.completed_tours = clean
  }
  if (typeof raw.setup_wizard_done_at === 'string') {
    patch.setup_wizard_done_at = raw.setup_wizard_done_at.trim().slice(0, 64)
  }
  return patch
}

function applyServerPreferences(prefs: UiPreferencesPayload) {
  const clean = sanitizeUiPreferencesPatch(prefs)
  state.value = {
    ...state.value,
    ...clean,
    completed_tours: clean.completed_tours ? [...clean.completed_tours] : [...state.value.completed_tours],
  }
  if (typeof clean.ornaments_enabled === 'boolean') {
    setOrnaments(clean.ornaments_enabled, { silent: true })
  }
  if (clean.motion_level) {
    setEffects(clean.motion_level, { silent: true })
  }
  const mappedIcon = badgeStyleToIconStyle(clean.badge_style)
  if (mappedIcon) {
    setIconStyle(mappedIcon, { silent: true })
  }
}

function mapThemeMutationToPatch(mutation: ThemePreferenceMutation): UiPreferencesPayload {
  const patch: UiPreferencesPayload = {}
  if (typeof mutation.ornaments === 'boolean') patch.ornaments_enabled = mutation.ornaments
  if (mutation.effects === 'full' || mutation.effects === 'low') patch.motion_level = mutation.effects
  if (mutation.iconStyle) patch.badge_style = iconStyleToBadgeStyle(mutation.iconStyle)
  return patch
}

export async function pushUiPreferences(
  rawPatch: UiPreferencesPayload,
  client: UiPreferencesClient = activeClient,
): Promise<boolean> {
  const patch = sanitizeUiPreferencesPatch(rawPatch)
  if (!Object.keys(patch).length) return false
  state.value = {
    ...state.value,
    ...patch,
    completed_tours: patch.completed_tours ? [...patch.completed_tours] : [...state.value.completed_tours],
  }
  try {
    const res = await client.update(patch)
    if (res?.preferences) {
      applyServerPreferences(res.preferences)
    }
    return true
  } catch {
    // Non-owner sessions (403) or offline servers degrade gracefully to localStorage.
    return false
  }
}

export async function syncUiPreferencesFromServer(
  client: UiPreferencesClient = activeClient,
): Promise<boolean> {
  ensureThemeSyncBridge()
  try {
    const res = await client.get()
    if (res?.preferences) {
      applyServerPreferences(res.preferences)
    }
    synced.value = true
    return true
  } catch {
    return false
  }
}

export function ensureThemeSyncBridge() {
  if (bridgeInstalled) return
  bridgeInstalled = true
  unregisterThemeBridge = onThemePreferenceChange((mutation) => {
    const patch = mapThemeMutationToPatch(mutation)
    if (Object.keys(patch).length) {
      void pushUiPreferences(patch)
    }
  })
}

export function resetUiPreferencesForTest(client?: UiPreferencesClient) {
  unregisterThemeBridge?.()
  unregisterThemeBridge = null
  bridgeInstalled = false
  synced.value = false
  state.value = { ...DEFAULT_PREFS, completed_tours: [] }
  activeClient = client ?? {
    get: () => systemApi.uiPreferences(),
    update: (patch) => systemApi.updateUiPreferences(patch),
  }
}

export function useUiPreferences() {
  ensureThemeSyncBridge()
  return {
    preferences: readonly(state),
    synced: readonly(synced),
    syncFromServer: () => syncUiPreferencesFromServer(),
    updatePreferences: (patch: UiPreferencesPayload) => pushUiPreferences(patch),
  }
}
