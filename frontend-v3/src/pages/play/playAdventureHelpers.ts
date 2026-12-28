import { ApiError } from '@/api/client'
import { playDeepApi, type JsonRecord } from '@/features/rulesets/api'
import { builtinSceneImageUrl, resolveAuthBlobUrl, resolveGameSceneImageUrl } from '@/api/sceneImages'
import type { GameDetail, LogEntry, PlayerSeat } from '@/api/types'

export function isRoomPasswordError(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false
  if (err.code === 'ROOM_TOKEN_INVALID' || err.code === 'needs_room_password') return true
  return err.status === 403 && err.message.toLowerCase().includes('password')
}

export function extractPlayerSkills(players: PlayerSeat[], activeUserId: string): Array<{ name: string; value?: number }> {
  const cur = players.find(p => p.user_id === activeUserId) || players[0]
  const raw = cur?.character_sheet?.skills
  if (!Array.isArray(raw)) return []
  return raw.map(s => (typeof s === 'string' ? { name: s } : { name: s.name, value: s.value }))
}

export function logSnapshotFingerprint(entries: LogEntry[]): string {
  if (!entries.length) return '0'
  const last = entries[entries.length - 1]
  const gm = String(last?.gm_response || '')
  const segs = last?.story?.segments || []
  const lastSegText = segs.length ? String(segs[segs.length - 1]?.text || '').slice(-48) : ''
  return `${entries.length}:${last?.round ?? ''}:${last?.current_swipe ?? 0}:${gm.length}:${gm.slice(-48)}:${segs.length}:${lastSegText}:${last?.check_results?.length ?? 0}`
}

export function isOptimisticActionSubmitted(
  detail: GameDetail,
  opt: { user_id: string; text: string; round_number?: number } | null,
): boolean {
  if (!opt) return false
  const detailRound = Number(detail.round_number || 0)
  if (opt.round_number && detailRound > 0 && detailRound < opt.round_number) {
    return false
  }
  const trimmed = opt.text.trim()
  return Boolean(detail.multiplayer?.submitted_actions?.some(
    sa => (opt.user_id && sa.user_id ? sa.user_id === opt.user_id : sa.text.trim() === trimmed),
  ))
}

export function resolveActiveSeatUid(
  players: PlayerSeat[],
  candidates: Array<string | undefined>,
): string {
  return candidates.find(uid => uid && players.some(p => p.user_id === uid))
    || players.find(p => p.control?.mode !== 'ai')?.user_id
    || players[0]?.user_id
    || ''
}

export function loadSceneBackdropUrl(
  gameKey: string,
  detail: GameDetail,
  onResolved: (url: string) => void,
): void {
  void resolveGameSceneImageUrl(gameKey, detail.rule_id || '', detail.scene_image ?? null)
    .catch(() => builtinSceneImageUrl(detail.scene_image?.id, detail.rule_id || ''))
    .then(onResolved)
}

export interface InlineAdventureChoice {
  nodeId: string
  nodeName: string
  reason?: string
  options: Array<{ choice_id: string; choice_label?: string }>
}

export function extractPendingAdventureChoice(raw: JsonRecord | null): InlineAdventureChoice | null {
  if (!raw) return null
  const adv = (raw.adventure && typeof raw.adventure === 'object' ? raw.adventure : raw) as JsonRecord
  const proj = adv.projection as JsonRecord | undefined
  if (!proj || typeof proj !== 'object') return null
  const progress = (proj.progress && typeof proj.progress === 'object' ? proj.progress : {}) as JsonRecord
  const activeNodes = new Set<string>(Array.isArray(progress.active_nodes) ? progress.active_nodes.map(String) : [])
  const nodes = Array.isArray(proj.nodes) ? (proj.nodes as JsonRecord[]) : []
  const suggestions = Array.isArray(progress.completion_suggestions) ? (progress.completion_suggestions as JsonRecord[]) : []

  for (const node of nodes) {
    const nodeId = String(node.id || '')
    if (!nodeId || !activeNodes.has(nodeId)) continue
    const transitions = Array.isArray(node.transitions)
      ? (node.transitions as JsonRecord[])
        .filter(tr => tr && typeof tr === 'object' && typeof tr.choice_id === 'string' && tr.choice_id)
        .map(tr => ({ choice_id: String(tr.choice_id), choice_label: tr.choice_label ? String(tr.choice_label) : undefined }))
      : []
    if (!transitions.length) continue
    const sug = suggestions.find(s => String(s.node_id) === nodeId)
    return {
      nodeId,
      nodeName: String(node.name || nodeId),
      reason: sug?.reason ? String(sug.reason) : undefined,
      options: transitions,
    }
  }
  return null
}

export async function loadGroupedRoundImages(
  gameKey: string,
  isCurrent: () => boolean,
): Promise<Record<number, string[]> | null> {
  try {
    const res = await playDeepApi.gameImages(gameKey)
    if (!isCurrent()) return null
    const items = res.images || res.items || []
    const grouped: Record<number, string[]> = {}
    for (const item of items) {
      const rn = Number(item.round_number ?? item.round ?? 0)
      const assetId = String(item.asset_id || item.id || '')
      if (rn <= 0 || !assetId) continue
      const url = await resolveAuthBlobUrl(`/games/${encodeURIComponent(gameKey)}/generated-images/${encodeURIComponent(assetId)}`).catch(() => '')
      if (url && isCurrent()) grouped[rn] = [...(grouped[rn] || []), url]
    }
    return isCurrent() ? grouped : null
  } catch {
    return null
  }
}

export type SectionOutcome<T> = { ok: true; value: T } | { ok: false; error: unknown }

export async function settleSection<T>(promise: Promise<T>): Promise<SectionOutcome<T>> {
  try { return { ok: true, value: await promise } }
  catch (error) { return { ok: false, error } }
}

/** Apply a settled section result, preserving existing state and recording failures. */
export function applySectionOutcome<T>(
  outcome: SectionOutcome<T> | null | undefined,
  apply: (value: T) => void,
  errors: unknown[],
): void {
  if (!outcome) return
  if (outcome.ok) apply(outcome.value)
  else errors.push(outcome.error)
}
