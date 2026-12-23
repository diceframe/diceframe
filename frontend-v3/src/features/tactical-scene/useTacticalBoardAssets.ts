import { ref, watch } from 'vue'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import type { TacticalSceneProjection } from '@/api/types'
import { resolveTacticalBackgroundUrl } from './tacticalBackground'

/**
 * Resolves async board artwork (scene background + token portraits) for the
 * tactical board, dropping late responses from superseded scenes/games.
 */
export function useTacticalBoardAssets(
  scene: () => TacticalSceneProjection | null,
  gameKey: () => string,
) {
  const resolvedBgUrl = ref('')
  const tokenPortraits = ref<Record<string, string>>({})
  let bgResolveSeq = 0
  let tokenPortraitSeq = 0
  let tokenPortraitGameKey = ''

  watch(
    () => [scene()?.background?.asset_id, scene()?.background?.source_path, gameKey()],
    async () => {
      const seq = ++bgResolveSeq
      const background = scene()?.background || null
      const key = gameKey()
      resolvedBgUrl.value = ''
      let url: string
      try {
        url = await resolveTacticalBackgroundUrl(key, background)
      } catch { url = '' }
      if (seq !== bgResolveSeq) return
      resolvedBgUrl.value = url
    },
    { immediate: true },
  )

  watch(
    () => [scene()?.placeables?.tokens, gameKey()],
    async () => {
      const seq = ++tokenPortraitSeq
      const map = scene()?.placeables?.tokens || {}
      const key = gameKey()
      if (key !== tokenPortraitGameKey) {
        tokenPortraitGameKey = key
        tokenPortraits.value = {}
      }
      const next: Record<string, string> = {}
      for (const tok of Object.values(map)) {
        if (seq !== tokenPortraitSeq) return
        const tex = (tok as unknown as Record<string, unknown>).texture as Record<string, unknown> | null | undefined
        if (!tex || typeof tex !== 'object') continue
        const assetId = String(tex.asset_id || '')
        const sourcePath = String(tex.source_path || '')
        if (assetId && key) {
          try {
            const url = await resolveAuthBlobUrl(`/games/${encodeURIComponent(key)}/generated-images/${encodeURIComponent(assetId)}`)
            if (seq !== tokenPortraitSeq) return
            next[tok.canonical_id] = url
            continue
          } catch { /* fallback */ }
        }
        if (sourcePath.startsWith('http') || sourcePath.startsWith('/')) next[tok.canonical_id] = sourcePath
      }
      if (seq !== tokenPortraitSeq) return
      tokenPortraits.value = next
    },
    { immediate: true },
  )

  return { resolvedBgUrl, tokenPortraits }
}
