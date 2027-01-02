import type { CharacterPortrait, SceneImageRef } from './media'

export interface GamePartyPreview {
  user_id?: string
  character_name?: string
  portrait?: CharacterPortrait | null
}

export interface GameSummary {
  game_key: string
  world_name?: string
  world_id?: string
  rule_id?: string
  rule_name?: string
  gm_title?: string
  scene_image?: SceneImageRef | null
  scene?: string
  state?: string
  language?: string
  solo_mode?: boolean
  play_mode?: string
  combat_active?: boolean
  party_preview?: GamePartyPreview[]
  last_recap?: string
  narrative_perspective?: 'auto' | 'immersive' | 'third_person' | string
  run_id?: string
  gm_uid?: string
  round_number?: number
  player_count?: number
  max_players?: number
  total_llm_calls?: number
  total_tokens?: number
  started_at?: string
  last_activity?: string
  seed_code?: string
  [key: string]: unknown
}

export interface PercentileDice {
  units: number
  tens: number[]
  candidates: number[]
  taken_index: number
  bonus_dice: number
  penalty_dice: number
}

export interface PendingPlayerRoll {
  token: string
  checks: Array<{ id: string; actor_name: string; label: string; dice: string }>
}

export interface CheckResult {
  actor_control?: 'human' | 'ai' | 'unclaimed'
  player_roll_batch?: boolean
  check_id?: string
  label?: string
  actor_uid?: string
  actor_name?: string
  dice?: string
  dice_mechanic?: string
  percentile_dice?: PercentileDice
  attribute?: string | null
  skill?: string
  roll?: number
  rolls?: number[]
  modifier?: number
  modifier_breakdown?: string | null
  total?: number
  dc?: number
  threshold?: number
  hard_threshold?: number
  extreme_threshold?: number
  difficulty?: string
  verdict_code?: string
  verdict?: string
  is_critical?: boolean
  is_fumble?: boolean
  advantage_mode?: string
  dc_reason?: string | null
  advantage_reason?: string | null
  modifier_reason?: string | null
  luck_spend_available?: boolean
  luck_cost?: number | null
  luck_decision?: string
  luck_spent?: number
  luck_remaining?: number
  push?: {
    status: 'pending' | 'requested' | 'offered' | 'resolved' | 'declined' | 'rejected' | string
    reason?: string
    consequence?: string
    decision_reason?: string
    failed?: boolean
  }
  [key: string]: unknown
}

export interface StorySegment {
  id: string
  kind: 'narration' | 'dialogue'
  text: string
  speaker_id?: string
  speaker_name?: string
  portrait?: CharacterPortrait | null
}

export interface StorySequence {
  version: 1
  segments: StorySegment[]
}

export interface LogEntry {
  round?: number
  gm_response?: string
  state_changes?: string[]
  player_actions?: unknown
  actions?: unknown
  swipes?: Array<string | { gm_response?: string; text?: string; story?: StorySequence }>
  current_swipe?: number
  tags_summary?: Record<string, unknown>
  check_results?: CheckResult[]
  story_recaps?: Array<{ id?: string; text: string; from_round?: number; to_round?: number }>
  story?: StorySequence
  scene_image?: { reference?: SceneImageRef; prompt?: string; status?: string }
  [key: string]: unknown
}

export interface PrivateMessage {
  id?: string
  text?: string
  user_id?: string
  round?: number
  character_name?: string
  speaker?: string
  recipient?: string
  at?: string
  [key: string]: unknown
}

export interface PlotQuestItem {
  id?: string
  quest_id?: string
  title?: string
  name?: string
  status?: string
  progress?: string
  description?: string
}

export interface PlotRelationItem {
  npc_name?: string
  name?: string
  npc?: string
  tier?: string
  status?: string
  attitude?: string
  notes?: string
  note?: string
}

export interface PlotDecisionItem {
  round_number?: number
  round?: number
  description?: string
  text?: string
  summary?: string
  made_by?: string
}

export interface PlotTracker {
  quests?: PlotQuestItem[] | Record<string, PlotQuestItem>
  relations?: PlotRelationItem[] | Record<string, PlotRelationItem>
  decisions?: PlotDecisionItem[] | Record<string, PlotDecisionItem>
}

export interface PinnedMemory {
  id: string
  text: string
  round: number
  tokens: number
  created_by?: string
  created_at?: string
}

export interface TableChronicleProjection {
  pins: PinnedMemory[]
  pin_tokens: number
  pin_token_cap: number
  party_backstory: { text: string; updated_by?: string; updated_at?: string }
  director: { armed: boolean; preset?: string; text?: string }
  has_context_trace?: boolean
}

export interface TableSurfaceProjection {
  turn_strip: Array<{
    id: string
    name: string
    portrait?: CharacterPortrait | null
    kind: string
    state: string
    is_self?: boolean
  }>
  actor_summaries: Record<string, {
    subtitle?: string
    level?: number
    primary_vital?: { key: string; label: string; current: number; max: number; tone?: string } | null
    summary_stats: Array<{ key: string; label: string; value: string }>
    resource_chips: Array<{ key: string; label: string; current: number; max: number }>
  }>
  action_deck?: Array<{
    id: string
    source: string
    title: string
    category_label?: string | null
    cost_label?: string | null
    formula_hint?: string | null
    tone?: string
    composer_prefill?: { text: string; skill_key?: string } | null
  }>
}

export interface GameViewerIdentity {
  kind?: 'gm' | 'seat' | 'owner' | 'outsider' | string
  uid?: string
}

export interface RoundFailureDiagnostic {
  failure_id: string
  stage: 'check_planner' | 'narration' | 'rollback' | string
  failure_reason?: string
  error_code?: string
  message: string
  rolled_back?: boolean
  round?: number
  occurred_at?: string
  http_status?: number | null
  timeout_seconds?: number | null
  provider?: string
  model?: string
  upstream_summary?: string
  details?: string[]
}

export interface GameDetail {
  game_key: string
  run_id?: string
  viewer?: GameViewerIdentity | null
  world_name?: string
  world_id?: string
  rule_id?: string
  rule_name?: string
  gm_title?: string
  gm_uid?: string
  state?: string
  round_number?: number
  scene?: string
  scene_image?: SceneImageRef | null
  solo_mode?: boolean
  language?: string
  narrative_perspective?: 'auto' | 'immersive' | 'third_person' | string
  story_mode?: 'prose' | 'dialogue' | string
  player_access_open?: boolean
  has_room_password?: boolean
  multiplayer?: {
    state?: string
    ready_count?: number
    active_count?: number
    away_count?: number
    player_count?: number
    max_players?: number
    ready_players?: Array<{ user_id: string; character_name?: string }>
    waiting_players?: Array<{ user_id: string; character_name?: string }>
    away_players?: Array<{ user_id: string; character_name?: string } | string>
    ai_players?: Array<{ user_id: string; character_name?: string }>
    unclaimed_players?: Array<{ user_id: string; character_name?: string }>
    submitted_actions?: Array<{ user_id: string; character_name?: string; text: string; revision_count?: number }>
  }
  quick_actions?: string[]
  quick_actions_enabled?: boolean
  push_quick_confirm?: boolean
  plot_tracker?: PlotTracker
  table_chronicle?: TableChronicleProjection
  table_surface?: TableSurfaceProjection
  bonds?: Array<{ name?: string; subject?: string; tier: string; score?: number | null; note?: string }>
  pending_luck_decisions?: CheckResult[]
  pending_push_decisions?: CheckResult[]
  round_check_results?: CheckResult[]
  pending_player_roll?: PendingPlayerRoll | null
  manual_rolls?: Array<Record<string, unknown>>
  combat_extension?: Record<string, unknown> | null
  ruleset_runtime?: Record<string, unknown>
  last_round_failure?: RoundFailureDiagnostic | null
  [key: string]: unknown
}

export interface MemoryEntry {
  id?: string
  entity?: string
  title?: string
  type?: string
  relation?: string
  value?: string
  content?: string
  text?: string
  summary?: string
  confidence?: number
  round?: number
  kind?: string
  [key: string]: unknown
}

export interface RendezvousRoomResponse {
  room_code: string
  host_peer_id: string
  host_token: string
  websocket_url: string
  expires_at: string
  invitations: Array<{ peer_id: string; token: string }>
}

export interface GameMutationResponse {
  story_mode?: 'prose' | 'dialogue' | string
  ok?: boolean
  error?: string
  error_code?: string
  game_key?: string
  world_id?: string
  world_name?: string
  narration?: string
  players?: Array<Record<string, unknown>>
  round_number?: number
  state?: string
  seed_code?: string
  language?: string
  generated_password?: string
  adventure_binding?: Record<string, unknown>
  [key: string]: unknown
}
