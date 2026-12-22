export interface SceneImageRef {
  kind: 'builtin' | 'upload' | 'plugin' | 'asset' | 'generated'
  id?: string
  asset_id?: string
  plugin_id?: string
  path?: string
}

export interface CharacterPortrait {
  kind?: 'builtin' | 'upload' | 'plugin' | 'generated'
  id?: string
  asset_id?: string
  plugin_id?: string
  path?: string
  url?: string
  value?: string
}

export interface AiProvider {
  id: string
  name: string
  base_url: string
  api_format: 'openai' | 'anthropic' | string
  models: string[]
  model_capabilities?: Record<string, string>
  configured?: boolean
  masked?: string
}

export interface SecretStatus {
  configured?: boolean
  masked?: string
}

export interface AppConfig {
  ai_providers?: AiProvider[]
  llm_provider_ref?: string
  model?: string
  model_reasoning_effort?: string
  fallback1_enabled?: boolean
  fallback1_provider_ref?: string
  fallback1_model?: string
  fallback1_reasoning_effort?: string
  fallback2_enabled?: boolean
  fallback2_provider_ref?: string
  fallback2_model?: string
  fallback2_reasoning_effort?: string
  check_model_enabled?: boolean
  check_provider_ref?: string
  check_model?: string
  check_model_reasoning_effort?: string
  embedding_enabled?: boolean
  embedding_source?: 'external' | 'local' | string
  embedding_provider_ref?: string
  embedding_model?: string
  embedding_custom_mirror_url?: string
  embedding_local_model_id?: string
  embedding_max_input?: number
  embedding_model_catalog?: Array<Record<string, unknown>>
  embedding_config_revision?: string
  imagegen_enabled?: boolean
  imagegen_provider_ref?: string
  imagegen_model?: string
  imagegen_auto_scene?: boolean
  imagegen_manual_scene?: boolean
  imagegen_auto_storyboard?: boolean
  imagegen_style_prefix?: string
  imagegen_quality?: string
  imagegen_square_size?: string
  imagegen_landscape_size?: string
  imagegen_timeout_seconds?: number
  tts_provider?: string
  tts_provider_ref?: string
  tts_model?: string
  tts_audio_format?: string
  tts_cache_mb?: number
  tts_default_voice?: string; tts_gm_voice?: string; tts_player_voice?: string; kokoro_custom_mirror_url?: string
  asr_provider?: string
  asr_provider_ref?: string
  asr_model?: string
  asr_timeout_seconds?: number
  llm_generation_options?: {
    temperature?: number | null
    top_p?: number | null
    frequency_penalty?: number | null
    presence_penalty?: number | null
  }
  context_recent_rounds?: number
  model_request_timeout_seconds?: number
  narrative_max_tokens?: number
  character_gen_max_tokens?: number
  summary_max_tokens?: number
  brief_max_tokens?: number
  analysis_max_tokens?: number
  text_gen_max_tokens?: number
  proxy_enabled?: boolean
  proxy_url?: string
  proxy_source?: string
  proxy_supported?: boolean
  public_base_url?: string
  web_cors_origins?: string
  web_cors_origins_source?: string
  bot_token?: SecretStatus
  bot_token_source?: string
  access_password?: SecretStatus
  update_channel?: string
  test_timeout_seconds?: number
  assistant_agent_max_tokens?: number
  assistant_agent_task_max_tokens?: number
  game_defaults?: Record<string, unknown>
  [key: string]: unknown
}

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

export interface CharacterSkill {
  name: string
  value?: number
  effect?: string
  id?: string
}

export interface CharacterItem {
  name?: string; type?: string; damage?: number; damage_dice?: string
  slot?: string; quality?: string; qty?: number; effect?: string
  category?: string; note?: string; rarity?: string
  requires_attunement?: boolean; attuned?: boolean
  attunement_state?: string; attunement_requirement_text?: string
  [key: string]: unknown
}

export interface CharacterSheet {
  character_name?: string
  race?: string
  class?: string
  level?: number
  xp?: number
  level_up_points?: number
  hp?: number
  max_hp?: number
  mp?: number
  max_mp?: number
  san?: number
  max_san?: number
  gold?: number
  currency?: { amount?: number; label?: string; name?: string; unit?: string; base_unit?: string }
  resources?: Record<string, { current?: number; max?: number; min?: number }>
  attributes?: Record<string, number>
  skills?: Array<string | CharacterSkill>
  background?: string
  equipment?: CharacterItem[]
  inventory?: CharacterItem[]
  key_items?: CharacterItem[]
  conditions?: string[]; death_saves?: { successes?: number; failures?: number }
  portrait?: CharacterPortrait | null
  permanent_modifiers?: Array<{ id: string; kind: string; source_ref: string; name: string; effects: Array<{ op: string; ability: string; ability_name: string; bonus: number; maximum: number; before?: number; after?: number }>; applied_revision?: number }>
  [key: string]: unknown
}

export interface PlayerSeat {
  user_id: string
  character_name: string
  character_sheet?: CharacterSheet
  control?: { mode?: 'human' | 'ai' | 'unclaimed' | string; temporary?: boolean }
  has_acted?: boolean
  acted?: boolean
  status?: string
  is_gm?: boolean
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

export interface CheckResult {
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

export interface PlotTracker {
  quests?: Array<{ id?: string; title?: string; name?: string; status?: string; progress?: string; description?: string }>
  relations?: Array<{ name?: string; npc?: string; status?: string; attitude?: string; note?: string }>
  decisions?: Array<{ round?: number; text?: string; summary?: string }>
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

export interface GameDetail {
  game_key: string
  run_id?: string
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
  manual_rolls?: Array<Record<string, unknown>>
  combat_extension?: Record<string, unknown> | null
  ruleset_runtime?: Record<string, unknown>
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

export interface RuleSummary {
  rule_id: string
  rule_name?: string
  rule_name_en?: string
  name?: string
  display_name?: string
  description?: string
  description_en?: string
  gm_title?: string
  category?: string
  tags?: string[]
  mechanics?: string
  dice?: string
  combat_model?: string
  currency_name?: string
  custom?: boolean
  attributes?: Array<Record<string, unknown>> | Record<string, unknown>
  ruleset_runtime?: { id?: string; version?: string; capabilities?: Record<string, unknown> } | null
  experience?: {
    tier?: 'story' | 'classic' | 'tactical'; playstyle?: 'story' | 'combat' | 'investigation'
    dice_hint_key?: 'none' | 'd20' | 'd100' | 'generic'; caution_key?: 'investigation'
    dice_hint?: string | Record<string, string>; caution?: string | Record<string, string>
  } | null
  [key: string]: unknown
}

export interface WorldSummary {
  id?: string
  world_id?: string
  name?: string
  world_name?: string
  description?: string
  language?: string
  source?: string
  rule_id?: string
  default_rule?: string
  scene_image?: SceneImageRef | null
}

export interface CharacterCard {
  id?: string
  card_id?: string
  character_name: string
  rule_id?: string
  rule_name?: string
  race?: string
  class?: string
  level?: number
  background?: string
  source?: string
  portrait?: CharacterPortrait | null
  card_preview?: {
    level?: number
    subtitle?: string
    tagline?: string
    highlights?: Array<{ key: string; value: string | number }>
  }
  [key: string]: unknown
}

export interface LorebookCard {
  id: string
  name: string
  primary?: boolean
  enabled?: boolean
  entry_count?: number
  scope?: string; language?: string
  ref?: { source_kind: string; source_id: string; kind: string; id: string; digest?: string }
}

export interface LoreEntry {
  id?: string
  name: string
  type?: string
  content: string
  keywords?: string[] | string
  tier?: string
  enabled?: boolean
  is_constant?: boolean
  visibility?: string
  visible_to?: string[]
  [key: string]: unknown
}

export interface PluginInfo {
  id: string
  name: string
  version?: string
  description?: string
  plugin_type?: string
  running?: boolean
  enabled?: boolean
  status?: string
  has_entrypoint?: boolean
  permissions?: string[]
  config?: Record<string, unknown>
  [key: string]: unknown
}

export interface MarketplaceItem {
  id: string
  name?: string
  version?: string
  author?: string
  description?: string
  plugin_type?: string
  stars?: number
  installed?: boolean
  installed_version?: string
  trust_level?: string
  repository_url?: string
  homepage?: string
  tags?: string[]
  stats?: { downloads_total?: number; rating_average?: number; likes?: number }
  [key: string]: unknown
}

export interface MirrorSource {
  id?: string
  name: string
  raw_prefix?: string
  clone_prefix?: string
  url?: string
  enabled?: boolean
  priority?: number
}

export interface TacticalSceneWall {
  canonical_id: string
  endpoints?: { x0: number; y0: number; x1: number; y1: number }
  coords?: number[]
  direction?: number
  door?: number
  door_state?: number
  ds?: number
}

export interface TacticalSceneLight {
  canonical_id: string
  position?: { x: number; y: number }
  rotation?: number
  radius?: { dim?: number; bright?: number } | number
  color?: string
  intensity?: number
  angle?: number
  hidden?: boolean
}

export interface TacticalSceneToken {
  canonical_id: string
  name?: string
  display?: { name?: string; [key: string]: unknown }
  position: { x: number; y: number; elevation?: number }
  size: { width: number; height: number }
  rotation?: number
  alpha?: number
  disposition?: number | string
  hidden?: boolean
  locked?: boolean
  texture?: { asset_id?: string; source_path?: string } | null
  bars?: Record<string, { value?: number | null; max?: number | null; label?: string }>
  actor_ref?: Record<string, unknown> | null
}

export interface TacticalSceneProjection {
  canonical_id: string
  display_name?: string
  dimensions: { width: number; height: number; padding: number; offset_x: number; offset_y: number }
  grid: { type: string; size: number; distance: number; units: string; color?: string; alpha?: number }
  environment?: { darkness?: number; global_illumination?: boolean }
  background?: { source_path?: string; asset_id?: string } | null
  foreground?: { source_path?: string; asset_id?: string } | null
  placeables: {
    tokens: Record<string, TacticalSceneToken>
    walls?: Record<string, TacticalSceneWall>
    lights?: Record<string, TacticalSceneLight>
    notes?: Record<string, { canonical_id: string; position?: { x: number; y: number }; text?: string }>
  }
}

export interface RendezvousRoomResponse {
  room_code: string
  host_peer_id: string
  host_token: string
  websocket_url: string
  expires_at: string
  invitations: Array<{ peer_id: string; token: string }>
}
