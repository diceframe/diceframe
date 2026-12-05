import type { JsonObject } from '@/api/types'
import type { GridPoint } from './battleView'

/** The shape fields of a spell the panel reads while building a cast. */
export interface CastPayloadSpell {
  spell_ref: string
  mode?: string
  origin_mode?: string
  /** `subject: chosen` — the area still names its victims (Sleep). */
  chosen_subject?: boolean
  resist_choice?: string[]
}

export interface CastPayloadInput {
  actorId: string
  spell: CastPayloadSpell
  slotLevel: number | string
  /** Targets the player named; empty is legal once an origin is chosen. */
  targets: string[]
  origin: GridPoint | null
  /** Aim of a face-anchored cube; `null` means this aim yields no angle. */
  degrees: number | null
  resistType: string
  teleportDistance: number | string
  spendLuck: boolean
  overchannel: boolean
}

/**
 * The one builder for a `cast_spell` payload (S0-GEO4 step 3).
 *
 * Both the staged intent and the dry-run preview go through it, because the
 * preview exists to answer "who would this hit": if it built its own payload,
 * the two could drift and the overlay would preview a cast nobody can send.
 * Everything here is mechanical — the server still validates and settles.
 *
 * `null` means "this is not a cast the panel may send" (no angle for a face
 * cube). Callers must not stage or preview in that case.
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
  if (spell.origin_mode === 'face') {
    // 贴面立方（"从你身上展开"）不点名目标：它需要一个朝向。被点中的生物只
    // 是"朝那边"的意思，谁在范围内仍由服务端按几何决定。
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
  if (spell.resist_choice?.length) payload.resist_type = input.resistType
  if (spell.mode === 'teleport') payload.teleport_distance = Number(input.teleportDistance)
  if (input.spendLuck) payload.spend_luck = true
  if (input.overchannel) payload.overchannel = true
  return payload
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
