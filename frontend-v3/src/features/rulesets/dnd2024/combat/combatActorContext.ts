/** Rule-specific GM helpers connecting combat instances to immutable actor context. */

export interface CombatEnemyInstance {
  id?: string
  ref?: string
  template_id?: string
  profile_id?: string
  name?: string
  tactics?: string
  triggers?: string[]
  motives?: string
  source_refs?: string[]
}

export interface StatBlockText {
  traits: unknown[]
  attacks: unknown[]
  actions: unknown[]
  reactions: unknown[]
}

export interface EncounterResolution {
  node_id: string
  name: string
  gm_notes: string
  description: string
  source_refs: string[]
  resolution_types: string[]
}

function recordOf(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
}

/** Resolve template actor ref only from explicit identity; never match by name. */
export function actorTemplateRef(
  actorId: string,
  enemies: CombatEnemyInstance[] | Record<string, CombatEnemyInstance> | null | undefined,
): string {
  const instanceId = actorId.startsWith('enemy:') ? actorId.slice('enemy:'.length) : ''
  if (!instanceId) return ''
  const row = Array.isArray(enemies)
    ? enemies.find(item => String(item?.id || '') === instanceId)
    : enemies && typeof enemies === 'object' ? enemies[instanceId] : undefined
  if (!row) return ''
  for (const candidate of [row.ref, row.template_id, row.profile_id]) {
    if (typeof candidate !== 'string') continue
    const trimmed = candidate.trim()
    const match = /^(?:npc|monster):([A-Za-z0-9_.-]+)$/.exec(trimmed)
    if (match) return `${trimmed.startsWith('monster:') ? 'monster' : 'npc'}:${match[1]}`
  }
  return ''
}

export function statBlockFor(statBlocks: unknown, actorId: string): StatBlockText {
  const table = recordOf(statBlocks)
  const row = recordOf(table[actorId])
  return {
    traits: Array.isArray(row.traits) ? row.traits : [],
    attacks: Array.isArray(row.attacks) ? row.attacks : [],
    actions: Array.isArray(row.actions) ? row.actions : [],
    reactions: Array.isArray(row.reactions) ? row.reactions : [],
  }
}

export function hasStatBlockText(block: StatBlockText): boolean {
  return Boolean(block.traits.length || block.attacks.length || block.actions.length || block.reactions.length)
}

/** Live combat actor values always take precedence over template/stat-block text. */
export function liveActorValues(actor: Record<string, unknown> | null): {
  hp: unknown
  max_hp: unknown
  armor_class: unknown
  conditions: string[]
} {
  if (!actor) return { hp: '?', max_hp: '?', armor_class: undefined, conditions: [] }
  const conditions = Array.isArray(actor.conditions) ? actor.conditions.map(String) : []
  return {
    hp: actor.hp ?? '?',
    max_hp: actor.max_hp ?? '?',
    armor_class: actor.armor_class ?? actor.ac,
    conditions,
  }
}

export function encounterResolution(
  graphProjection: Record<string, unknown> | null | undefined,
  focusedNodeId: string,
): EncounterResolution | null {
  if (!graphProjection || !focusedNodeId) return null
  const nodes = Array.isArray(graphProjection.nodes) ? graphProjection.nodes : []
  const raw = nodes.find((item) => recordOf(item).id === focusedNodeId)
  if (!raw) return null
  const node = recordOf(raw)
  const sourceRefs = Array.isArray(node.source_refs)
    ? node.source_refs.filter((item): item is string => typeof item === 'string')
    : []
  const onComplete = Array.isArray(node.on_complete) ? node.on_complete.map(item => recordOf(item)) : []
  const onClose = Array.isArray(node.on_close) ? node.on_close.map(item => recordOf(item)) : []
  return {
    node_id: focusedNodeId,
    name: String(node.name || focusedNodeId),
    gm_notes: String(node.gm_notes || ''),
    description: String(node.description || ''),
    source_refs: sourceRefs,
    resolution_types: [
      ...onComplete.map(item => String(item.type || '')),
      ...onClose.map(item => String(item.type || '')),
    ].filter(Boolean),
  }
}
