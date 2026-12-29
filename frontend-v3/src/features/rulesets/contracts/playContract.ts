import type { JsonRecord } from '@/api/modules/rulesetGameplay'

/**
 * Ruleset-agnostic gameplay projection contracts shared by generic play pages
 * and ruleset-specific UI modules. These mirror server projections; keep
 * ruleset-private payload fields in the owning ruleset module instead.
 */

export interface RulesetGridWall {
  id?: string
  x0: number
  y0: number
  x1: number
  y1: number
  blocks_movement?: boolean
  /** S0-GEO15: default true when absent (old payloads). */
  blocks_sight?: boolean
  /** S0-GEO15: default true when absent (old payloads). */
  blocks_light?: boolean
  door?: boolean
  door_state?: string
}

/** One projected wall-shaped zone centre line with its three channel facts. */
export interface RulesetGridZoneWall {
  x0: number
  y0: number
  x1: number
  y1: number
  blocks_movement: boolean
  blocks_sight: boolean
  blocks_light: boolean
}

/** One projected grid zone: what the board draws, never a judgement input. */
export interface RulesetGridZone {
  id: string
  shape: string
  level: string
  difficult_terrain: boolean
  magical: boolean
  darkness: boolean
  cells: string[]
  wall?: RulesetGridZoneWall
}

export interface RulesetGridTerrain {
  difficult?: Array<[number, number]>
  deep_water?: Array<[number, number]>
  obscured?: {
    lightly?: Array<[number, number]>
    heavily?: Array<[number, number]>
  }
}

export interface RulesetGridBoard {
  id?: string
  width: number
  height: number
  cell_size?: number
  walls?: RulesetGridWall[]
  terrain?: RulesetGridTerrain
  /** Server-projected party visibility (S0-GEO15); absent on old payloads. */
  visible_cells?: Array<string | [number, number]>
}

export interface RulesetRangeScope {
  kind?: string
  cells?: Array<string | number>
}

export interface RulesetClassResource {
  id: string
  name: string
  current: number
  maximum: number
}

export interface RulesetCombatActor {
  actor_id: string
  name: string
  kind?: string
  side?: string
  hp?: number
  max_hp?: number
  temp_hp?: number
  armor_class?: number
  ac?: number
  position?: number
  /** Familiar-attack row only: distance from the commanded familiar in feet. */
  distance_ft?: number
  spatial_position?: {
    x: number
    y: number
    footprint?: { w: number; h: number }
  } | null
  conditions?: Record<string, unknown>
  zones?: string[]
  concentrating?: string
  is_dead?: boolean
  class_resources?: RulesetClassResource[]
}

export interface RulesetCombatWeapon {
  id?: string
  weapon_ref?: string
  name: string
  damage?: string
  damage_two_handed?: string
  range?: number
  long_range?: number
  thrown_range?: number
  unarmed?: boolean
  attack_bonus?: number
}

export interface RulesetCunningStrikeMenu {
  available?: boolean
  dice: number
  count: number
  effects: string[]
  costs: Record<string, number>
  names?: Record<string, string>
}

export interface CastOriginOption {
  actor_id: string
  name: string
  range_ft?: number
  available?: boolean
  blocked_reason?: string
  senses?: unknown[]
}

/** Ruleset-neutral spell branch option (`branch` part projection). */
export interface RulesetBranchOption {
  id: string
  route: string
  cost?: string
  max_spell_level?: number
  player_text?: string
}

export interface RulesetCombatSpell {
  spell_ref: string
  name: string
  level?: number
  casting_time?: string
  mode?: string
  shape?: string
  size_ft?: number
  length_ft?: number
  width_ft?: number
  origin_mode?: string
  area_aim?: 'point' | 'angle'
  area_anchor?: string
  chosen_subject?: boolean
  target_count?: number
  upcast_target_count?: number
  repeat_targets?: boolean
  target_scope?: string
  target_side?: string
  available_slot_levels: number[]
  range?: number
  range_base?: number
  range_scope?: RulesetRangeScope | null
  origin_range_scopes?: Record<string, RulesetRangeScope | null>
  resist_choice?: string[]
  damage_type_choice?: string[]
  branches?: RulesetBranchOption[]
  replicate_options?: RulesetCombatSpell[]
  armor_class_bonus?: number
  ritual?: boolean
  ritual_only?: boolean
  blocked_reason?: string
  /** S0-MV S3 teleport declaration: passengers this cast may carry and how far they land. */
  companions?: { max: number; within_ft: number; arrival_ft: number }
  /** S0-MV S3 teleport declaration: what happens to every traveller on a blocked landing. */
  failed_arrival?: { damage: string; damage_type: string }
  /** Server-projected ids that may ride along right now (same predicates as validation). */
  teleport_companions?: string[]
  /** Summon declarations: template kind and selectable forms (when the template has forms). */
  summon_kind?: string
  /** Statblock summons: a form carrying its own `creature_type` needs no type choice. */
  summon_forms?: Array<{ id: string; name: string; creature_type?: string; remains_kind?: string }>
  /** Statblock summons: creature types the ordinary form pool is chosen from. */
  summon_creature_types?: string[]
  /** Remains summons: the bonus-action command declaration. */
  summon_control?: { cost?: string; range_ft?: number; hours?: number }
  /** Remains summons: per-slot animation / reassert head counts. */
  summon_counts?: Record<string, { base?: number; per_slot?: number }>
  /** OPEN-S1: adjudication declaration rows. */
  adjudication?: boolean
  /** Whether the cast leaves a pending free-text request for the GM. */
  needs_gm_reply?: boolean
  target_kind?: string
  required_targets?: boolean
  description?: string
  school?: string
  duration?: string
  range_text?: string
  components?: string[]
  material_text?: string
  concentration?: boolean
}

export interface RulesetAdjudicationDeclaration {
  kind: string
  label: string
  scene?: string
  anchor?: string
  gm_confirmed?: boolean
}

export interface RulesetAdjudicationAutoFact {
  slot: string
  target?: string
  id?: string
  fact_id?: string
}

export interface RulesetAdjudication {
  adjudication_id: string
  status: 'pending' | 'resolved' | string
  actor_id: string
  spell_ref: string
  spell_name?: string
  level?: number
  slot_level?: number
  ritual?: boolean
  target_ids?: string[]
  declarations?: RulesetAdjudicationDeclaration[]
  auto_facts?: RulesetAdjudicationAutoFact[]
  created_at_minute?: number
  resolved_at_minute?: number
  text?: string
  description?: string
  school?: string
  casting_time?: string
  range_text?: string
  duration?: string
  concentration?: boolean
  components?: string[]
  material_text?: string
  branch?: string
  request_text?: string
  hint?: string
  material_check?: string
  actions?: { resolve?: Record<string, unknown> }
}

/** One familiar attack offered by the Pact of the Chain forgo-attack row. */
export interface RulesetFamiliarAttack {
  id: string
  name: string
  attack_bonus?: number
  damage?: string | unknown[]
  range?: number
  long_range?: number
}

export interface RulesetFamiliarAttackSummary {
  actor_id: string
  name: string
  hp?: number
  max_hp?: number
}

export interface ItemSpellRow {
  spell: string
  name?: string
  charge_cost: number
  slot_level?: number
  self_only?: boolean
  branches?: RulesetBranchOption[]
  replicate_options?: RulesetCombatSpell[]
}

export interface RulesetActivatableItem {
  item_ref: string
  item_target?: string
  name: string
  cost?: string
  /** Server-projected end action (e.g. "deactivate") when the item's effect is active. */
  action?: string
  target?: string
  charges?: number
  max_charges?: number
  spells?: ItemSpellRow[]
  spells_pending?: number
}

export interface RulesetTreasureTable {
  table_ref: string
  name: string
}

export interface RulesetCombatReactionFeature {
  feature_id: string
  name: string
  damage_multiplier?: number
}

export interface RulesetHitTriggerOption {
  trigger_id: string
  source?: string
  name?: string
  spell_ref?: string
  feature_id?: string
  damage_dice?: string
  damage_types?: string[]
  available_slot_levels?: number[]
  default_slot_level?: number
  heal?: boolean
  hit_dice_available?: number
  condition?: { code?: string; optional?: boolean }
  /** Item charge riders: pick min..min(max, available) charges for this hit. */
  charge_cost?: { min?: number; max?: number; available?: number }
}

export interface RulesetTriggerOfferSlot {
  slot_level: number
  free_cast?: boolean
}

export interface RulesetTriggerOffer {
  offer_id: string
  kind: string
  source_ref?: string
  name?: string
  cost?: {
    slot?: string
    reaction?: boolean
    resources?: Array<{ id?: string; amount?: number }>
  }
  slot_options?: RulesetTriggerOfferSlot[]
  preview?: JsonRecord
}

export interface RulesetPendingDecision {
  decision_id?: string
  id?: string
  kind: string
  assigned_to?: string
  title?: string
  prompt?: string
  description?: string
  options?: Array<string | JsonRecord>
  triggers?: RulesetHitTriggerOption[]
  spells?: RulesetCombatSpell[]
  features?: RulesetCombatReactionFeature[]
  attacker_id?: string
  attack_total?: number
  armor_class?: number
  critical?: boolean
  outcome_preview?: {
    attack_total?: number
    armor_class?: number
    critical?: boolean
    damage_amount?: number
    spells?: Array<{ spell_ref?: string; new_ac?: number; blocks_hit?: boolean }>
    features?: Array<{
      feature_id?: string
      effect_kind?: string
      damage_multiplier?: number
      reduced_damage?: number
      reduction_dice?: string
    }>
  }
  window_code?: string
  window_owner_id?: string
  resource_id?: string
  check?: JsonRecord
  damage_event?: JsonRecord
  die_sides?: number
  damage_sides?: number
  trigger?: string
  phase?: string
  max_picks?: number
  source_actor_id?: string
  offers?: RulesetTriggerOffer[]
  trigger_summary?: JsonRecord
  [key: string]: unknown
}

export type {
  RulesetEnemySpellcastingAction,
  RulesetEnemySpellcastingSpell,
  RulesetLegendaryActionDisplacement,
  RulesetLegendaryActionRow,
  RulesetLegendaryActionSkipRow,
} from './enemyActionsContract'

export interface RulesetCombatAction {
  type: string
  actor_id?: string
  target_id?: string
  host_id?: string
  cost?: string
  weapons?: RulesetCombatWeapon[]
  /** Familiar forgo-attack row (Pact of the Chain): the commanded familiar and its attacks. */
  familiar?: RulesetFamiliarAttackSummary
  attacks?: RulesetFamiliarAttack[]
  targets?: RulesetCombatActor[]
  spells?: RulesetCombatSpell[]
  unavailable_spells?: Array<{ spell_ref: string; name: string; blocked_reason: string }>
  /** Cast-time damage types for a fixed Multiattack combo or each named branch. */
  damage_type_choice?: string[]
  choice_damage_type_choices?: Record<string, string[]>
  origins?: CastOriginOption[]
  items?: RulesetActivatableItem[]
  tables?: RulesetTreasureTable[]
  decisions?: RulesetPendingDecision[]
  cunning_strike?: RulesetCunningStrikeMenu
  cleave_from?: string
  movement_remaining?: number
  diagonal_mode?: string
  diagonal_steps?: number
  capability_id?: string
  label?: string
  name?: string
  requires_target?: boolean
  /** Construct maneuver (S0-SUMMON S3): the strike is optional, a move-only press is legal. */
  optional_target?: boolean
  requires_active_form?: boolean
  target_kind?: string
  origin_limit_ft?: number
  /** Construct maneuver (S0-SUMMON S3): the position the origin is measured from. */
  origin_anchor_ft?: number
  costs?: Array<{ kind?: string; name: string; amount?: number; current?: number; maximum?: number }>
  payload?: {
    field: string
    kind: string
    options: unknown[]
    /** S5 shape payloads carry their geometry so the panel does not hardcode it. */
    shapes?: Record<string, {
      shape: string
      size_ft?: number
      length_ft?: number
      width_ft?: number
      origin_mode?: string
    }>
  }
  encounter_instance_id?: string
  lucky_available?: boolean
  overchannel_available?: boolean
  [key: string]: unknown
}

/** One addressable battlefield scene object projected by gameplay (S0-SUMMON S5). */
export interface RulesetSceneObject {
  id: string
  kind: string
  location?: { cell?: { x: number; y: number }; position?: number }
  size?: string
  attrs?: Record<string, unknown>
}

export interface RulesetCombatState {
  status?: string
  mode?: string
  round?: number
  current_actor_id?: string
  position_mode?: string
  board?: RulesetGridBoard | null
  reachable?: { cells: Record<string, number> } | null
  zones?: RulesetGridZone[]
  initiative?: string[]
  actors?: RulesetCombatActor[]
  /** Available scene objects (e.g. remains) projected by the server; absent when empty. */
  scene_objects?: RulesetSceneObject[]
  economy?: {
    action?: boolean
    bonus_action?: boolean
    reaction?: boolean
    movement?: number
    attacks_remaining?: number
  }
  pending_decisions?: RulesetPendingDecision[]
  condition_catalog?: Array<{ id: string; name: string; summary: string }>
  [key: string]: unknown
}

/** Open travel/wilderness scene projected by the server gameplay payload. */
export interface RulesetGameplayScene {
  id: string
  occurrence_id: string
  title?: string
  premise: string
  source?: string
  at_ref: string
  remaining_minutes: number
  edge?: { walked_miles?: number }
  warning?: { cues?: Array<{ count: number; name: string }> }
  present: Array<{ creature_id: string; count: number; name: string }>
  enemies?: JsonRecord[]
  difficulty?: {
    difficulty?: string
    xp?: number
    blocked?: boolean
    reasons: string[]
    unpriced?: string[]
  }
}
