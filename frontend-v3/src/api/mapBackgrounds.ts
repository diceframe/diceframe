import { api } from '@/api/client'
import { fileToBase64 } from '@/api/sceneImages'

export const MAX_MAP_BACKGROUND_BYTES = 8 * 1024 * 1024
export const MAP_BACKGROUND_ACCEPT = 'image/jpeg,image/png,image/webp'

export interface MapBackgroundSelection {
  kind: 'auto' | 'none' | 'builtin' | 'plugin' | 'upload' | 'generated'
  id?: string
  map_id?: string
  asset_id?: string
}

export const BUILTIN_MAP_BACKGROUNDS = [
  { id: 'fantasy-region-v1', labelKey: 'mapBgFantasy' },
  { id: 'occult-town-v1', labelKey: 'mapBgOccult' },
  { id: 'cyber-city-v1', labelKey: 'mapBgCyber' },
] as const

interface MapBackgroundMutationResponse {
  ok?: boolean
  error?: string
  map_background?: MapBackgroundSelection
}

export function validateMapBackgroundFile(file: File): void {
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
    throw new Error('unsupported-map-background-type')
  }
  if (file.size > MAX_MAP_BACKGROUND_BYTES) {
    throw new Error('map-background-too-large')
  }
}

export function mapBackgroundSelection(choice: string): MapBackgroundSelection {
  if (choice === 'none') return { kind: 'none' }
  if (choice.startsWith('builtin:')) return { kind: 'builtin', id: choice.slice('builtin:'.length) }
  if (choice.startsWith('plugin-map:')) return { kind: 'plugin', map_id: choice.slice('plugin-map:'.length) }
  if (choice.startsWith('upload:')) return { kind: 'upload', asset_id: choice.slice('upload:'.length) }
  if (choice.startsWith('generated:')) return { kind: 'generated', asset_id: choice.slice('generated:'.length) }
  return { kind: 'auto' }
}

export async function uploadMapBackground(file: File): Promise<MapBackgroundSelection> {
  validateMapBackgroundFile(file)
  const fileData = await fileToBase64(file)
  const result = await api<MapBackgroundMutationResponse>('/map-backgrounds', {
    method: 'POST',
    body: JSON.stringify({
      file_data: fileData,
      file_name: file.name,
    }),
  })
  if (!result.ok || !result.map_background) {
    throw new Error(result.error || 'map-background-upload-failed')
  }
  return result.map_background
}
