import type { Ref } from 'vue'
import type { TownSaveData, TownUiTheme } from '../types'

const STORAGE_KEY = 'diceframe_town_saves_v1'
const UI_SCALE_KEY = 'diceframe_town_ui_scale_v1'
const UI_THEME_KEY = 'diceframe_town_ui_theme_v1'
const ONBOARDING_KEY = 'diceframe_town_onboarding_dismissed_v1'

export function loadUiTheme(): TownUiTheme {
  try {
    const raw = localStorage.getItem(UI_THEME_KEY)
    if (raw === 'parchment' || raw === 'obsidian') return raw
  } catch {
    // Ignore storage errors
  }
  return 'obsidian'
}

export function saveUiTheme(next: TownUiTheme) {
  try {
    localStorage.setItem(UI_THEME_KEY, next)
  } catch {
    // Ignore storage errors
  }
}

export function loadOnboardingDismissed(): boolean {
  try {
    return localStorage.getItem(ONBOARDING_KEY) === '1'
  } catch {
    return false
  }
}

export function saveOnboardingDismissed() {
  try {
    localStorage.setItem(ONBOARDING_KEY, '1')
  } catch {
    // Ignore storage errors
  }
}

export function loadUiScale(): number {
  try {
    const raw = Number(localStorage.getItem(UI_SCALE_KEY))
    if (Number.isFinite(raw) && raw >= 0.75 && raw <= 1.35) return Math.round(raw * 100) / 100
  } catch {
    // Ignore storage errors
  }
  return 1
}

export function saveUiScale(clamped: number) {
  try {
    localStorage.setItem(UI_SCALE_KEY, String(clamped))
  } catch {
    // Ignore storage errors
  }
}

export function loadPersistedSaves(): TownSaveData[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

export function writePersistedSaves(saves: TownSaveData[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(saves))
  } catch {
    // Ignore localStorage quota failures
  }
}

export function buildSceneVisualSig(town: TownSaveData): string {
  const npcSig = (town.npcs ?? [])
    .map((n) => `${n.id}:${n.spriteSheetUrl || ''}`)
    .join(',')
  const propSig = (town.decorProps ?? [])
    .map((p) => `${p.id}:${p.kind || ''}:${Math.round(p.x)}:${Math.round(p.y)}:${p.rotY || 0}:${p.zoneId || ''}`)
    .join(',')
  return [
    town.id,
    town.themeId || '',
    town.seed || '',
    town.hd2dTopology || '',
    town.activeZoneId || 'main',
    town.scenarioKind || '',
    town.battleRoyale?.tideRing ?? '',
    town.werewolfGame?.round ?? '',
    town.werewolfGame?.phase ?? '',
    npcSig,
    propSig,
  ].join('|')
}

export interface SaveMirrorDeps {
  saves: Ref<TownSaveData[]>
  serverOnline: { value: boolean }
}

export function createSaveMirror(deps: SaveMirrorDeps) {
  let persistTimer: number | null = null

  function schedulePersistSaves(immediate = false) {
    if (persistTimer !== null) {
      window.clearTimeout(persistTimer)
      persistTimer = null
    }
    const flush = () => {
      // Only mirror recent 3 saves locally to avoid multi-megabyte JSON.stringify stutter on every dialogue tick
      const compact = deps.saves.value.slice(0, 3)
      writePersistedSaves(compact)
    }
    if (immediate) {
      flush()
      return
    }
    persistTimer = window.setTimeout(() => {
      persistTimer = null
      const ric = (window as unknown as { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => void }).requestIdleCallback
      if (typeof ric === 'function') {
        ric(flush, { timeout: 2000 })
      } else {
        flush()
      }
    }, 3000)
  }

  function persistLocalMirror(town: TownSaveData | null, immediate = false) {
    if (!town) return
    const idx = deps.saves.value.findIndex(s => s.id === town.id)
    if (idx >= 0) deps.saves.value[idx] = town
    else deps.saves.value.unshift(town)
    // When server is online, defer localStorage mirror to idle background so dialogue ticks never block main thread
    if (!deps.serverOnline.value || immediate) {
      schedulePersistSaves(immediate)
    } else {
      schedulePersistSaves(false)
    }
  }

  return { schedulePersistSaves, persistLocalMirror }
}
