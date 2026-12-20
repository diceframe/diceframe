import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { GridCell, GridPoint } from './battleView'
import type { CastOriginOption, RulesetRangeScope } from './types'

export type { CastOriginOption }

/** One chosen teleport companion; `cell` is required only for a grid cast. */
export interface TeleportPassengerInput {
  actorId: string
  cell: GridCell | null
}

export interface CastPayloadSpell {
  spell_ref: string
  mode?: string
  origin_mode?: string
  range_scope?: RulesetRangeScope | null
  origin_range_scopes?: Record<string, RulesetRangeScope | null>
  area_aim?: 'point' | 'angle'
  chosen_subject?: boolean
  resist_choice?: string[]
  area_anchor?: string
  /** Teleport declarations (S0-MV S3); absent on spells without companions. */
  companions?: { max: number; within_ft: number; arrival_ft: number }
  teleport_companions?: string[]
}

export interface CastPayloadInput {
  actorId: string
  spell: CastPayloadSpell
  slotLevel: number | string
  targets: string[]
  origin: GridPoint | null
  degrees: number | null
  resistType: string
  teleportDistance: number | string
  /** Board combat: the cast names a destination cell instead of a distance. */
  grid?: boolean
  teleportCell?: GridCell | null
  teleportPassengers?: TeleportPassengerInput[]
  spendLuck: boolean
  overchannel: boolean
  originActorId?: string
}

/**
 * S0-MV S3 teleport: destination, passengers and the one key set each needs.
 *
 * A grid cast sends `target_cell` and never `teleport_distance`; a theater
 * cast keeps the signed distance. `teleport_passengers` is written only when
 * someone rides along — the key itself is rejected on a spell without the
 * `companions` declaration, even as an empty array.
 */
function addTeleportFields(payload: JsonRecord, input: CastPayloadInput): boolean {
  const { spell } = input
  const grid = Boolean(input.grid)
  if (grid) {
    const cell = input.teleportCell
    if (!cell) return false
    payload.target_cell = { x: cell.x, y: cell.y }
  } else {
    payload.teleport_distance = Number(input.teleportDistance)
  }
  const entries = input.teleportPassengers || []
  if (!entries.length) return true
  if (!Array.isArray(spell.teleport_companions) || !spell.companions) return false
  const allowed = new Set(spell.teleport_companions)
  const maximum = Number(spell.companions.max ?? 0)
  const seen = new Set<string>()
  const rows: JsonRecord[] = []
  for (const entry of entries) {
    if (!entry.actorId || seen.has(entry.actorId) || !allowed.has(entry.actorId)) return false
    seen.add(entry.actorId)
    if (grid) {
      if (!entry.cell) return false
      rows.push({
        actor_id: entry.actorId,
        target_cell: { x: entry.cell.x, y: entry.cell.y },
      })
    } else {
      rows.push({ actor_id: entry.actorId })
    }
  }
  if (rows.length > maximum) return false
  payload.teleport_passengers = rows
  return true
}

/**
 * Single builder for `cast_spell` payloads shared by staging and dry-run preview.
 * Returns `null` when the cast is not sendable (e.g. turned area without angle).
 */
export function buildCastPayload(input: CastPayloadInput): JsonRecord | null {
  const { spell } = input
  const ids = input.targets.filter(Boolean)
  const payload: JsonRecord = {
    type: 'cast_spell',
    actor_id: input.actorId,
    spell_ref: spell.spell_ref,
    slot_level: input.slotLevel,
  }
  if (spell.area_aim === 'angle') {
    if (spell.chosen_subject) return null
    if (input.degrees === null) return null
    payload.direction_deg = input.degrees
  } else if (spell.mode === 'area' && input.origin) {
    payload.area_origin = { x: input.origin.x, y: input.origin.y }
    if (spell.chosen_subject && ids.length) {
      if (ids.length > 1) payload.target_ids = ids
      else payload.target_id = ids[0]
    }
  } else if (ids.length > 1) {
    payload.target_ids = ids
  } else if (ids.length === 1) {
    payload.target_id = ids[0]
  }
  if (input.originActorId) payload.origin_actor_id = input.originActorId
  if (spell.resist_choice?.length) payload.resist_type = input.resistType
  if (spell.mode === 'teleport' && !addTeleportFields(payload, input)) return null
  if (input.spendLuck) payload.spend_luck = true
  if (input.overchannel) payload.overchannel = true
  return payload
}

/** Range scope projected by the server for the chosen cast origin. */
export function castRangeScope(
  spell: CastPayloadSpell | null | undefined,
  originActorId: string,
): RulesetRangeScope | null {
  if (!spell) return null
  if (originActorId && spell.origin_range_scopes) {
    if (Object.prototype.hasOwnProperty.call(spell.origin_range_scopes, originActorId)) {
      return spell.origin_range_scopes[originActorId] ?? null
    }
  }
  return spell.range_scope ?? null
}

/** Creature name a point-less area falls back to centering on, or `''`. */
export function fallbackAnchorName(
  spell: (CastPayloadSpell & { area_anchor?: string }) | null | undefined,
  targets: string[],
  origin: GridPoint | null,
  enabled: boolean,
  nameOf: (id: string) => string,
): string {
  if (!enabled || origin || spell?.area_anchor !== 'target') return ''
  const first = targets.find(Boolean)
  return first ? nameOf(first) : ''
}
