import { api } from '../client'
import type { PlayViewerQuery } from './games'

export interface PersonalPerceptionOverlay {
  overlay_id: string
  actor_uid: string
  round: number
  kind: string
  distorted_text: string
  reality_anchor: string
  source_reason: string
  active: boolean
  created_at: string
}

export interface PersonalPerceptionProjection {
  schema_version: number
  viewer_uid: string
  readable_mode: boolean
  overlays: PersonalPerceptionOverlay[]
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

export const perceptionApi = {
  get: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; perception: PersonalPerceptionProjection }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/perception`, viewer),
    ),

  setReadableMode: (gameKey: string, enabled: boolean, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; readable_mode: boolean }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/perception/readable-mode`, viewer),
      { method: 'POST', body: JSON.stringify({ enabled }) },
    ),
}
