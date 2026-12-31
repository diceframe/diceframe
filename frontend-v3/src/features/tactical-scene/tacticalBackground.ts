import { resolveAuthBlobUrl } from '@/api/sceneImages'

export interface TacticalBackgroundRef {
  asset_id?: string
  digest?: string
  source_path?: string
  mime?: string
}

export interface TacticalAssetRef {
  asset_id: string
  digest: string
  source_path: string
  mime: string
}

export function mapBackgroundAssetRef(assetId: string): TacticalAssetRef {
  const id = assetId.trim()
  return {
    asset_id: id,
    digest: id,
    source_path: `map-backgrounds/${id}.webp`,
    mime: 'image/webp',
  }
}

export function generatedBackgroundAssetRef(assetId: string, fallbackUrl = ''): TacticalAssetRef | null {
  const match = fallbackUrl.match(/generated-images\/([^/?#]+)/)
  const id = assetId.trim() || match?.[1] || ''
  if (!id) {
    if (!fallbackUrl) return null
    return { asset_id: 'generated', digest: '', source_path: fallbackUrl, mime: 'image/webp' }
  }
  return {
    asset_id: id,
    digest: id,
    source_path: `generated-images/${id}.webp`,
    mime: 'image/webp',
  }
}

export function tacticalBackgroundAssetPath(gameKey: string, bg: TacticalBackgroundRef | null | undefined): string {
  if (!bg) return ''
  const sourcePath = String(bg.source_path || '').trim()
  const assetId = String(bg.asset_id || '').trim()
  const game = gameKey ? `/games/${encodeURIComponent(gameKey)}` : ''
  if (sourcePath.startsWith('map-backgrounds/') && assetId && game) {
    return `${game}/map-background-asset/${encodeURIComponent(assetId)}`
  }
  if (sourcePath.startsWith('generated-images/')) {
    const id = assetId || sourcePath.slice('generated-images/'.length).replace(/\.webp$/i, '')
    return id && game ? `${game}/generated-images/${encodeURIComponent(id)}` : ''
  }
  const generatedMatch = sourcePath.match(/generated-images\/([^/?#]+)/)
  if (generatedMatch?.[1] && game) {
    return `${game}/generated-images/${encodeURIComponent(generatedMatch[1])}`
  }
  if (assetId && game && !sourcePath) {
    return `${game}/generated-images/${encodeURIComponent(assetId)}`
  }
  if (sourcePath.startsWith('/api/')) return sourcePath.slice(4)
  if (sourcePath.startsWith('/')) return sourcePath
  return sourcePath
}

/**
 * Token texture URL path. Texture refs produced by the backend use
 * `avatars/<id>` (materialized upload portraits), `generated-images/<id>` or
 * `map-backgrounds/<id>`; all three are served by game-scoped routes that
 * share seats can read, unlike global `/avatars` or `/plugins/assets`.
 */
export function tacticalTokenTextureAssetPath(
  gameKey: string,
  texture: { asset_id?: string; source_path?: string } | null | undefined,
): string {
  if (!texture) return ''
  const sourcePath = String(texture.source_path || '').trim()
  const assetId = String(texture.asset_id || '').trim()
  const game = gameKey ? `/games/${encodeURIComponent(gameKey)}` : ''
  if (!game) return ''
  if (sourcePath.startsWith('avatars/')) {
    const id = assetId || sourcePath.slice('avatars/'.length).replace(/\.webp$/i, '')
    return id ? `${game}/avatars/${encodeURIComponent(id)}` : ''
  }
  if (sourcePath.startsWith('map-backgrounds/')) {
    const id = assetId || sourcePath.slice('map-backgrounds/'.length).replace(/\.webp$/i, '')
    return id ? `${game}/map-background-asset/${encodeURIComponent(id)}` : ''
  }
  if (sourcePath.startsWith('generated-images/')) {
    const id = assetId || sourcePath.slice('generated-images/'.length).replace(/\.webp$/i, '')
    return id ? `${game}/generated-images/${encodeURIComponent(id)}` : ''
  }
  if (sourcePath.startsWith('/api/')) return sourcePath.slice(4)
  if (assetId && !sourcePath) return `${game}/generated-images/${encodeURIComponent(assetId)}`
  return ''
}

export async function resolveTacticalBackgroundUrl(
  gameKey: string,
  bg: TacticalBackgroundRef | null | undefined,
): Promise<string> {
  const path = tacticalBackgroundAssetPath(gameKey, bg)
  if (!path) return ''
  if (/^https?:\/\//i.test(path) || path.startsWith('blob:') || path.startsWith('data:')) return path
  try {
    return await resolveAuthBlobUrl(path)
  } catch {
    return path.startsWith('/v2-assets/') || path.startsWith('/shared-assets/') ? path : ''
  }
}
