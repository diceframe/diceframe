import { api } from '../client'
import type { PlayViewerQuery } from './games'

export interface PartySubgroupView {
  group_id: string
  location: string
  member_uids: string[]
  clock_minute: number
}

export interface RemoteMessageView {
  message_id: string
  sender_uid: string
  recipient_uid: string
  channel: string
  text: string
  sent_minute: number
  deliver_at_minute: number
  delivered: boolean
}

export interface PartySplitsProjection {
  schema_version: number
  split_active: boolean
  fact_epoch: number
  groups: Record<string, PartySubgroupView>
  messages: RemoteMessageView[]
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

export const partySplitsApi = {
  get: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; party_splits: PartySplitsProjection }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/party-splits`, viewer),
    ),

  sendMessage: (
    gameKey: string,
    payload: { recipient_uid: string; text: string; channel?: string; delay_minutes?: number },
    viewer?: PlayViewerQuery,
  ) =>
    api<{ ok: boolean; message: RemoteMessageView }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/party-splits/messages`, viewer),
      { method: 'POST', body: JSON.stringify(payload) },
    ),
}
