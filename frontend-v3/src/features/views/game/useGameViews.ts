import { ref, watch } from 'vue'
import { viewsApi } from '../api'
import type { ViewSurfaceProjection } from '../types'

/** Load one game surface projection; failures fail closed to an empty list. */
export function useGameViews(gameKeySource: () => string, surface: string) {
  const surfaces = ref<ViewSurfaceProjection[]>([])
  const loading = ref(false)
  let seq = 0

  async function refresh() {
    const gameKey = String(gameKeySource() || '')
    if (!gameKey) {
      surfaces.value = []
      return
    }
    const current = ++seq
    loading.value = true
    try {
      const res = await viewsApi.gameViews(gameKey, { surface })
      if (current !== seq) return
      surfaces.value = res?.ok === false ? [] : (res?.surfaces || [])
    } catch {
      if (current === seq) surfaces.value = []
    } finally {
      if (current === seq) loading.value = false
    }
  }

  watch(() => String(gameKeySource() || ''), () => {
    void refresh()
  }, { immediate: true })

  return { surfaces, loading, refresh }
}
