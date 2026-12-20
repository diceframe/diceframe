import type { JsonRecord } from '@/features/rulesets/api'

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
