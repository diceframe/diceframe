import { ref, watch } from 'vue'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import type { TacticalSceneProjection } from '@/api/types'
import { buildProceduralMapCacheKey, extractProceduralMapSpec, prepareSkin, renderProceduralBattlemapUrl } from './proceduralMapRenderer'
import { resolveTacticalBackgroundUrl, tacticalTokenTextureAssetPath } from './tacticalBackground'

/**
 * Resolves async board artwork (scene background + token portraits) for the
 * tactical board, dropping late responses from superseded scenes/games.
 */
export function useTacticalBoardAssets(
  scene: () => TacticalSceneProjection | null,
  gameKey: () => string,
  ruleId: () => string | undefined = () => undefined,
) {
  const resolvedBgUrl = ref('')
  const tokenPortraits = ref<Record<string, string>>({})
  let bgResolveSeq = 0
  let tokenPortraitSeq = 0
  let tokenPortraitGameKey = ''

  watch(
    () => {
      const current = scene()
      const spec = extractProceduralMapSpec(current)
      return [
        current?.canonical_id || '',
        current?.background?.asset_id || '',
        current?.background?.source_path || '',
        spec ? buildProceduralMapCacheKey(spec) : '',
        gameKey(), ruleId(),
      ]
    },
    async (_, __, onCleanup) => {
      onCleanup(() => { bgResolveSeq++ })
      const seq = ++bgResolveSeq
      const current = scene()
      const background = current?.background || null
      const key = gameKey()
      let url: string
      try {
        url = await resolveTacticalBackgroundUrl(key, background)
      } catch { url = '' }
      if (seq !== bgResolveSeq) return
      if (!url && current) {
        resolvedBgUrl.value = renderProceduralBattlemapUrl(current, ruleId())
        if (await prepareSkin(current, ruleId()) && seq === bgResolveSeq) {
          resolvedBgUrl.value = renderProceduralBattlemapUrl(current, ruleId())
        }
        return
      }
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
        const sourcePath = String(tex.source_path || '')
        const path = tacticalTokenTextureAssetPath(key, tex as { asset_id?: string; source_path?: string })
        if (path) {
          try {
            const url = await resolveAuthBlobUrl(path)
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
