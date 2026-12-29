import { api } from '../client'
import type { PlayViewerQuery } from './games'

export interface Coc7SanityStatus {
  actor_uid: string
  sanity: number
  max_sanity: number
  game_day: number
  day_start_san: number
  daily_loss: number
  indefinite_threshold: number
  madness_state: string
  permanent_insanity: boolean
  deceased: boolean
  bout: {
    active: boolean
    kind: string
    mode: string
    duration_rounds: number
    remaining_rounds: number
    symptom: string
  } | null
  phobias: string[]
  manias: string[]
  mythos_habituation: Record<string, number>
}

export interface Coc7CombatParticipant {
  actor_id: string
  name: string
  side: string
  dex?: number
  con?: number
  effective_dex?: number
  firearm_ready?: boolean
  hp?: number
  max_hp?: number
  major_wound: boolean
  unconscious: boolean
  dying: boolean
  dead: boolean
  stabilized?: boolean
  ammo?: number
  max_ammo?: number
  malfunction?: number
  jammed?: boolean
  melee_skill?: number
  dodge_skill?: number
  firearm_skill?: number
  first_aid_skill?: number
}

export interface Coc7PendingDefense {
  attack_id: string
  round: number
  attacker_id: string
  defender_id: string
  attacker_skill?: number
  attacker_roll: number
  attacker_verdict: string
  attacker_damage?: number
}

export interface Coc7AvailableAction {
  action: string
  actor_id: string
  targets?: string[]
  modes?: string[]
  attack_id?: string
  attacker_id?: string
  ammo?: number
  max_ammo?: number
  max_steps?: number
  action_points?: number
}

export interface Coc7CombatLogEntry {
  kind: string
  round?: number
  attacker_id?: string
  defender_id?: string
  actor_id?: string
  target_id?: string
  defense_mode?: string
  attacker_roll?: number
  attacker_verdict?: string
  defender_roll?: number | null
  defender_verdict?: string | null
  winner?: string
  roll?: number | null
  verdict?: string | null
  malfunctioned?: boolean
  hit?: boolean
  impaled?: boolean
  passed?: boolean
  ammo_remaining?: number
  damage_report?: {
    target_id: string
    damage: number
    before_hp: number
    after_hp: number
    major_wound_triggered?: boolean
    major_wound?: boolean
    unconscious?: boolean
    dying?: boolean
    dead?: boolean
    con_check?: { roll: number; threshold: number; passed: boolean } | null
  } | null
}

export interface Coc7CombatState {
  combat_id: string
  active: boolean
  round: number
  turn_order: string[]
  turn_index: number
  current_actor_id: string | null
  acted_this_round?: string[]
  pending_defense: Coc7PendingDefense | null
  outcome?: string
  participants: Record<string, Coc7CombatParticipant>
  log: Coc7CombatLogEntry[]
  available_actions?: Coc7AvailableAction[]
  viewer_role?: 'gm' | 'acting' | 'defending' | 'waiting'
}

export interface Coc7ChaseParticipant {
  actor_id: string
  name: string
  role: 'pursuer' | 'quarry' | string
  mov?: number
  dex?: number
  position: number
  max_action_points?: number
  action_points?: number
  status: 'active' | 'escaped' | 'caught' | string
}

export interface Coc7ChaseHazard {
  label: string
  skill_key: string
  difficulty: string
  delay_steps: number
}

export interface Coc7ChaseLogEntry {
  kind?: string
  round?: number
  actor_id: string
  from_position?: number
  new_position: number
  ap_spent?: number
  action_points_remaining?: number
  hazard?: {
    slot: number
    label: string
    skill_key?: string
    roll: number
    verdict: string
    passed: boolean
  } | null
  caught_ids?: string[]
  outcome: string
  active: boolean
  next_actor_id?: string | null
  next_round?: number
  round_replenished?: boolean
}

export interface Coc7ChaseState {
  chase_id: string
  active: boolean
  mode: 'on_foot' | 'vehicle' | string
  track_length: number
  round: number
  turn_order: string[]
  turn_index: number
  current_actor_id: string | null
  acted_this_round?: string[]
  participants: Record<string, Coc7ChaseParticipant>
  hazards: Record<string, Coc7ChaseHazard>
  outcome: string
  log: Coc7ChaseLogEntry[]
  available_actions?: Coc7AvailableAction[]
  viewer_role?: 'gm' | 'acting' | 'waiting'
}

export interface Coc7GameplayStatus {
  runtime_id: string
  runtime_version: number
  branch_epoch: number
  sanity: Record<string, Coc7SanityStatus>
  combat?: Coc7CombatState | null
  chase?: Coc7ChaseState | null
}

export interface Coc7EncounterResponse {
  ok: boolean
  result?: Record<string, unknown>
  coc7?: Coc7GameplayStatus
  error?: string
  error_code?: string
}

export interface Coc7CarryoverExport {
  schema_version: number
  source_run_id: string
  target_campaign_id: string
  exported_at: string
  investigator: Record<string, unknown>
  coc7_carryover: {
    phobias: string[]
    manias: string[]
    mythos_habituation: Record<string, number>
    permanent_insanity: boolean
    madness_state: string
    therapy_sessions: number
  }
  growth_history: Array<{
    receipt_id: string
    changes: Array<{ skill_id: string; label: string; before: number; after: number }>
  }>
  stripped_categories: string[]
}

function withViewer(path: string, viewer?: PlayViewerQuery): string {
  if (!viewer) return path
  const sp = new URLSearchParams()
  if (viewer.user) sp.set('user', viewer.user)
  if (viewer.share) sp.set('share', viewer.share)
  if (viewer.delegate) sp.set('delegate', '1')
  const qs = sp.toString()
  return qs ? `${path}${path.includes('?') ? '&' : '?'}${qs}` : path
}

export const coc7Api = {
  getStatus: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; coc7: Coc7GameplayStatus }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/coc7/status`, viewer),
      { cache: 'no-store' },
    ),

  getCarryover: (gameKey: string, uid: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; carryover: Coc7CarryoverExport }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/coc7/carryover/${encodeURIComponent(uid)}`, viewer),
    ),

  encounterAction: (
    gameKey: string,
    action: string,
    payload: Record<string, unknown> = {},
    viewer?: PlayViewerQuery,
  ) =>
    api<Coc7EncounterResponse>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/coc7/encounter`, viewer),
      {
        method: 'POST',
        body: JSON.stringify({ action, payload }),
      },
    ),
}
