import { api } from '@/api/client'
import { resolveAuthBlobUrl } from '@/api/sceneImages'

export const CANONICAL_EMOTIONS = [
  'neutral',
  'happy',
  'shy',
  'angry',
  'sad',
  'surprised',
  'serious',
  'smug',
] as const

export type CanonicalEmotion = (typeof CANONICAL_EMOTIONS)[number]

export const COMMON_EXPRESSION_PRESETS: readonly CanonicalEmotion[] = [
  'happy',
  'shy',
  'angry',
  'sad',
]

export const MAX_STANDING_PORTRAIT_BYTES = 8 * 1024 * 1024
export const STANDING_PORTRAIT_ACCEPT = 'image/png,image/webp'

export interface StandingPortraitRef {
  kind: 'upload'
  asset_id: string
}

export type StandingPortraitExpressions = Partial<Record<CanonicalEmotion, StandingPortraitRef>>

export interface Live2dControlPolicy {
  disabledExpressions?: string[]
  disabledMotions?: string[]
}

export interface StandingPortraitDraftPayload {
  standing_portrait: StandingPortraitRef | null
  standing_portrait_expressions: StandingPortraitExpressions
  voice_profile: string
  live2d_model_url: string
  live2d_controls: Live2dControlPolicy
}

export interface StandingPortraitUploadResponse {
  ok?: boolean
  standing_portrait?: StandingPortraitRef
  file_name?: string
  error?: string
  error_code?: string
}

export interface StandingPortraitGeneratePayload {
  prompt: string
  owner_id?: string
  style?: string
  reference_asset_id?: string
  emotion?: CanonicalEmotion | ''
  tolerance?: number
  feather?: number
  remove_bg?: boolean
  preview_only?: boolean
}

export interface StandingPortraitGenerateResponse {
  ok?: boolean
  standing_portrait?: StandingPortraitRef
  preview_data_url?: string
  generation_id?: string
  raw_asset_id?: string
  matted?: boolean
  error?: string
  error_code?: string
}

export interface StandingPortraitDeleteResponse {
  ok?: boolean
  error?: string
  error_code?: string
}

export interface BindNpcStandingPortraitPayload {
  standing_portrait?: StandingPortraitRef | null
  standing_portrait_expressions?: StandingPortraitExpressions | null
}

export interface BindNpcStandingPortraitResponse {
  ok?: boolean
  standing_portrait?: StandingPortraitRef | null
  standing_portrait_expressions?: StandingPortraitExpressions | null
  error?: string
  error_code?: string
}

export function standingPortraitAssetPath(assetId: string): string {
  const id = String(assetId || '').trim()
  if (!id) return ''
  return `/standing-portraits/${encodeURIComponent(id)}`
}

export async function resolveStandingPortraitUrl(
  ref: StandingPortraitRef | null | undefined,
): Promise<string> {
  if (!ref || ref.kind !== 'upload' || !ref.asset_id) return ''
  const path = standingPortraitAssetPath(ref.asset_id)
  if (!path) return ''
  return resolveAuthBlobUrl(path)
}

export const standingPortraitsApi = {
  upload: (fileDataBase64: string, fileName = 'portrait.png') =>
    api<StandingPortraitUploadResponse>('/standing-portraits', {
      method: 'POST',
      body: JSON.stringify({ file_data: fileDataBase64, file_name: fileName }),
    }),

  generate: (payload: StandingPortraitGeneratePayload) =>
    api<StandingPortraitGenerateResponse>('/standing-portraits/generate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  remove: (assetId: string) =>
    api<StandingPortraitDeleteResponse>(`/standing-portraits/${encodeURIComponent(assetId)}`, {
      method: 'DELETE',
    }),

  assetPath: standingPortraitAssetPath,

  resolveUrl: resolveStandingPortraitUrl,

  bindNpcStandingPortrait: (
    gameKey: string,
    npcId: string,
    payload: BindNpcStandingPortraitPayload,
  ) =>
    api<BindNpcStandingPortraitResponse>(
      `/games/${encodeURIComponent(gameKey)}/npc/${encodeURIComponent(npcId)}/standing-portrait`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      },
    ),
}
