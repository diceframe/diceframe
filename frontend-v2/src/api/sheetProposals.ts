import { api } from '@/api/client'
import type { StoredPlayerPassport } from '@/utils/localCardVault'

export interface SheetChangeProposal {
  id: string
  user_id: string
  character_name: string
  changes: Record<string, unknown>
  before: Record<string, unknown>
  fields: string[]
  reason: string
  status: 'pending' | 'approved' | 'rejected'
  created_at: number
  resolved_at: number | null
  resolved_by: string
  reviewer_note: string
}

export const sheetProposalsApi = {
  list: (gameKey: string) =>
    api<{ ok: boolean; proposals: SheetChangeProposal[]; pending_count: number }>(
      `/games/${encodeURIComponent(gameKey)}/sheet-proposals`,
    ),
  create: (gameKey: string, userId: string, changes: Record<string, unknown>, reason = '') =>
    api<{ ok: boolean; proposal: SheetChangeProposal }>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/sheet-proposals`,
      { method: 'POST', body: JSON.stringify({ changes, reason }) },
    ),
  resolve: (gameKey: string, proposalId: string, decision: 'approve' | 'reject', note = '') =>
    api<{ ok: boolean; proposal: SheetChangeProposal }>(
      `/games/${encodeURIComponent(gameKey)}/sheet-proposals/${encodeURIComponent(proposalId)}/resolve`,
      { method: 'POST', body: JSON.stringify({ decision, note }) },
    ),
}

export const playerPassportApi = {
  issue: (label = '') =>
    api<{ ok: boolean; passport: StoredPlayerPassport }>('/player-passports', {
      method: 'POST',
      body: JSON.stringify({ label }),
    }),
  verify: (token: string) =>
    api<{ ok: boolean; passport: Omit<StoredPlayerPassport, 'token'> }>('/player-passports/me', {
      headers: { 'X-Player-Passport': token },
    }),
}
