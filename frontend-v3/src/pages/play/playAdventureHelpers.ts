import { playDeepApi, type JsonRecord } from '@/features/rulesets/api'
import { resolveAuthBlobUrl } from '@/api/sceneImages'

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
      const url = await resolveAuthBlobUrl(`/generated-images/${encodeURIComponent(assetId)}`).catch(() => '')
      if (url && isCurrent()) grouped[rn] = [...(grouped[rn] || []), url]
    }
    return isCurrent() ? grouped : null
  } catch {
    return null
  }
}
