import { api } from '../client'
import type { PlayViewerQuery } from './games'

export interface Coc7SanityStatus {
  actor_uid: string
  sanity: number
  max_sanity: number
  game_day: number
  day_start_san: number
  daily_loss: number
  indefinite_threshold: number
  madness_state: string
  permanent_insanity: boolean
  deceased: boolean
  bout: {
    active: boolean
    kind: string
    mode: string
    duration_rounds: number
    remaining_rounds: number
    symptom: string
  } | null
  phobias: string[]
  manias: string[]
  mythos_habituation: Record<string, number>
}

export interface Coc7GameplayStatus {
  runtime_id: string
  runtime_version: number
  branch_epoch: number
  sanity: Record<string, Coc7SanityStatus>
}

export interface Coc7CarryoverExport {
  schema_version: number
  source_run_id: string
  target_campaign_id: string
  exported_at: string
  investigator: Record<string, unknown>
  coc7_carryover: {
    phobias: string[]
    manias: string[]
    mythos_habituation: Record<string, number>
    permanent_insanity: boolean
    madness_state: string
    therapy_sessions: number
  }
  growth_history: Array<{
    receipt_id: string
    changes: Array<{ skill_id: string; label: string; before: number; after: number }>
  }>
  stripped_categories: string[]
}

function withViewer(path: string, viewer?: PlayViewerQuery): string {
  if (!viewer) return path
  const sp = new URLSearchParams()
  if (viewer.user) sp.set('user', viewer.user)
  if (viewer.share) sp.set('share', viewer.share)
  if (viewer.delegate) sp.set('delegate', '1')
  const qs = sp.toString()
  return qs ? `${path}${path.includes('?') ? '&' : '?'}${qs}` : path
}

export const coc7Api = {
  getStatus: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; coc7: Coc7GameplayStatus }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/coc7/status`, viewer),
    ),

  getCarryover: (gameKey: string, uid: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; carryover: Coc7CarryoverExport }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/coc7/carryover/${encodeURIComponent(uid)}`, viewer),
    ),
}
