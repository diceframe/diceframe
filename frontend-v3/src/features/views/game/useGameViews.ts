import { onBeforeUnmount, ref, watch } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import { viewsApi } from '../api'
import type { ViewSurfaceProjection } from '../types'
import { useGameViewsRevision } from './gameViewsBus'

/** Load one game surface projection; failures fail closed to an empty list. */
export function useGameViews(gameKeySource: () => string, surface: string) {
  const { locale } = useAppLocale()
  const surfaces = ref<ViewSurfaceProjection[]>([])
  const loading = ref(false)
  let seq = 0

  async function refresh() {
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
      const res = await viewsApi.gameViews(gameKey, {
        surface,
        language: String(locale.value || ''),
      })
      if (current !== seq) return
      surfaces.value = res?.ok === false ? [] : (res?.surfaces || [])
    } catch {
      if (current === seq) surfaces.value = []
    } finally {
      if (current === seq) loading.value = false
    }
  }

  const revision = useGameViewsRevision(() => String(gameKeySource() || ''))
  watch(
    [
      () => String(gameKeySource() || ''),
      () => String(locale.value || ''),
      revision,
    ],
    () => {
      void refresh()
    },
    { immediate: true },
  )

  onBeforeUnmount(() => {
    seq += 1
  })

  return { surfaces, loading, refresh }
}
