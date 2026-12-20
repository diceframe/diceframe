import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { GridPoint } from './battleView'
import type { CastOriginOption, RulesetRangeScope } from './types'

export type { CastOriginOption }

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
  spendLuck: boolean
  overchannel: boolean
  originActorId?: string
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
  if (spell.mode === 'teleport') payload.teleport_distance = Number(input.teleportDistance)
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
