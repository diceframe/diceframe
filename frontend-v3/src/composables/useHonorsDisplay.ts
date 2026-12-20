import { computed, ref } from 'vue'
import { systemApi } from '@/api/endpoints'
import type {
  HonorsActiveCredential,
  HonorsBadgeDefinition,
  HonorsStateResponse,
} from '@/features/honors/badgeArtwork'

const SHOW_HONORS_KEY = 'df_v3_show_honors_in_play'
const LEGACY_SHOW_KEY = 'diceframe:honors:showInPlay'

function readInitialShowInPlay(): boolean {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return true
    const stored = window.localStorage.getItem(SHOW_HONORS_KEY)
    if (stored !== null) return stored !== '0' && stored !== 'false'
    const legacy = window.localStorage.getItem(LEGACY_SHOW_KEY)
    return legacy === null ? true : legacy !== 'false' && legacy !== '0'
  } catch {
    return true
  }
}

const activeCredential = ref<HonorsActiveCredential | null>(null)
const honorCatalog = ref<HonorsBadgeDefinition[]>([])
const showHonorsInPlay = ref<boolean>(readInitialShowInPlay())
let loadPromise: Promise<void> | null = null
let loaded = false

export function syncHonorsDisplay(state: {
  active?: HonorsActiveCredential | null
  catalog?: HonorsBadgeDefinition[]
}): void {
  activeCredential.value = state.active || null
  if (state.catalog?.length) honorCatalog.value = state.catalog
  loaded = true
}

export function setShowHonorsInPlay(value: boolean): void {
  showHonorsInPlay.value = value
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(SHOW_HONORS_KEY, value ? '1' : '0')
    }
  } catch {
    /* ignore storage errors */
  }
}

export function ensureHonorsLoaded(): Promise<void> {
  if (loaded) return Promise.resolve()
  if (loadPromise) return loadPromise
  loadPromise = systemApi.honorsState()
    .then((res) => {
      const state = res as unknown as HonorsStateResponse
      syncHonorsDisplay({ active: state.active, catalog: state.catalog })
    })
    .catch(() => {
      /* fail silently when offline or guest */
    })
    .finally(() => {
      loadPromise = null
    })
  return loadPromise
}

export function resetHonorsDisplayForTest(): void {
  activeCredential.value = null
  honorCatalog.value = []
  showHonorsInPlay.value = true
  loaded = false
  loadPromise = null
}

const featuredBadge = computed<HonorsBadgeDefinition | null>(() => {
  const active = activeCredential.value
  if (!active || !active.badges?.length) return null
  const targetId = active.featured_badge_id || active.badges[0]
  if (!targetId) return null
  return (
    honorCatalog.value.find(item => item.id === targetId) || {
      id: targetId,
      shape: 'coin',
      wall_mode: 'listed',
      theme: 'bronze',
      name: { 'zh-CN': targetId, en: targetId },
    }
  )
})

const equippedPlayBadge = computed<HonorsBadgeDefinition | null>(() =>
  showHonorsInPlay.value ? featuredBadge.value : null,
)

export function useHonorsDisplay() {
  return {
    activeCredential,
    honorCatalog,
    showHonorsInPlay,
    featuredBadge,
    equippedPlayBadge,
    ensureHonorsLoaded,
    syncHonorsDisplay,
    setShowHonorsInPlay,
  }
}
