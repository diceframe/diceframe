import { api, apiBlob } from '@/api/client'
import { fileToRawBase64 } from '@/lib/browser'
import type { CharacterPortrait, SceneImageRef } from '@/api/types'

export const MAX_SCENE_IMAGE_BYTES = 8 * 1024 * 1024
export const SCENE_IMAGE_ACCEPT = 'image/jpeg,image/png,image/webp'

const BUILTIN_MAP: Record<string, string> = {
  dnd5e: '/shared-assets/ui/campaign-mountain-city.jpg',
  dnd2024_srd: '/shared-assets/ui/campaign-mountain-city.jpg',
  ashen_throne: '/shared-assets/ui/dnd-ashen-throne.webp',
  moonlit_ruins: '/shared-assets/ui/campaign-moonlit-ruins.jpg',
  mountain_city: '/shared-assets/ui/campaign-mountain-city.jpg',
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

export function builtinSceneImageUrl(id?: string | null, fallbackRuleId = ''): string {
  const key = (id || '').trim()
  if (key && BUILTIN_MAP[key]) return BUILTIN_MAP[key]!
  const r = (fallbackRuleId || '').toLowerCase()
  if (r.includes('coc')) return BUILTIN_MAP.freeform_coc!
  if (r.includes('cyber')) return BUILTIN_MAP.freeform_cyberpunk!
  if (r.includes('wuxia')) return BUILTIN_MAP.freeform_wuxia!
  if (r.includes('tavern')) return BUILTIN_MAP.tavern_free!
  if (r.includes('dnd') || r.includes('5e') || r.includes('2024')) return BUILTIN_MAP.dnd5e!
  return BUILTIN_MAP.freeform_fantasy!
}

const GAME_SCENE_CACHE_LIMIT = 48
const GENERIC_ASSET_CACHE_LIMIT = 80
interface CacheEntry {
  signature: string
  url: string
  touchedAt: number
}
const gameSceneCache = new Map<string, CacheEntry>()
const gameScenePending = new Map<string, Promise<string>>()
const genericAssetCache = new Map<string, { url: string; touchedAt: number }>()
const genericAssetPending = new Map<string, Promise<string>>()

export function revokeSceneImageUrl(url: string): void {
  if (url.startsWith('blob:')) URL.revokeObjectURL(url)
}

function evictGameSceneCache() {
  while (gameSceneCache.size > GAME_SCENE_CACHE_LIMIT) {
    const oldest = [...gameSceneCache.entries()].sort(([, a], [, b]) => a.touchedAt - b.touchedAt)[0]
    if (!oldest) return
    gameSceneCache.delete(oldest[0])
    revokeSceneImageUrl(oldest[1].url)
  }
}

function encodeAssetPath(path: string): string {
  return path.split('/').filter(Boolean).map(encodeURIComponent).join('/')
}

function evictGenericAssetCache() {
  while (genericAssetCache.size > GENERIC_ASSET_CACHE_LIMIT) {
    const oldest = [...genericAssetCache.entries()].sort(([, a], [, b]) => a.touchedAt - b.touchedAt)[0]
    if (!oldest) return
    genericAssetCache.delete(oldest[0])
    revokeSceneImageUrl(oldest[1].url)
  }
}

export async function resolveAuthBlobUrl(apiPath: string): Promise<string> {
  const cached = genericAssetCache.get(apiPath)
  if (cached) {
    cached.touchedAt = Date.now()
    return cached.url
  }
  const pending = genericAssetPending.get(apiPath)
  if (pending) return pending
  const req = apiBlob(apiPath)
    .then(async (res) => {
      const url = URL.createObjectURL(await res.blob())
      genericAssetCache.set(apiPath, { url, touchedAt: Date.now() })
      evictGenericAssetCache()
      return url
    })
    .finally(() => {
      genericAssetPending.delete(apiPath)
    })
  genericAssetPending.set(apiPath, req)
  return req
}

export async function resolveSceneImageUrl(reference: SceneImageRef | null | undefined, fallbackRuleId = ''): Promise<string> {
  if (!reference) return builtinSceneImageUrl('', fallbackRuleId)
  if (reference.kind === 'builtin') return builtinSceneImageUrl(reference.id, fallbackRuleId)
  let path = ''
  if (reference.kind === 'upload' && reference.asset_id) {
    path = `/scene-images/${encodeURIComponent(reference.asset_id)}`
  } else if (reference.kind === 'generated' && reference.asset_id) {
    path = `/generated-images/${encodeURIComponent(reference.asset_id)}`
  } else if (reference.kind === 'plugin' && reference.plugin_id && reference.path) {
    path = `/plugins/assets/${encodeURIComponent(reference.plugin_id)}/${encodeAssetPath(reference.path)}`
  }
  if (!path) return builtinSceneImageUrl('', fallbackRuleId)
  try {
    const response = await apiBlob(path)
    return URL.createObjectURL(await response.blob())
  } catch {
    return builtinSceneImageUrl('', fallbackRuleId)
  }
}

/**
 * Portrait image fetch path. With a gameKey, local upload/generated art is read
 * through the game-scoped routes that share seats (and P2P guests) can access;
 * global `/avatars` / `/generated-images` routes reject share seats with 401.
 * Plugin refs stay for pre-materialization previews only (owner previews).
 */
export function gamePortraitAssetPath(
  gameKey: string,
  portrait: CharacterPortrait | null | undefined,
): string {
  if (!portrait || !portrait.kind) return ''
  const game = gameKey.trim() ? `/games/${encodeURIComponent(gameKey.trim())}` : ''
  if (portrait.kind === 'upload' && portrait.asset_id) {
    return game
      ? `${game}/avatars/${encodeURIComponent(portrait.asset_id)}`
      : `/avatars/${encodeURIComponent(portrait.asset_id)}`
  }
  if (portrait.kind === 'generated' && portrait.asset_id) {
    return game
      ? `${game}/generated-images/${encodeURIComponent(portrait.asset_id)}`
      : `/generated-images/${encodeURIComponent(portrait.asset_id)}`
  }
  if (portrait.kind === 'plugin' && portrait.plugin_id && portrait.path) {
    return `/plugins/assets/${encodeURIComponent(portrait.plugin_id)}/${encodeAssetPath(portrait.path)}`
  }
  return ''
}

export async function resolveGameSceneImageUrl(
  gameKey: string,
  fallbackRuleId = '',
  overviewReference?: SceneImageRef | null,
): Promise<string> {
  if (overviewReference !== undefined) {
    if (!overviewReference || overviewReference.kind === 'builtin') {
      return builtinSceneImageUrl(overviewReference?.id, fallbackRuleId)
    }
    const signature = JSON.stringify({ reference: overviewReference, fallbackRuleId })
    const cached = gameSceneCache.get(gameKey)
    if (cached?.signature === signature) {
      cached.touchedAt = Date.now()
      return cached.url
    }
    const pendingKey = `${gameKey}\u0000${signature}`
    const pending = gameScenePending.get(pendingKey)
    if (pending) return pending
    // A persisted game scene image is always served by its game-scoped route so
    // share seats never hit global /scene-images or /generated-images (401).
    const request = apiBlob(`/games/${encodeURIComponent(gameKey)}/scene-image`)
      .then(async (res) => URL.createObjectURL(await res.blob()))
      .then((url) => {
        const prev = gameSceneCache.get(gameKey)
        if (prev && prev.url !== url) revokeSceneImageUrl(prev.url)
        gameSceneCache.set(gameKey, { signature, url, touchedAt: Date.now() })
        evictGameSceneCache()
        return url
      })
      .finally(() => {
        gameScenePending.delete(pendingKey)
      })
    gameScenePending.set(pendingKey, request)
    return request
  }
  return builtinSceneImageUrl('', fallbackRuleId)
}

export function pruneGameSceneImageCache(activeGameKeys: Iterable<string>): void {
  const active = new Set(activeGameKeys)
  for (const [key, entry] of gameSceneCache) {
    if (active.has(key)) continue
    gameSceneCache.delete(key)
    revokeSceneImageUrl(entry.url)
  }
}

export async function fileToBase64(file: File): Promise<string> {
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
    throw new Error('Unsupported image format (JPEG/PNG/WEBP)')
  }
  if (file.size > MAX_SCENE_IMAGE_BYTES) {
    throw new Error('Image exceeds 8MB limit')
  }
  return fileToRawBase64(file, MAX_SCENE_IMAGE_BYTES)
}

export async function uploadSceneImage(file: File): Promise<SceneImageRef> {
  const result = await api<{ ok: boolean; error?: string; scene_image?: SceneImageRef }>('/scene-images', {
    method: 'POST',
    body: JSON.stringify({ file_data: await fileToBase64(file), file_name: file.name }),
  })
  if (!result.ok || !result.scene_image) throw new Error(result.error || 'Upload failed')
  return result.scene_image
}

export const BUILTIN_COVER_CHOICES: Array<{ id: string; url: string }> = [
  { id: 'dnd5e', url: BUILTIN_MAP.dnd5e! },
  { id: 'mountain_city', url: BUILTIN_MAP.mountain_city! },
  { id: 'moonlit_ruins', url: BUILTIN_MAP.moonlit_ruins! },
  { id: 'freeform_fantasy', url: BUILTIN_MAP.freeform_fantasy! },
  { id: 'freeform_coc', url: BUILTIN_MAP.freeform_coc! },
  { id: 'freeform_coc_harbor', url: BUILTIN_MAP.freeform_coc_harbor! },
  { id: 'freeform_cyberpunk', url: BUILTIN_MAP.freeform_cyberpunk! },
  { id: 'freeform_cyberpunk_rooftops', url: BUILTIN_MAP.freeform_cyberpunk_rooftops! },
  { id: 'freeform_wuxia', url: BUILTIN_MAP.freeform_wuxia! },
  { id: 'freeform_wuxia_mountains', url: BUILTIN_MAP.freeform_wuxia_mountains! },
  { id: 'tavern_free', url: BUILTIN_MAP.tavern_free! },
]
