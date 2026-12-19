import type { JsonObject, RulesetRangeScope } from '@/api/types'
import type { GridCell, GridPoint } from './battleView'

/** One chosen teleport companion; `cell` is required only for a grid cast. */
export interface TeleportPassengerInput {
  actorId: string
  cell: GridCell | null
}

/** One server-projected cast origin: a creature whose space is borrowed (S0-F42). */
export interface CastOriginOption {
  actor_id: string
  name: string
  range_ft?: number
  available?: boolean
  blocked_reason?: string
  senses?: unknown[]
}

/** The shape fields of a spell the panel reads while building a cast. */
export interface CastPayloadSpell {
  spell_ref: string
  mode?: string
  origin_mode?: string
  /** The caster's own range scope, in cells when the board gates the click. */
  range_scope?: RulesetRangeScope | null
  /** Scopes measured from a borrowed cast origin, keyed by its actor id. */
  origin_range_scopes?: Record<string, RulesetRangeScope | null>
  /**
   * What a board click means for this area (server projection, S0-GEO5):
   * `'angle'` = which way it points (cone, line, face-origin cube), so the cast
   * carries `direction_deg`. The panel does not infer it from `shape` — that
   * table lives in `apex.needs_direction` on the server.
   *
   * A cone's and a line's apex is chosen too, but by the rules: eight points on
   * the caster's footprint, narrowed to the one that does not cover the caster
   * and sits closest to the aim (S0-GEO6). The panel draws that apex and lets
   * the server derive the same one, rather than sending a point of its own.
   */
  area_aim?: 'point' | 'angle'
  /** `subject: chosen` — the area still names its victims (Sleep). */
  chosen_subject?: boolean
  resist_choice?: string[]
  /** Teleport declarations (S0-MV S3); absent on spells without companions. */
  companions?: { max: number; within_ft: number; arrival_ft: number }
  teleport_companions?: string[]
}

export interface CastPayloadInput {
  actorId: string
  spell: CastPayloadSpell
  slotLevel: number | string
  /** Targets the player named; empty is legal once an origin is chosen. */
  targets: string[]
  origin: GridPoint | null
  /** Aim of a turned area, in degrees; `null` means this aim yields no angle. */
  degrees: number | null
  resistType: string
  teleportDistance: number | string
  /** Board combat: the cast names a destination cell instead of a distance. */
  grid?: boolean
  teleportCell?: GridCell | null
  teleportPassengers?: TeleportPassengerInput[]
  spendLuck: boolean
  overchannel: boolean
  /** Borrowed cast origin (S0-F42); empty or absent = the caster's own space. */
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
function addTeleportFields(payload: JsonObject, input: CastPayloadInput): boolean {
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
  const rows: JsonObject[] = []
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
 * The one builder for a `cast_spell` payload (S0-GEO4 step 3).
 *
 * Both the staged intent and the dry-run preview go through it, because the
 * preview exists to answer "who would this hit": if it built its own payload,
 * the two could drift and the overlay would preview a cast nobody can send.
 * Everything here is mechanical — the server still validates and settles.
 *
 * `null` means "this is not a cast the panel may send" (no angle for a turned
 * area). Callers must not stage or preview in that case.
 */
export function buildCastPayload(input: CastPayloadInput): JsonObject | null {
  const { spell } = input
  const ids = input.targets.filter(Boolean)
  const payload: JsonObject = {
    type: 'cast_spell',
    actor_id: input.actorId,
    spell_ref: spell.spell_ref,
    slot_level: input.slotLevel,
  }
  // 单目标继续用 target_id，多目标才用 target_ids，两者互斥。
  if (spell.area_aim === 'angle') {
    // 会转的区域（锥 / 线 / 贴面立方）：玩家给的是一个方向，谁在范围内由服务端按
    // 几何定。发不发**顶点**分两种形状（S0-GEO6）：锥与线的顶点是 footprint 上
    // 的一个点，服务端会按方向替我们挑一个不自伤的，所以这里可以不发；贴面立方
    // 的顶点是"从哪个面张开"，发一个落点反而会被校验层拒。
    //
    // "又要朝向又要点名"（`subject: chosen` 的锥/线）今天没有表达面：角度与
    // `target_ids` 一起发会被服务端按贴面立方那条拒。宁可 stage 不出来，也不发
    // 一条悄悄丢掉点名的意图——那会把"只烧这几个人"变成"烧整个锥里的人"。
    if (spell.chosen_subject) return null
    if (input.degrees === null) return null
    payload.direction_deg = input.degrees
  } else if (spell.mode === 'area' && input.origin) {
    // 落点就是落点：区域罩住谁由几何决定，所以不再把"点中的那个人"当锚点发
    // 出去——那会把球挪到别人脚下。只有 `subject: chosen` 还要点名，且必须是
    // 圈里的人（服务端求交，报圈外的人不会因此被影响）。
    payload.area_origin = { x: input.origin.x, y: input.origin.y }
    if (spell.chosen_subject && ids.length) {
      if (ids.length > 1) payload.target_ids = ids
      else payload.target_id = ids[0]
    }
  } else if (ids.length > 1) payload.target_ids = ids
  else payload.target_id = ids[0]
  if (input.originActorId) payload.origin_actor_id = input.originActorId
  if (spell.resist_choice?.length) payload.resist_type = input.resistType
  if (spell.mode === 'teleport' && !addTeleportFields(payload, input)) return null
  if (input.spendLuck) payload.spend_luck = true
  if (input.overchannel) payload.overchannel = true
  return payload
}

/**
 * The range scope the board should light for this cast (S0-F42).
 *
 * With a borrowed origin the server projects `origin_range_scopes[origin]`,
 * measured from that creature's space; without one (or without a projection
 * for it) the caster's own `range_scope` applies. Never re-derive cells here.
 */
export function castRangeScope(
  spell: CastPayloadSpell | null | undefined, originActorId: string,
): RulesetRangeScope | null {
  if (!spell) return null
  if (originActorId && spell.origin_range_scopes) {
    if (Object.prototype.hasOwnProperty.call(spell.origin_range_scopes, originActorId)) {
      return spell.origin_range_scopes[originActorId] ?? null
    }
  }
  return spell.range_scope ?? null
}

/**
 * The creature a **point-less** area centers on, or `''` when that is not what
 * would happen (G4-4's fallback made visible).
 *
 * The rule is not "the first target wins": a face-origin cube, a cone and a
 * line all start on the caster no matter who is named. The server therefore
 * projects `area_anchor` and this reads it, instead of restating the table in
 * TypeScript — the card saying "centers on the goblin" while the ball lands on
 * the caster is exactly the kind of lie a second copy produces.
 *
 * `enabled` is the panel's "this spell can be placed at all" (a board, my turn,
 * an un-turned shape): in theater there is no area to center, and the card
 * already says so.
 */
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
