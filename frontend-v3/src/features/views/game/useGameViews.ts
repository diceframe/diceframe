import { onBeforeUnmount, ref, watch } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import { viewsApi } from '../api'
import type { ViewSurfaceProjection } from '../types'
import { useGameViewsRevision } from './gameViewsBus'

interface SharedEntry {
  key: string
  promise: Promise<ViewSurfaceProjection[]>
}

// One shared full-game fetch per (gameKey, language, revision) so multiple
// mounted surface hosts (action_bar, ledger_card, character_sheet_block,
// choice_dialog) coalesce into a single GET /views call instead of amplifying
// sandbox execution 4x per refresh.
const sharedFetches = new Map<string, SharedEntry>()

function fetchSharedSurfaces(
  gameKey: string,
  language: string,
  revision: number,
  force = false,
): Promise<ViewSurfaceProjection[]> {
  const key = `${gameKey}\0${language}\0${revision}`
  const existing = sharedFetches.get(gameKey)
  if (!force && existing && existing.key === key) {
    return existing.promise
  }
  const promise = viewsApi.gameViews(gameKey, { language })
    .then(res => (res?.ok === false ? [] : (res?.surfaces || [])))
    .catch(() => [])
  sharedFetches.set(gameKey, { key, promise })
  return promise
}

/** Clear shared per-game view cache (primarily for tests). */
export function clearGameViewsCache(gameKey?: string): void {
  if (gameKey === undefined) {
    sharedFetches.clear()
  } else {
    sharedFetches.delete(gameKey)
  }
}

/** Load one game surface projection; failures fail closed to an empty list. */
export function useGameViews(gameKeySource: () => string, surface: string) {
  const { locale } = useAppLocale()
  const surfaces = ref<ViewSurfaceProjection[]>([])
  const loading = ref(false)
  let seq = 0
  const revision = useGameViewsRevision(() => String(gameKeySource() || ''))

  async function load(force = false) {
    const gameKey = String(gameKeySource() || '')
    if (!gameKey) {
      seq += 1
      loading.value = false
      surfaces.value = []
      return
    }
    const current = ++seq
    loading.value = true
    try {
      const all = await fetchSharedSurfaces(
        gameKey,
        String(locale.value || ''),
        revision.value,
        force,
      )
      if (current !== seq) return
      surfaces.value = all.filter(item => item.surface === surface)
    } catch {
      if (current === seq) surfaces.value = []
    } finally {
      if (current === seq) loading.value = false
    }
  }

  function refresh() {
    return load(true)
  }

  watch(
    [
      () => String(gameKeySource() || ''),
      () => String(locale.value || ''),
      revision,
    ],
    () => {
      void load(false)
    },
    { immediate: true },
  )

  onBeforeUnmount(() => {
    seq += 1
  })

  return { surfaces, loading, refresh }
}
