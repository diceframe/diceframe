/**
 * Pure DAG auto-layout and graph helper for Creator Studio's Visual Scene Flow Canvas.
 */

export interface SceneTransition {
  to: string
  condition?: string
  label?: string
}

export interface SceneFlowNode {
  id: string
  type: string
  name: string
  description: string
  transitions: SceneTransition[]
}

export interface PositionedSceneNode {
  node: SceneFlowNode
  index: number
  x: number
  y: number
  layer: number
  isStart: boolean
  isUnreachable: boolean
}

export interface PositionedSceneEdge {
  id: string
  fromId: string
  toId: string
  label: string
  pathD: string
  midX: number
  midY: number
}

export interface SceneFlowLayoutResult {
  width: number
  height: number
  nodes: PositionedSceneNode[]
  edges: PositionedSceneEdge[]
}

export const SCENE_CARD_W = 216
export const SCENE_CARD_H = 98
const COL_GAP = 76
const ROW_GAP = 36
const PAD_X = 28
const PAD_Y = 28

export function normalizeSceneNodes(doc: Record<string, unknown>): SceneFlowNode[] {
  const rawNodes = Array.isArray(doc.nodes) ? (doc.nodes as Array<Record<string, unknown>>) : []
  return rawNodes.map((row, idx) => {
    const rawTransitions = Array.isArray(row.transitions) ? (row.transitions as Array<unknown>) : []
    const transitions: SceneTransition[] = rawTransitions
      .map((tr) => {
        if (typeof tr === 'string') return { to: tr }
        if (tr && typeof tr === 'object') {
          const rec = tr as Record<string, unknown>
          return {
            to: String(rec.to || '').trim(),
            condition: typeof rec.condition === 'string' ? rec.condition : undefined,
            label: typeof rec.label === 'string' ? rec.label : undefined,
          }
        }
        return { to: '' }
      })
      .filter(tr => Boolean(tr.to))
    return {
      id: String(row.id || `scene_${idx + 1}`),
      type: String(row.type || 'scene'),
      name: String(row.name || row.title || ''),
      description: String(row.description || row.summary || ''),
      transitions,
    }
  })
}

export function computeSceneFlowLayout(
  nodes: ReadonlyArray<SceneFlowNode>,
  startIds: ReadonlyArray<string>,
): SceneFlowLayoutResult {
  if (!nodes.length) {
    return { width: 640, height: 260, nodes: [], edges: [] }
  }

  const startSet = new Set(startIds.length ? startIds : [nodes[0]!.id])
  const byId = new Map(nodes.map(n => [n.id, n]))
  const layerMap = new Map<string, number>()
  const queue: string[] = []

  for (const sid of startSet) {
    if (byId.has(sid) && !layerMap.has(sid)) {
      layerMap.set(sid, 0)
      queue.push(sid)
    }
  }

  while (queue.length) {
    const curId = queue.shift()!
    const curLayer = layerMap.get(curId) ?? 0
    const node = byId.get(curId)
    if (!node) continue
    for (const tr of node.transitions) {
      if (byId.has(tr.to) && !layerMap.has(tr.to)) {
        layerMap.set(tr.to, curLayer + 1)
        queue.push(tr.to)
      }
    }
  }

  const maxReachableLayer = layerMap.size ? Math.max(...layerMap.values()) : 0
  const orphanLayer = maxReachableLayer + 1
  const columns = new Map<number, Array<{ node: SceneFlowNode; index: number; isUnreachable: boolean }>>()

  nodes.forEach((node, index) => {
    const reachable = layerMap.has(node.id)
    const layer = reachable ? layerMap.get(node.id)! : orphanLayer
    const bucket = columns.get(layer) || []
    bucket.push({ node, index, isUnreachable: !reachable })
    columns.set(layer, bucket)
  })

  const positioned: PositionedSceneNode[] = []
  const posById = new Map<string, PositionedSceneNode>()
  let maxX = 0
  let maxY = 0

  const sortedLayers = [...columns.keys()].sort((a, b) => a - b)
  sortedLayers.forEach((layer, colIdx) => {
    const bucket = columns.get(layer)!
    bucket.forEach((entry, rowIdx) => {
      const x = PAD_X + colIdx * (SCENE_CARD_W + COL_GAP)
      const y = PAD_Y + rowIdx * (SCENE_CARD_H + ROW_GAP)
      const item: PositionedSceneNode = {
        node: entry.node,
        index: entry.index,
        x,
        y,
        layer,
        isStart: startSet.has(entry.node.id),
        isUnreachable: entry.isUnreachable,
      }
      positioned.push(item)
      posById.set(entry.node.id, item)
      maxX = Math.max(maxX, x + SCENE_CARD_W)
      maxY = Math.max(maxY, y + SCENE_CARD_H)
    })
  })

  const edges: PositionedSceneEdge[] = []
  for (const src of positioned) {
    for (const tr of src.node.transitions) {
      const dst = posById.get(tr.to)
      if (!dst) continue
      const x1 = src.x + SCENE_CARD_W
      const y1 = src.y + SCENE_CARD_H / 2
      const x2 = dst.x
      const y2 = dst.y + SCENE_CARD_H / 2
      const dx = Math.max(44, Math.abs(x2 - x1) * 0.45)
      const pathD = x2 >= x1
        ? `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
        : `M ${x1} ${y1} C ${x1 + 52} ${y1 - 64}, ${x2 - 52} ${y2 - 64}, ${x2} ${y2}`
      edges.push({
        id: `${src.node.id}->${dst.node.id}`,
        fromId: src.node.id,
        toId: dst.node.id,
        label: tr.label || tr.condition || '',
        pathD,
        midX: (x1 + x2) / 2,
        midY: x2 >= x1 ? (y1 + y2) / 2 - 8 : Math.min(y1, y2) - 42,
      })
    }
  }

  return {
    width: Math.max(640, maxX + PAD_X),
    height: Math.max(260, maxY + PAD_Y),
    nodes: positioned,
    edges,
  }
}
