import { renderHd2dPreviewDataUrl } from '../hd2d/hd2dPreview'
import type { TownSaveSummary, TownThemeSummary } from '../types'

// Cache procedural HD-2D previews so switching spotlight tabs is instant.
const previewCache = new Map<string, string>()

export function cachedLobbyPreviewUrl(
  themeId: string,
  topology: string | undefined,
  seed: string,
  width: number,
  height: number,
): string {
  const key = `${themeId}|${topology || ''}|${seed}|${width}x${height}`
  const hit = previewCache.get(key)
  if (hit) return hit
  const url = renderHd2dPreviewDataUrl(themeId, topology, seed, width, height)
  previewCache.set(key, url)
  return url
}

export function themedStagePreviewUrl(theme: TownThemeSummary): string {
  return cachedLobbyPreviewUrl(theme.id, theme.defaultTopology, theme.default_seed || 'LOBBY-1', 640, 360)
}

export function themedCardThumbUrl(theme: TownThemeSummary): string {
  return cachedLobbyPreviewUrl(theme.id, theme.defaultTopology, theme.default_seed || 'LOBBY-1', 200, 120)
}

export function saveCardThumbUrl(save: TownSaveSummary, theme: TownThemeSummary | undefined): string {
  return cachedLobbyPreviewUrl(save.themeId || 'qingyun', theme?.defaultTopology, save.seed || 'SAVE-1', 180, 112)
}
