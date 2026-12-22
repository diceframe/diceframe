export interface ManualTurnTracker {
  active: boolean
  order: string[]
  current: number
  round: number
  acted: string[]
}

interface TurnSceneLike {
  turn_tracker?: unknown
  flags?: Record<string, unknown>
  placeables?: {
    tokens?: Record<string, Record<string, unknown>>
  }
}

interface TurnTokenRow {
  id: string
  name: string
  priority: number
  index: number
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function normalizeTracker(raw: unknown): ManualTurnTracker | null {
  if (!isRecord(raw)) return null
  const order = Array.isArray(raw.order)
    ? raw.order.filter((item): item is string => typeof item === 'string' && item.length > 0)
    : []
  const roundRaw = Number(raw.round)
  const currentRaw = Number(raw.current)
  const current = order.length && Number.isInteger(currentRaw)
    ? Math.max(0, Math.min(order.length - 1, currentRaw))
    : 0
  const acted = Array.isArray(raw.acted)
    ? raw.acted.filter((item): item is string => typeof item === 'string' && order.includes(item))
    : []
  return {
    active: Boolean(raw.active) && order.length > 0,
    order,
    current,
    round: Number.isInteger(roundRaw) && roundRaw >= 1 ? roundRaw : 1,
    acted,
  }
}

export function readManualTurnTracker(scene: unknown): ManualTurnTracker | null {
  if (!isRecord(scene)) return null
  const typed = scene as TurnSceneLike
  const raw = typed.turn_tracker !== undefined ? typed.turn_tracker : typed.flags?.table_turn
  return normalizeTracker(raw)
}

export function turnTokens(scene: unknown): Array<{ id: string; name: string }> {
  if (!isRecord(scene)) return []
  const map = (scene as TurnSceneLike).placeables?.tokens
  if (!isRecord(map)) return []
  const rows: TurnTokenRow[] = []
  let index = 0
  for (const [id, token] of Object.entries(map)) {
    index += 1
    if (!isRecord(token) || token.hidden === true) continue
    const display = isRecord(token.display) ? token.display : {}
    const extensions = isRecord(token.extensions) ? token.extensions : {}
    const name = String(display.name || extensions.name || token.name || id)
    const actor = isRecord(token.actor_ref) ? token.actor_ref : {}
    const actorKind = String(actor.kind || '')
    const disposition = token.disposition
    const priority = actorKind === 'player' || disposition === 1 || disposition === 'friendly'
      ? 0
      : actorKind === 'companion'
        ? 1
        : disposition === -1 || disposition === 'hostile'
          ? 3
          : 2
    rows.push({ id, name, priority, index })
  }
  return rows
    .sort((a, b) => a.priority - b.priority || a.index - b.index)
    .map(({ id, name }) => ({ id, name }))
}

export function buildInitialTurnTracker(scene: unknown): ManualTurnTracker {
  const order = turnTokens(scene).map(token => token.id)
  return { active: order.length > 0, order, current: 0, round: 1, acted: [] }
}

export function setCurrentTurn(tracker: ManualTurnTracker, index: number): ManualTurnTracker {
  if (!tracker.order.length) return { ...tracker, active: false, current: 0 }
  const current = Math.max(0, Math.min(tracker.order.length - 1, Math.trunc(index)))
  return { ...tracker, active: true, current }
}

export function advanceTurn(tracker: ManualTurnTracker, delta: 1 | -1): ManualTurnTracker {
  if (!tracker.active || !tracker.order.length) return tracker
  if (delta > 0) {
    const currentId = tracker.order[tracker.current] || ''
    const nextIndex = tracker.current + 1
    if (nextIndex >= tracker.order.length) {
      return { ...tracker, current: 0, round: tracker.round + 1, acted: [] }
    }
    const acted = currentId && !tracker.acted.includes(currentId)
      ? [...tracker.acted, currentId]
      : tracker.acted
    return { ...tracker, current: nextIndex, acted }
  }
  if (tracker.current <= 0) return tracker
  const previous = tracker.current - 1
  const previousId = tracker.order[previous] || ''
  return {
    ...tracker,
    current: previous,
    acted: tracker.acted.filter(id => id !== previousId),
  }
}


export function canMoveTurnToken(
  scene: unknown,
  tokenId: string,
  isGm: boolean,
  activeUserId?: string,
): boolean {
  if (isGm) return true
  const uid = String(activeUserId || '')
  if (!uid || !isRecord(scene) || !tokenId) return false
  const tracker = readManualTurnTracker(scene)
  if (!tracker?.active || tracker.order[tracker.current] !== tokenId) return false
  const token = (scene as TurnSceneLike).placeables?.tokens?.[tokenId]
  if (!isRecord(token)) return false
  const actor = isRecord(token.actor_ref) ? token.actor_ref : {}
  return actor.kind === 'player' && String(actor.id || '') === uid
}
