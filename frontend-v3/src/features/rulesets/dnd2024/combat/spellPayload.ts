import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { UNTURNED_AREA_SHAPES, type GridCell, type GridPoint } from './battleView'
import type { CastOriginOption, RulesetCombatSpell, RulesetRangeScope } from '@/features/rulesets/contracts/playContract'

export type { CastOriginOption }

/** One chosen teleport companion; `cell` is required only for a grid cast. */
export interface TeleportPassengerInput {
  actorId: string
  cell: GridCell | null
}

export interface CastPayloadSpell {
  spell_ref: string
  level?: number
  mode?: string
  origin_mode?: string
  range_scope?: RulesetRangeScope | null
  origin_range_scopes?: Record<string, RulesetRangeScope | null>
  area_aim?: 'point' | 'angle'
  chosen_subject?: boolean
  resist_choice?: string[]
  damage_type_choice?: string[]
  remove_condition_choices?: string[]
  area_anchor?: string
  /** Teleport declarations (S0-MV S3); absent on spells without companions. */
  companions?: { max: number; within_ft: number; arrival_ft: number }
  teleport_companions?: string[]
  range?: number
  range_base?: number
  /** Summon declarations: selectable forms when the spell projects any. */
  summon_kind?: string
  summon_forms?: Array<{ id: string; name: string; creature_type?: string; remains_kind?: string }>
  /** Statblock summons: creature types the ordinary form pool is chosen from. */
  summon_creature_types?: string[]
  /** Remains summons: the bonus-action command declaration. */
  summon_control?: { cost?: string; range_ft?: number; hours?: number }
  /** Remains summons: per-slot animation / reassert head counts. */
  summon_counts?: Record<string, { base?: number; per_slot?: number }>
}

export interface CastPayloadInput {
  actorId: string
  spell: CastPayloadSpell
  slotLevel: number | string
  targets: string[]
  origin: GridPoint | null
  degrees: number | null
  resistType: string
  /** Chosen damage type when the spell declares `damage_type_choice`. */
  damageType?: string
  removeCondition?: string
  teleportDistance: number | string
  /** Board combat: the cast names a destination cell instead of a distance. */
  grid?: boolean
  teleportCell?: GridCell | null
  teleportPassengers?: TeleportPassengerInput[]
  /** Summon form id (required when the spell projects selectable forms). */
  summonForm?: string
  /** Statblock summon creature type (required when the pool declares several). */
  summonCreatureType?: string
  /** Theater summon destination distance from the caster. */
  summonDistance?: number | string
  /** Grid summon destination cell. */
  summonCell?: GridCell | null
  /** Theater construct placement distance from the caster. */
  constructDistance?: number | string
  /** Grid construct placement cell. */
  constructCell?: GridCell | null
  /** Remains summons: scene-object ids (gameplay combat.scene_objects) whose remains are animated. */
  summonRemains?: string[]
  /** Remains summons: the caster's undead whose control is reasserted. */
  summonReassert?: string[]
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

/** Whether one summon actor can be reasserted by this spell's caster (`reassert` or `''`). */
export function isReassertSummon(
  actor: { kind?: string; source_spell_ref?: string; owner_actor_id?: string } | null | undefined,
  spell: CastPayloadSpell | null | undefined,
  casterId: string,
): boolean {
  if (!actor || actor.kind !== 'summon' || !spell) return false
  const source = String(actor.source_spell_ref || '').replace(/^spell:/, '')
  if (!source || source !== spell.spell_ref.replace(/^spell:/, '')) return false
  return Boolean(casterId) && String(actor.owner_actor_id || '') === casterId
}

/** Whether one scene object can be animated (`'animate'`), i.e. corpse or bones. */
export function remainsObjectKind(
  object: { kind?: string } | null | undefined,
): 'animate' | '' {
  if (!object) return ''
  return object.kind === 'remains.corpse' || object.kind === 'remains.bones' ? 'animate' : ''
}

/** Whether one remains scene object can be animated by this spell's declared forms. */
export function isAnimatableRemains(
  object: { kind?: string; size?: string; attrs?: Record<string, unknown> | null } | null | undefined,
  spell: CastPayloadSpell | null | undefined,
): boolean {
  if (!spell || !object || remainsObjectKind(object) !== 'animate') return false
  const kind = object.kind === 'remains.corpse' ? 'corpse' : 'bones'
  const declared = (spell.summon_forms || [])
    .map(form => String(form.remains_kind || ''))
    .filter(Boolean)
  if (declared.length && !declared.includes(kind)) return false
  const size = String(object.size || '').toLowerCase()
  if (size && size !== 'small' && size !== 'medium') return false
  const creature = String(object.attrs?.creature_type || '').toLowerCase()
  return !creature || creature === 'humanoid'
}

/** Head count one remains slot animates or reasserts, from the server's counts. */
export function remainsCountLimit(
  spell: CastPayloadSpell | null | undefined,
  kind: 'animate' | 'reassert',
  slotLevel: number | string,
): number {
  const entry = spell?.summon_counts?.[kind]
  const base = Number(entry?.base ?? 0)
  const perSlot = Number(entry?.per_slot ?? 0)
  const level = Number(spell?.level ?? 0)
  const slot = Number(slotLevel)
  if (!Number.isFinite(slot)) return Math.max(0, base)
  return Math.max(0, base + perSlot * Math.max(0, slot - level))
}

/**
 * S0-SUMMON S4 remains cast: the corpse list (animate) or the servant list
 * (reassert), never a placement — the undead rises from the corpse's own
 * space and the server refuses `summon_distance` / `target_cell` here.
 */
function addRemainsFields(
  payload: JsonRecord, spell: CastPayloadSpell, input: CastPayloadInput,
): boolean {
  const remains = (input.summonRemains || []).map(String).filter(Boolean)
  const reassert = (input.summonReassert || []).map(String).filter(Boolean)
  if (!remains.length && !reassert.length) return false
  if (remains.length && reassert.length) return false
  const ids = remains.length ? remains : reassert
  if (new Set(ids).size !== ids.length) return false
  if (reassert.length) {
    // A reassert cast takes no form: those servants are already made.
    payload.summon_reassert = ids
    return true
  }
  // The server derives each undead form from the remains' own kind; a
  // remains summon never carries `summon_form` (it is rejected there).
  payload.summon_remains = ids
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
  if (spell.mode === 'preserve') {
    if (ids.length !== 1) return null
    payload.preserve_remains = ids[0]
  } else if (spell.area_aim === 'angle') {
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
  if (spell.remove_condition_choices?.length) {
    const chosenRemoval = String(input.removeCondition || '').trim()
    if (!chosenRemoval || !spell.remove_condition_choices.includes(chosenRemoval)) return null
    payload.remove_condition = chosenRemoval
  }
  if (spell.resist_choice?.length) payload.resist_type = input.resistType
  if (spell.damage_type_choice?.length) {
    const chosenType = String(input.damageType || '').trim()
    if (!chosenType || !spell.damage_type_choice.includes(chosenType)) return null
    payload.damage_type = chosenType
  }
  if (spell.mode === 'teleport' && !addTeleportFields(payload, input)) return null
  if (spell.mode === 'summon' && spell.summon_kind === 'remains') {
    if (!addRemainsFields(payload, spell, input)) return null
  } else if (spell.mode === 'summon') {
    const forms = Array.isArray(spell.summon_forms) ? spell.summon_forms : []
    let formType = ''
    if (forms.length) {
      const form = String(input.summonForm || '').trim()
      const chosen = forms.find(item => item.id === form)
      if (!chosen) return null
      // Statblock summons name a catalogue form with `form_ref`; templates keep `summon_form`.
      if (spell.summon_kind === 'statblock') payload.form_ref = chosen.id
      else payload.summon_form = chosen.id
      formType = String(chosen.creature_type || '')
    }
    const types = Array.isArray(spell.summon_creature_types) ? spell.summon_creature_types : []
    if (formType) {
      // A form that carries its own creature type (Pact of the Chain forms) needs no choice.
      payload.summon_creature_type = formType
    } else if (types.length > 1) {
      const chosenType = String(input.summonCreatureType || '').trim()
      if (!types.includes(chosenType)) return null
      payload.summon_creature_type = chosenType
    } else if (types.length === 1) {
      const chosenType = String(input.summonCreatureType || '').trim()
      if (chosenType && chosenType !== types[0]) return null
      if (chosenType) payload.summon_creature_type = chosenType
    }
    if (input.grid) {
      if (!input.summonCell) return null
      payload.target_cell = { x: input.summonCell.x, y: input.summonCell.y }
    } else {
      const raw = input.summonDistance
      const distance = typeof raw === 'number' ? raw : Number(String(raw ?? '').trim())
      if (!Number.isInteger(distance) || distance === 0) return null
      const range = Math.max(0, Number(spell.range_base ?? spell.range ?? 0) || 0)
      if (range > 0 && Math.abs(distance) > range) return null
      payload.summon_distance = distance
    }
  }
  if (spell.mode === 'construct') {
    // S0-SUMMON S3: a construct is placed like a summon, but the cast never
    // sends summon fields; the optional strike target rides target_id above.
    if (input.grid) {
      if (!input.constructCell) return null
      payload.target_cell = { x: input.constructCell.x, y: input.constructCell.y }
    } else {
      const raw = input.constructDistance
      const distance = typeof raw === 'number' ? raw : Number(String(raw ?? '').trim())
      if (!Number.isInteger(distance) || distance === 0) return null
      const range = Math.max(0, Number(spell.range_base ?? spell.range ?? 0) || 0)
      if (range > 0 && Math.abs(distance) > range) return null
      payload.construct_distance = distance
    }
  }
  if (input.spendLuck) payload.spend_luck = true
  if (input.overchannel) payload.overchannel = true
  return payload
}

/** Placeable grid area for a staged area spell, or `null` when it needs none. */
export function castPlaceableArea(
  spell: RulesetCombatSpell | null | undefined,
  originActorId: string,
): {
  shape: string
  size_ft: number
  length_ft: number
  width_ft: number
  origin_mode?: string
  area_aim: 'point' | 'angle'
  range_scope: RulesetRangeScope | null
} | null {
  if (!spell || spell.mode !== 'area') return null
  const aim = spell.area_aim ?? 'point'
  const shape = String(spell.shape || '')
  if (aim !== 'angle' && (spell.origin_mode ?? 'center') !== 'center') return null
  if (aim !== 'angle' && !UNTURNED_AREA_SHAPES.has(shape)) return null
  return {
    shape,
    size_ft: Number(spell.size_ft || 0),
    length_ft: Number(spell.length_ft || 0),
    width_ft: Number(spell.width_ft || 0),
    origin_mode: spell.origin_mode,
    area_aim: aim,
    range_scope: castRangeScope(spell, originActorId),
  }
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
