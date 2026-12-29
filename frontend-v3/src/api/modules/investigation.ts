import { api } from '../client'
import type { PlayViewerQuery } from './games'

export interface InvestigationFacetView {
  grant_id: string
  facet_id: string
  version: number
  label: string
  text: string
  source_round: number
  acquisition_mode: string
  delivered_by_uid: string
  holders?: string[]
}

export interface InvestigationPrivateNote {
  note_id: string
  operator_uid: string
  item_id: string
  text: string
  created_at: string
}

export interface InvestigationItemView {
  item_id: string
  title: string
  source_location: string
  source_round: number
  visibility: string
  facets: InvestigationFacetView[]
  private_notes?: InvestigationPrivateNote[]
}

export interface InvestigationHypothesis {
  hypothesis_id: string
  operator_uid: string
  text: string
  status: string
  verified: boolean
  supporting_item_ids: string[]
  created_at: string
}

export interface InvestigationProjection {
  schema_version: number
  viewer_uid: string
  character_id: string
  branch_epoch: number
  items: InvestigationItemView[]
  hypotheses: InvestigationHypothesis[]
}

export interface InvestigationShareRecipient {
  uid: string
  character_id: string
  character_name: string
}

export interface InvestigationSharePreview {
  ok: boolean
  reason?: string
  item_id?: string
  title?: string
  recipient_uid?: string
  recipient_name?: string
  copy_only?: boolean
  includes_private_notes?: boolean
  facets?: Array<{
    facet_id: string
    version: number
    label: string
    text: string
    source_grant_id: string
  }>
}

export interface InvestigationShareCommitResult {
  ok: boolean
  delivered?: boolean
  already_delivered?: boolean
  copy_only?: boolean
  reason?: string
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

export const investigationApi = {
  get: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{
      ok: boolean
      investigation: InvestigationProjection
      share_recipients: InvestigationShareRecipient[]
    }>(withViewer(`/games/${encodeURIComponent(gameKey)}/investigation`, viewer)),

  addNote: (gameKey: string, itemId: string, text: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; note: InvestigationPrivateNote }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/investigation/notes`, viewer),
      { method: 'POST', body: JSON.stringify({ item_id: itemId, text }) },
    ),

  addHypothesis: (gameKey: string, text: string, supportingItemIds: string[] = [], viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; hypothesis: InvestigationHypothesis }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/investigation/hypotheses`, viewer),
      { method: 'POST', body: JSON.stringify({ text, supporting_item_ids: supportingItemIds }) },
    ),

  previewShare: (
    gameKey: string,
    payload: { recipient_uid: string; item_id: string; facet_ids: string[] },
    viewer?: PlayViewerQuery,
  ) =>
    api<InvestigationSharePreview>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/investigation/share/preview`, viewer),
      { method: 'POST', body: JSON.stringify(payload) },
    ),

  commitShare: (
    gameKey: string,
    payload: {
      recipient_uid: string
      expected_recipient_character_id: string
      item_id: string
      facet_ids: string[]
      delivery_id?: string
    },
    viewer?: PlayViewerQuery,
  ) =>
    api<InvestigationShareCommitResult>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/investigation/share`, viewer),
      { method: 'POST', body: JSON.stringify(payload) },
    ),
}
