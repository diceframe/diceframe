import { api } from '@/api/client'
import type { SceneImageRef } from '@/api/types'
import type { StandingPortraitRef } from '@/api/modules/standingPortraits'

export type StageAutoPortraitPolicy = 'manual' | 'auto_main' | 'auto_full'

export type StageAssetNpcStatus =
  | 'cached'
  | 'generated'
  | 'in_progress'
  | 'manual_required'
  | 'skipped_transient'
  | 'skipped_unrevealed'
  | 'skipped_non_humanoid_or_mob'
  | 'policy_disabled'
  | 'main_portrait_required'

export type StageAssetSceneBgStatus = 'cached' | 'generated' | 'in_progress'

export interface StageAssetsStateResponse {
  ok: boolean
  policy: StageAutoPortraitPolicy
  scene_bg_cache: Record<string, string>
  imagegen_available: boolean
  error?: string
  error_code?: string
}

export interface SetStageAssetsPolicyResponse {
  ok: boolean
  policy?: StageAutoPortraitPolicy
  error?: string
  error_code?: string
}

export interface EnsureNpcPortraitPayload {
  npc_id: string
  emotion?: string
  force_manual?: boolean
}

export interface EnsureNpcPortraitResponse {
  ok: boolean
  status?: StageAssetNpcStatus
  npc_id?: string
  standing_portrait?: StandingPortraitRef | null
  error?: string
  error_code?: string
}

export interface EnsureSceneBgPayload {
  scene_name?: string
  force_regenerate?: boolean
}

export interface EnsureSceneBgResponse {
  ok: boolean
  status?: StageAssetSceneBgStatus
  scene_key?: string
  scene_name?: string
  scene_image?: SceneImageRef | null
  error?: string
  error_code?: string
}

function stageAssetsBase(gameKey: string): string {
  return `/games/${encodeURIComponent(gameKey)}/stage-assets`
}

export const stageAssetsApi = {
  getState: (gameKey: string) =>
    api<StageAssetsStateResponse>(stageAssetsBase(gameKey)),

  setPolicy: (gameKey: string, policy: StageAutoPortraitPolicy) =>
    api<SetStageAssetsPolicyResponse>(`${stageAssetsBase(gameKey)}/policy`, {
      method: 'PUT',
      body: JSON.stringify({ policy }),
    }),

  ensureNpcPortrait: (gameKey: string, payload: EnsureNpcPortraitPayload) =>
    api<EnsureNpcPortraitResponse>(`${stageAssetsBase(gameKey)}/ensure-npc-portrait`, {
      method: 'POST',
      body: JSON.stringify({
        npc_id: payload.npc_id,
        ...(payload.emotion !== undefined ? { emotion: payload.emotion } : {}),
        ...(payload.force_manual !== undefined ? { force_manual: payload.force_manual } : {}),
      }),
    }),

  ensureSceneBg: (gameKey: string, payload: EnsureSceneBgPayload = {}) =>
    api<EnsureSceneBgResponse>(`${stageAssetsBase(gameKey)}/ensure-scene-bg`, {
      method: 'POST',
      body: JSON.stringify({
        ...(payload.scene_name !== undefined ? { scene_name: payload.scene_name } : {}),
        ...(payload.force_regenerate !== undefined ? { force_regenerate: payload.force_regenerate } : {}),
      }),
    }),
}
