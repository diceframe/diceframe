export type JsonObject = Record<string, unknown>

export interface CharacterResource { current?: number; max?: number; min?: number }

export interface CharacterIdentity { [key: string]: string | number | undefined }

/** `effect` is player-authored skill description: display / AI context only, never mechanics. */
export interface CharacterSkill { name: string; value?: number; effect?: string; id?: string }

export interface CharacterItem { name?: string; type?: string; damage?: number; damage_dice?: string; slot?: string; quality?: string; qty?: number; effect?: string; category?: string; note?: string; rarity?: string; requires_attunement?: boolean; attunement_requirement_text?: string; [key: string]: unknown }

export type GeneratedImagePurpose = 'scene' | 'avatar' | 'item' | 'map' | 'freeform'

export interface GeneratedImageRecord {
  generation_id: string
  asset_id: string
  purpose: GeneratedImagePurpose
  prompt?: string
  revised_prompt?: string
  provider?: string
  model?: string
  created_at?: string
  context?: Record<string, unknown>
  round?: number
}

export interface CharacterPortrait {
  // Legacy saves can contain an empty object; treat it as no portrait.
  kind?: 'builtin' | 'upload' | 'plugin' | 'generated'
  id?: string
  asset_id?: string
  plugin_id?: string
  path?: string
}

export type StoryMode = 'prose' | 'dialogue'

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

export interface SceneImageRef {
  kind: 'builtin' | 'upload' | 'plugin' | 'asset' | 'generated'
  id?: string
  asset_id?: string
  plugin_id?: string
  path?: string
}

export interface MapBackgroundSelection {
  kind: 'auto' | 'none' | 'builtin' | 'upload' | 'plugin' | 'generated'
  id?: string
  asset_id?: string
  map_id?: string
}

export interface MapBackgroundOption {
  id: string
  kind: MapBackgroundSelection['kind']
  name: string
  description?: string
  plugin_name?: string
  url?: string
  selection?: MapBackgroundSelection
}

export interface CurrencyUnit {
  id: string
  name: string
  symbol?: string
  rate: number
}

export interface CurrencySystem {
  schema_version?: number
  base_unit: string
  display_unit?: string
  units: CurrencyUnit[]
}

export interface RoleplayProfile {
  speech_styles?: string[]
  catchphrase?: string
  social_tendency?: string
  sample_lines?: string
}

export interface CharacterSheet {
  character_name?: string
  race?: string
  class?: string
  level?: number
  xp?: number
  level_up_points?: number
  background?: string
  roleplay_profile?: RoleplayProfile | null
  identity?: CharacterIdentity
  resources?: Record<string, CharacterResource>
  currency?: { amount?: number }
  hp?: number
  max_hp?: number
  gold?: number
  attributes?: Record<string, number>
  skills?: Array<string | CharacterSkill>
  equipment?: CharacterItem[]
  inventory?: CharacterItem[]
  key_items?: CharacterItem[]
  attunement?: { refs?: string[]; capacity?: number; pending?: string[] }
  portrait?: CharacterPortrait | null
  /**
   * Ruleset-projected class features of this character (display only). The
   * server owns identity, availability and derived values; the frontend must
   * never compute a class level, a die, or a resource maximum itself.
   */
  class_features?: CharacterClassFeature[]
  /** Ruleset-projected class resources (current / maximum), server authority. */
  class_resources?: CharacterClassResource[]
  /**
   * Ruleset-projected permanent corrections (studied manuals/tomes): each row
   * keeps the item it came from and the before/after it produced. The ability
   * numbers themselves live in the canonical sheet, not here.
   */
  permanent_modifiers?: CharacterPermanentModifier[]
  [key: string]: unknown
}

export interface CharacterPermanentModifierEffect {
  op: string
  ability: string
  ability_name: string
  bonus: number
  maximum: number
  before?: number
  after?: number
  [key: string]: unknown
}

export interface CharacterPermanentModifier {
  id: string
  kind: string
  source_ref: string
  name: string
  effects: CharacterPermanentModifierEffect[]
  applied_revision?: number
  [key: string]: unknown
}

export interface CharacterClassFeature {
  id: string
  name: string
  summary?: string
  source_ref?: string
  minimum_level?: number
  values?: Record<string, unknown>
  [key: string]: unknown
}

export interface CharacterClassResource {
  id: string
  name: string
  current: number
  maximum: number
  source_ref?: string
  recovery?: Record<string, unknown>
  [key: string]: unknown
}

export interface CharacterCardPreviewHighlight {
  key: string
  value: string | number
}

export interface CharacterCardPreview {
  level?: number | null
  subtitle?: string
  highlights?: CharacterCardPreviewHighlight[]
  tagline?: string
}

export interface CharacterCard extends CharacterSheet {
  id?: string
  card_id?: string
  source?: string
  schema_version?: number
  rule_id?: string
  gm_title?: string
  rule_name?: string
  rule_version?: string
  mechanics?: string
  language?: string
  active_locale?: string
  character_name: string
  race?: string
  class?: string
  ruleset_runtime?: RulesetRuntimeMeta
  ruleset_revision?: number
  card_preview?: CharacterCardPreview
}

export interface PlayerControl {
  mode: 'human' | 'ai' | 'unclaimed' | string
  revision?: number
  temporary?: boolean
  resume_mode?: string | null
}

export interface Player {
  user_id: string
  character_name: string
  character_sheet?: CharacterSheet
  /** 谁在玩这个角色：真人 / 服务器 AI / 尚未认领（AI 队友控制契约）。 */
  control?: PlayerControl
  /** 席位已行动过：之后只有 GM 能为它套用角色卡或删除它。 */
  has_acted?: boolean
  [key: string]: unknown
}

export interface CheckRequest {
  check_id?: string
  required?: boolean
  actor_uid?: string
  actor_name?: string
  dice_system: 'd20' | 'd100' | string
  label?: string
  intent?: string
  skill?: string
  attribute?: string
  advantage_mode?: string
  advantage_note?: string | null
  target?: number
  circumstance_modifier?: number
  kind?: 'check' | 'save' | 'attack' | string
  opponent?: string
  opponent_name?: string
  opponent_roll?: number
  opponent_modifier?: number
  opponent_total?: number
  assist?: string[]
  planner_source?: string
}

export interface PercentileDice {
  units: number; tens: number[]; candidates: number[]; taken_index: number; bonus_dice: number; penalty_dice: number
}
export interface CheckResult {
  push?: { schema_version: number; revision: number; status: 'pending' | 'requested' | 'offered' | 'resolved' | 'declined' | 'rejected';
    run_id: string; round: number; reason: string; consequence: string; decision_reason?: string; failed?: boolean; original?: CheckResult }
  dice_mechanic?: string
  percentile_dice?: PercentileDice
  check_id?: string
  label?: string
  actor_uid?: string
  actor_name?: string
  dice?: string
  attribute?: string | null
  attribute_key?: string
  skill?: string
  roll?: number
  rolls?: number[]
  /**
   * 这颗骰的熵从哪来：`gesture`/`timing` 是这次提交带上去的手势，
   * `server` 是没人该掷它（AI 托管席位、无 GM 的 NPC）。旧存档与旧事件
   * 没有这个字段，按 `server` 读。
   *
   * `deferred` 是另一种事实：这颗骰**本该由另一个人掷**，但他的手不在
   * 这次提交里——队友的豁免、人类 GM 代掷的敌人。它与 `server` 的区别是
   * 审计事实，不是措辞。
   *
   * 没有 `manual_attested`：实体骰申报是 R3，服务端当前不接受这个值，
   * 客户端也不该先于服务端宣告一种它读不懂的来源。
   */
  entropy_source?: 'gesture' | 'timing' | 'deferred' | 'server'
  /** 熵的指纹（64 hex）；`deferred`/`server` 时为 null，原值从不落盘。 */
  entropy_digest?: string | null
  /** 只在 `deferred` 出现：这颗骰该由谁掷（`player:<uid>`）。 */
  entropy_owner?: string
  modifier?: number
  modifier_breakdown?: string | null
  total?: number
  dc?: number
  threshold?: number
  hard_threshold?: number
  extreme_threshold?: number
  /** 规则要求的成功等级（CoC 难度档位）；缺省为常规。 */
  difficulty?: 'regular' | 'hard' | 'extreme' | string
  required_threshold?: number
  /** 未达到所需档位或输掉对抗时，骰面本身的成功等级。 */
  achieved_verdict?: string
  opposed?: {
    opponent_skill?: string
    opponent_threshold?: number
    opponent_roll?: number
    /** 稳定成功等级 code（check_verdict），不是显示文本。 */
    opponent_verdict?: string
    outcome?: 'win' | 'lose' | 'tie' | string
  }
  /** 稳定成功等级 code（critical_success / failure / …）。缺省表示未知，见 verdict。 */
  verdict_code?: string
  /** 解析时按对局语言冻结的显示文本；不参与任何判断。 */
  verdict?: string
  luck_spend_available?: boolean
  luck_cost?: number | null
  luck_decision?: 'pending' | 'spent' | 'declined' | string
  luck_spent?: number
  luck_remaining?: number
  original_verdict?: string
  luck_resolved_at?: string
  is_critical?: boolean
  is_fumble?: boolean
  advantage_mode?: string
  advantage_note?: string | null
  kind?: 'check' | 'save' | 'attack' | string
  opponent?: string
  opponent_name?: string
  opponent_roll?: number
  opponent_modifier?: number
  opponent_total?: number
  assist?: string[]
  planner_source?: string
  /** 规划器最终采用的渠道来源与折叠审计（服务端权威）。 */
  dc_reason?: string | null
  advantage_reason?: string | null
  modifier_reason?: string | null
  planner_notes?: string[]
}

export interface PublicAction {
  user_id: string
  character_name?: string
  text: string
  revision_count?: number
  timestamp?: string
  dice_pending?: boolean
  dice_system?: string
  dice_roll_source?: string
  check_request?: CheckRequest
}

export interface Multiplayer {
  state?: string
  ready_count?: number
  active_count?: number
  away_count?: number
  player_count?: number
  max_players?: number
  ready_players?: Player[]
  waiting_players?: Player[]
  away_players?: Player[]
  submitted_actions?: PublicAction[]
}

export interface RestSessionParticipant {
  user_id: string
  character_name: string
  status: 'waiting' | 'submitted' | string
}

export interface RestSessionStatus {
  active: boolean
  status: 'idle' | 'collecting' | 'awaiting_approval' | 'resolving' | 'completed' | 'rejected' | 'error' | string
  rest: 'short' | 'long' | null | string
  ready_count: number
  active_count: number
  participants: RestSessionParticipant[]
  /** Logical game clock ({day, minute}), never a wall-clock timestamp. */
  started_clock?: { day: number, minute: number } | null
  awaiting_since_clock?: { day: number, minute: number } | null
  resolved_clock?: { day: number, minute: number } | null
  /** Minutes this rest consumes, as declared by the ruleset. */
  duration_minutes?: number | null
  decided?: boolean
  error?: string
}

/** A GM verdict on a party rest that is waiting for approval. */
export interface RestDecisionResponse {
  ok: boolean
  duplicate?: boolean
  rejected?: boolean
  duration_minutes?: number
  rest_session?: RestSessionStatus
  error?: string
  code?: string
}

/** One spell a free-cast slot may legally hold, as computed by the server. */
export interface RestSpellOption {
  ref: string
  name: string
  level: number
}

/** A free-cast slot a long rest may re-choose (Spell Mastery study). */
export interface RestFreeCastSlot {
  slot_id: string
  feature_id: string
  spell_level: number
  recharge: string
  spell_ref: string
  spell_name: string
  /** How many slots may be re-chosen in one rest; the server enforces it too. */
  rest_replace: number
  valid: boolean
  options: RestSpellOption[]
}

/** The terrain a Circle of the Land druid commits on every long rest. */
export interface RestLandTerrain {
  owner: string
  feature_id: string
  current: string
  options: string[]
  required: boolean
}

/** One spell level a Short Rest may buy back, with what is actually expended. */
export interface RestRecoverySlotRow {
  level: number
  expended: number
  maximum: number
}

/** What one Short Rest could give back: a slot budget or a points budget. */
export interface RestShortRecovery {
  resource_id: string
  mode: 'spell_slots' | 'points' | string
  budget: number
  uses_left: number
  max_slot_level?: number
  slots?: RestRecoverySlotRow[]
  track?: string
  spent?: number
}

/** One timed rite the character could perform (Magical Cunning, Eldritch Master). */
export interface RitualOption {
  resource_id: string
  minutes: number
  uses_left: number
  slot_level: number
  maximum: number
  expended: number
  regain: number
  full_budget: boolean
}

export interface RulesetRitualOptionsResponse extends JsonObject {
  ok: boolean
  code?: string
  error?: string
  ritual_options?: RitualOption[]
}

export interface RulesetRitualResponse extends JsonObject {
  ok: boolean
  code?: string
  error?: string
  character?: JsonObject
  revision?: number
  duration_minutes?: number
  duplicate?: boolean
}

/** One spell a Book of Shadows may hold at the end of a Short or Long Rest. */
export interface RestBookOfShadowsSpell {
  ref: string
  name: string
  level: number
  school: string
  ritual: boolean
}

/** Pact of the Tome: the rest-time conjuring projection and the current book. */
export interface RestBookOfShadows {
  owner: string
  feature_id: string
  cantrip_count: number
  ritual_count: number
  ritual_level: number
  current: { cantrips: string[]; rituals: string[] } | null
  options: {
    cantrips: RestBookOfShadowsSpell[]
    rituals: RestBookOfShadowsSpell[]
  }
}

/** Long-rest choices this character owns; empty fields mean "nothing to ask". */
export interface RestOptions {
  land_terrain: RestLandTerrain | null
  free_cast: RestFreeCastSlot[]
  /** Short-rest recovery budgets; absent when the ruleset declares none. */
  short_recovery?: RestShortRecovery[]
  /** Pact of the Tome projection; absent or null without that invocation. */
  book_of_shadows?: RestBookOfShadows | null
}

export interface RulesetRestOptionsResponse extends JsonObject {
  ok: boolean
  code?: string
  error?: string
  rest_options?: RestOptions
  rest_session?: RestSessionStatus
}

export interface LiveAdvancementPlayerStatus {
  user_id: string
  character_name: string
  level: number
  xp: number
  next_level_xp: number
  entitled: boolean
  target_level: number
  source: 'ai_gm' | 'gm' | string
}

export interface LiveAdvancementStatus {
  mode: 'milestone' | 'xp'
  authority: 'ai_gm' | 'gm'
  players: LiveAdvancementPlayerStatus[]
}

export interface PendingPayment {
  id?: string
  payment_id?: string
  uid?: string
  amount?: number
  recipient_uid?: string
  rewards?: Array<{ name:string; category?:string }>
  round?: number
  item?: string
  description?: string
  reason?: string
  status?: string
  kind?: 'payment' | 'purchase' | 'reward' | string
  payer_uid?: string
  approval_policy?: string
  sequence?: number
  run_id?: string
  [key: string]: unknown
}

/** Who a game detail was projected for; visitors only ever get the lobby view. */
export interface DetailViewer {
  kind: 'gm' | 'seat' | 'outsider'
  uid?: string
}

export interface RestActivity {
  id: string
  kind: 'overnight' | 'therapy' | 'short' | 'long'
  status: 'requested' | 'settled' | 'rejected' | 'error'
  actors: Array<{ uid: string; name: string }>
}

export interface GameDetail {
  run_lifecycle?: { status: string; id?: string; revision?: number }
  gm_workspace_revision?: string | null
  game_key: string
  viewer?: DetailViewer
  world_name?: string
  world_id?: string
  rule_id?: string
  gm_title?: string
  scene_image?: SceneImageRef
  map_background?: MapBackgroundSelection
  gm_uid?: string
  scene?: string
  round_number?: number
  state?: string
  language?: string
  solo_mode?: boolean
  narrative_perspective?: 'auto' | 'immersive' | 'third_person' | string
  story_mode?: StoryMode
  advancement?: LiveAdvancementStatus
  rest_session?: RestSessionStatus
  rest_activity?: RestActivity[]
  player_access_open?: boolean
  /** 房间级暂离语义：pause（默认，暂离不交给 AI）/ ai_takeover。 */
  away_control_policy?: 'pause' | 'ai_takeover' | string
  has_room_password?: boolean
  economy_reward_policy?: { mode?: string; auto_reward_cap?: number }
  combat_extension?: {
    scheduler?: { kind?: string; ready?: string[]; gauges?: Record<string, number>; participants?: string[] }
    entities?: string[]
    entity_names?: Record<string, string>
    actions?: Array<{
      id: string
      kind: string
      name: string
      category?: string
      target_hint?: string
      costs: Array<{ resource: string; amount: unknown }>
      consume_item?: { item: string; qty: number }
    }>
    pools?: Record<string, Record<string, { current: number; maximum: number | null }>>
    resource_meta?: Record<string, { source: string; is_shield: boolean; costable: boolean }>
  }
  multiplayer?: Multiplayer
  quick_actions?: string[]
  quick_actions_enabled?: boolean
  economy_proposals?: PendingPayment[]
  pending_purchase_quotes?: { payer_uid: string; target: string; quantity: number }[]
  run_id?: string
  pending_luck_decisions?: CheckResult[]
  pending_push_decisions?: CheckResult[]
  round_check_results?: CheckResult[]
  manual_rolls?: ManualRollTimelineEntry[]
  adventure_binding?: {
    adventure_id?: string
    version?: string
    format?: string
    content_digest?: string
    [key: string]: unknown
  }
  total_tokens?: number
  token_budget_bump?: TokenBudgetBump | null
  ruleset_runtime?: RulesetRuntimeMeta & {
    content_version?: string
    state_schema_version?: number
  }
  [key: string]: unknown
}

export interface ManualRollTimelineEntry {
  id: string
  round_number: number
  label?: string
  formula: string
  purpose?: 'free' | 'check' | 'contest' | string
  target?: number | null
  comparison?: 'at_least' | 'at_most' | string
  status?: 'pending' | 'resolved' | 'cancelled' | string
  target_names: Record<string, string>
  results: Record<string, {
    total?: number
    rolls?: number[]
    modifier?: number
    natural?: number | null
    target?: number
    comparison?: 'at_least' | 'at_most' | string
    verdict?: string
  }>
  created_at?: string
}

export interface TokenBudgetBump {
  kind: 'narrative' | string
  from: number
  to: number
}

export interface StoryRecap {
  id?: string
  text: string
  from_round?: number
  to_round?: number
  created_at?: string
}

export interface RoundSceneImage {
  reference?: SceneImageRef
  prompt?: string
  revised_prompt?: string
  status?: 'ready' | 'failed' | string
  swipe_index?: number
  layout?: string
  panels?: ScenePanel[]
  compressed_count?: number
}

export interface ScenePanel {
  participants?: string[]
  location: string
  description: string
}

export type SceneGalleryItem = GeneratedImageRecord

export interface LogEntry {
  round?: number
  gm_response?: string
  state_changes?: string[]
  player_actions?: unknown
  actions?: unknown
  swipes?: unknown[]
  current_swipe?: number
  tags_summary?: LogTagsSummary
  check_results?: CheckResult[]
  story_recaps?: StoryRecap[]
  story?: StorySequence
  scene_image?: RoundSceneImage
  [key: string]: unknown
}

export interface PrivateMessage {
  text?: string
  user_id?: string
  round?: number
  character_name?: string
  [key: string]: unknown
}

export type MapRouteTone =
  | 'primary'
  | 'secondary'
  | 'teal'
  | 'olive'
  | 'amber'
  | 'crimson'
  | 'violet'
  | 'muted'

export type MapLayoutStyle = 'auto' | 'station' | 'dot'

export interface MapBand {
  id: string
  label: string
  y: number
  divider_after?: number
  route_group?: string
}

export interface MapRouteGroup {
  id: string
  label: string
  tone: MapRouteTone
  priority?: number
}

export interface MapEdgeStyle {
  from: string
  to: string
  group?: string
}

export interface MapLocation {
  id?: string
  name: string
  connected_to?: string[]
  content?: string
  keywords?: string[]
  source?: 'lorebook' | 'plugin' | string
  plugin_id?: string
  plugin_name?: string
  x?: number
  y?: number
  short_name?: string
  glyph?: string
  hub?: boolean
  band?: string
  icon_url?: string
  image_url?: string
  [key: string]: unknown
}

export interface MapAsset {
  id: string
  ref?: string
  name?: string
  description?: string
  plugin_id?: string
  plugin_name?: string
  path?: string
  url?: string
}

export interface MapDefinition {
  id: string
  source_id?: string
  name: string
  description?: string
  mode: 'graph' | string
  layout_style?: MapLayoutStyle
  plugin_id?: string
  plugin_name?: string
  background?: MapAsset | null
  default_view?: { x?: number; y?: number; zoom?: number }
  bands?: MapBand[]
  route_groups?: MapRouteGroup[]
  edges?: MapEdgeStyle[]
}

export interface MapData {
  schema_version?: number
  map_mode?: 'graph' | string
  /** Server-side empty-view hint; see services/maps.py. */
  visibility_hint?: '' | 'no_visible_locations' | 'players_see_no_locations'
  locations: MapLocation[]
  current_scene?: string
  current_location_id?: string
  active_map?: MapDefinition | null
  background_selection?: MapBackgroundSelection
  background_options?: MapBackgroundOption[]
  assets?: {
    icons?: MapAsset[]
    scenes?: MapAsset[]
  }
  capabilities?: {
    can_expand?: boolean
    can_edit?: boolean
    has_background?: boolean
    has_plugin_assets?: boolean
  }
  [key: string]: unknown
}

/** A duration the server is willing to state for a road nobody has walked. */
export interface TravelEstimate {
  unit: 'hour' | 'day'
  value: number
}

/** One place the party could walk to, already costed by the server. */
export interface TravelDestination {
  ref: string
  /**
   * Exact distance and cost, or `null` when part of the route has never been
   * walked. The server will not hand out a number the party cannot know, so
   * an un-walked route carries `estimate` instead.
   */
  miles: number | null
  minutes: number | null
  /** Coarse duration for an un-walked route; `null` once the route is exact. */
  estimate: TravelEstimate | null
  /** Travel days this leg spans: midnights crossed + 1. */
  segments: number
  surfaces: string[]
  route: string[]
  /** `story` / `safe` stop the last segment from rolling; empty means neither. */
  marker: string
}

/** A journey waiting for the GM, or one that was turned down. */
export interface TravelRequestRow {
  request_id: string
  operation_id?: string
  requested_by: string
  actor_id: string
  destination: string
  transport: string
  pace: string
  status: 'pending' | 'rejected' | string
  reason: string
  requested_at: number
  /** What the server costed when the ask was made; approval re-costs. */
  preview?: TravelDestination
}

export interface TravelOptions {
  ok: boolean
  code?: string
  error?: string
  origin?: string
  map_name?: string
  transport?: string
  pace?: string
  transports?: string[]
  paces?: string[]
  destinations: TravelDestination[]
  /** Nodes on the map with no road to them: a fact about the world. */
  unreachable: string[]
  request?: TravelRequestRow | null
}

export interface TravelMutation {
  ok: boolean
  code?: string
  error?: string
  pending?: boolean
  duplicate?: boolean
  approved?: boolean
  request?: TravelRequestRow
}

export interface LoreEntry {
  id?: string
  world_id?: string
  name: string
  type?: string
  tier?: string
  content?: string
  summary?: string
  description?: string
  keywords?: string[]
  is_constant?: boolean
  unreliable?: boolean
  [key: string]: unknown
}

export interface LorebookResponse {
  entries?: LoreEntry[]
  [key: string]: unknown
}

export interface LorebookUsageBook {
  id: string
  name: string
  enabled: boolean
  scope: string
  entry_count: number
}

export interface LorebookUsageResponse {
  ok: boolean
  error?: string
  library: {
    total: number
    enabled: number
    disabled: number
    books: LorebookUsageBook[]
  }
  game: {
    status: 'none' | 'ready' | 'unavailable'
    game_key: string
    world_id: string
    world_name: string
    count: number | null
    books: LorebookUsageBook[]
  }
}

export interface LoreProjection {
  visible: boolean
  audience: 'public' | 'character' | 'gm'
  subjects: string[]
}

export interface LorePreviewViewer {
  kind: 'gm' | 'party' | 'character'
  uid?: string
  name?: string
}

export interface LorePreviewSummary {
  total: number
  visible: number
  public: number
  character_only: number
  gm_secret: number
}

export interface LorePreviewResponse {
  ok?: boolean
  world_id?: string
  viewer?: LorePreviewViewer
  projections?: Record<string, LoreProjection>
  summary?: LorePreviewSummary
}

export interface LoreActivationTraceRow {
  entry_id: string
  book_id?: string
  candidate_sources?: string[]
  matched_keys?: string[]
  secondary_matches?: string[]
  semantic_score?: number | null
  visibility?: string
  budget?: string
  final_state?: string
  reason_code?: string
  [key: string]: unknown
}

export interface LoreActivationPreviewResponse {
  ok?: boolean
  error?: string
  entries?: Array<Record<string, unknown>>
  trace?: LoreActivationTraceRow[]
}

export interface GamePartyPreview {
  user_id: string
  character_name: string
  portrait?: CharacterPortrait | null
  level?: number
}

export interface GameSummary {
  game_key: string
  world_name?: string
  world_id?: string
  rule_id?: string
  rule_name?: string
  gm_title?: string
  scene_image?: SceneImageRef
  map_background?: MapBackgroundSelection
  scene?: string
  state?: string
  language?: string
  solo_mode?: boolean
  play_mode?: string
  party_preview?: GamePartyPreview[]
  last_recap?: string
  narrative_perspective?: 'auto' | 'immersive' | 'third_person' | string
  gm_style_override?: GmStyle | null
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

export interface GamesResponse {
  games?: GameSummary[]
}

export interface GameMutationResponse {
  story_mode?: StoryMode
  ok?: boolean
  error?: string
  error_code?: string
  game_key?: string
  world_id?: string
  world_name?: string
  narration?: string
  players?: Player[]
  round_number?: number
  state?: string
  seed_code?: string
  language?: string
  generated_password?: string
  adventure_binding?: Record<string, unknown>
  [key: string]: unknown
}

export interface BatchDeleteGamesResponse {
  deleted?: string[]
  failed?: Array<{ game_key?: string; error?: string }>
  [key: string]: unknown
}

export interface GeneratedCharacterResponse {
  ok?: boolean
  error?: string
  character?: CharacterSheet
}
export interface GeneratedWorldResponse {
  ok?: boolean
  error?: string
  world_id: string
  world_name?: string
  language?: string
  [key: string]: unknown
}

export interface GeneratedRuleResponse {
  ok?: boolean
  error?: string
  rule_id?: string
  gm_title?: string
  rule_name?: string
  description?: string
  source_rule_id?: string
  rule?: RuleTemplate
  [key: string]: unknown
}

export interface PlayerCreateResponse {
  ok?: boolean
  error?: string
  user_id: string
  /** Plaintext seat credential, returned once when a new seat is created. */
  seat_token?: string
  [key: string]: unknown
}

export interface CharacterImportLorebook {
  book_id: string
  name: string
  entries: number
  role?: string
  label?: string
  binding?: { scope_kind: string; scope_id: string; role?: string } | null
  [key: string]: unknown
}

export interface CharacterImportResponse {
  ok?: boolean
  error?: string
  card?: CharacterCard
  imported_as?: 'character_card' | 'npc'
  npc_name?: string
  world_id?: string
  lorebook_entries?: number
  lorebook_book_id?: string
  lorebook?: CharacterImportLorebook
  nsfw_warning?: boolean
}

export interface RuleAttribute {
  key: string
  min: number
  max: number
  name?: string
  name_en?: string
  display_name?: string
  [key: string]: unknown
}

export interface SkillSpec {
  key?: string
  name?: string
  value?: number
  [key: string]: unknown
}

export interface IdentityFieldSpec {
  key: string
  label?: string | { zh?: string; en?: string }
  type?: string
  legacy_field?: keyof CharacterSheet | string
  [key: string]: unknown
}

export interface ResourceSpec {
  key: string
  label?: string | { zh?: string; en?: string }
  max?: number
  [key: string]: unknown
}

export interface SpecialStatSpec {
  key: string
  name?: string
  max?: number
  [key: string]: unknown
}
export interface CharacterListResponse {
  players?: Player[]
  npcs?: CharacterCard[]
  rule_attrs?: RuleAttribute[]
  rule_attrs_total?: number
  rule_meta?: RuleMeta
  rule_special_stats?: SpecialStatSpec[]
  ruleset_runtime?: RulesetRuntimeMeta
  advancement?: LiveAdvancementStatus
  [key: string]: unknown
}

export interface CharacterCardsResponse {
  cards?: CharacterCard[]
}

export interface LogActionRecord {
  user_id?: string
  text?: string
  action?: string
  [key: string]: unknown
}

export interface LogTagsSummary {
  has_tags?: boolean
  count?: number
  tags?: string[]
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
  [key: string]: unknown
}

export interface MemoriesResponse {
  memories?: MemoryEntry[]
  entries?: MemoryEntry[]
  total?: number
  [key: string]: unknown
}

export interface LoreGenerateResponse {
  ok?: boolean
  error?: string
  count?: number
  entries?: LoreEntry[]
}

export interface WorldCreateResponse {
  ok?: boolean
  error?: string
  world_id?: string
  id?: string
  [key: string]: unknown
}
export interface CheckRevealRecord {
  by: string
  at: string
}

export interface GameLogResponse {
  log?: LogEntry[]
  total?: number
  total_pages?: number
  page?: number
  check_reveals?: Record<string, CheckRevealRecord>
  dice_reveal_mode?: string
}

export interface PrivateLogResponse {
  messages?: PrivateMessage[]
  private_log?: PrivateMessage[]
}

export interface HealthEvent {
  id: string
  title?: string
  message?: string
  code?: string
  component?: string
  severity?: string
  round?: number
  resolved?: boolean
  ignored?: boolean
  [key: string]: unknown
}

export interface HealthResponse {
  events: HealthEvent[]
  [key: string]: unknown
}

export interface PlayerContextResponse {
  preview?: boolean
  [key: string]: unknown
}

export interface RuleMeta {
  rule_id?: string
  gm_title?: string
  rule_name?: string
  rule_version?: string
  dice_system?: string
  attr_hint?: string
  attr_hint_en?: string
  skill_hint?: string
  skill_hint_en?: string
  hp_formula?: string
  mechanics?: string
  currency?: string
  currency_system?: CurrencySystem
  auto_hp?: boolean
  attribute_points?: number
  attributes?: RuleAttribute[]
  max_skills?: number
  skill_mode?: string
  skill_point_total?: number
  /** 按属性计算技能点预算的公式（如 CoC：edu * 4 + int * 2）；缺省用 skill_point_total。 */
  skill_point_formula?: string
  max_skill_value?: number
  skill_point_spend_mode?: string
  skill_base_values?: Record<string, number>
  /** 当前语言下每个已知技能名的基础值；formula 表示由属性派生（如闪避 = dex // 2）。 */
  skill_base_lookup?: Record<string, { base: number; formula?: string }>
  custom_skill_base?: number
  skill_pools?: Record<string, string[]>
  skill_pool?: SkillSpec[]
  skills?: SkillSpec[]
  identity_schema?: IdentityFieldSpec[]
  resource_schema?: ResourceSpec[]
  ui_schema?: { currency_label?: string | { zh?: string; en?: string }; [key: string]: unknown }
  rule_special_stats?: SpecialStatSpec[]
  [key: string]: unknown
}

export interface RulesetRuntimeCapabilities {
  experience_profile: string
  character_builder: 'legacy' | 'guided' | 'professional'
  character_lifecycle: 'legacy' | 'rules_aware'
  authoritative_intents: boolean
  deterministic_combat: boolean
  versioned_state: boolean
  session_zero: boolean
  tutorial_coach: boolean
  narrative_turns: boolean
  sequential_checks?: boolean
  composite_action?: boolean
  adventure_formats?: string[]
}

export interface RulesetRuntimeMeta {
  id: string
  version: number
  requested_minimum_version: number
  capabilities: RulesetRuntimeCapabilities
}

export type RulesetBuilderMode = 'quick' | 'guided' | 'expert'

export interface RulesetExperience {
  profile: string
  builder_mode: RulesetRuntimeCapabilities['character_builder']
  modes: RulesetBuilderMode[]
  content_version: string
  locale: string
}

export interface RulesetExperienceResponse {
  ok: boolean
  rule_id: string
  ruleset_runtime: RulesetRuntimeMeta
  experience: RulesetExperience
}

export interface RulesetChoice {
  ref: string
  id: string
  name: string
  summary: string
  automation_level: 'deterministic' | 'guided' | 'reference'
  source_ref: string
  recommendation_reason?: string
  difficulty?: 'beginner' | 'intermediate' | 'advanced' | string
  fantasy_tags?: string[]
  items?: Array<{ ref: string; name: string; quantity: number }>
}

export interface RulesetQuickCharacterPreset extends RulesetChoice {
  draft: JsonObject
  difficulty: 'beginner' | 'intermediate' | 'advanced' | string
  fantasy_tags: string[]
}

export interface RulesetSpeciesChoiceSpec {
  id: string
  count: number
  option_ids?: string[]
  option_refs?: string[]
}

export interface RulesetFeatChoiceOption {
  value: string
  name: string
  source_ref: string
}

export interface RulesetFeatChoiceSpec {
  id: string
  name: string
  count: number
  options: RulesetFeatChoiceOption[]
}

export interface RulesetFeatChoice {
  feat_ref: string
  name: string
  summary: string
  automation_level: 'deterministic' | 'guided' | 'reference'
  source_ref: string
  specs: RulesetFeatChoiceSpec[]
}

export interface RulesetAbilityMethodChoice {
  id: string
  values?: number[]
}

export interface RulesetSpellChoice {
  ref: string
  id: string
  name: string
  level: number
  school: string
  class_refs: string[]
  casting_time: string
  range: string
  components: string[]
  ritual: boolean
  concentration: boolean
  duration: string
  source_ref: string
}

export interface RulesetClassSpellRequirements {
  class_ref: string
  level: number
  cantrip_count: number
  prepared_spell_count: number
  spellbook_minimum: number
  maximum_spell_level: number
  slot_profile: string
  spell_slots: Record<string, number>
}

export interface RulesetClassSpellChoices {
  requirements: RulesetClassSpellRequirements
  cantrips: RulesetSpellChoice[]
  leveled_spells: RulesetSpellChoice[]
}

export interface RulesetSelectedClassSpells extends JsonObject {
  cantrip_ids?: string[]
  prepared_spell_ids?: string[]
  spellbook_ids?: string[]
  cantrip_refs?: string[]
  prepared_spell_refs?: string[]
  spellbook_refs?: string[]
}

export interface RulesetInvocationOptionBind {
  value: string
  available: boolean
  unavailable_reasons?: string[]
}

export interface RulesetInvocationOption {
  value: string
  name?: string
  source_ref?: string
  available: boolean
  unavailable_reasons?: string[]
  bind_options?: RulesetInvocationOptionBind[]
}

/** 按职业表计数的选项池（祈唤）：建卡时可能已经有一个名额。 */
export interface RulesetInvocationChoice {
  id: string
  owner: string
  feature_id: string
  choice_id: string
  count: number
  total: number
  selected_refs?: unknown[]
  options: RulesetInvocationOption[]
  replace?: {
    count: number
    drop_options: (string | { ref: string; object_ref?: string })[]
    add_options: string[]
  }
}

export interface RulesetBuilderChoices {
  ability_methods: RulesetAbilityMethodChoice[]
  classes: RulesetChoice[]
  species: RulesetChoice[]
  backgrounds: RulesetChoice[]
  class_skills: RulesetChoice[]
  class_skill_count: number
  equipment_packages: RulesetChoice[]
  background_equipment_packages: RulesetChoice[]
  background_ability_refs: string[]
  species_sizes: string[]
  species_choices: RulesetSpeciesChoiceSpec[]
  species_skills: RulesetChoice[]
  species_skill_count: number
  species_feats: RulesetChoice[]
  species_feat_count: number
  feat_choices: RulesetFeatChoice[]
  invocation_choices?: RulesetInvocationChoice[]
  class_tools: RulesetChoice[]
  class_tool_count: number
  recommended_base_abilities: Record<string, number>
  skills: RulesetChoice[]
  languages: RulesetChoice[]
  origin_feats: RulesetChoice[]
  quick_presets: RulesetQuickCharacterPreset[]
  class_spells: RulesetClassSpellChoices | Record<string, never>
  recommended_class_spells: RulesetSelectedClassSpells
  [key: string]: unknown
}

export interface RulesetProgressionRow {
  level: number
  proficiency_bonus: number
  gained_feature_ids: string[]
  tracks: Record<string, number>
  spell_slots: Record<string, number>
  slot_profile: string
  source_ref: string
  content_version: string
}

export interface RulesetProgressionResponse {
  ok: boolean
  rule_id: string
  progression: RulesetProgressionRow[]
}

export interface RulesetAdvancementPreview extends JsonObject {
  ok: boolean
  errors: string[]
  requirements: JsonObject[]
  from_level: number
  to_level: number
  class_ref: string
  source_ref: string
  content_version: string
  diff: JsonObject
  snapshot: JsonObject
}

export interface RulesetAdvancementPreviewResponse {
  ok: boolean
  rule_id: string
  advancement: RulesetAdvancementPreview
  card_id?: string
  revision?: number
}

export interface RulesetAdvancementApplyResponse {
  ok: boolean
  rule_id: string
  character: JsonObject
  card?: JsonObject
  card_id?: string
  revision?: number
  duplicate?: boolean
}

/** The choices a card still owes, in level order. Same shape as a requirement. */
export interface RulesetPendingChoicesResponse {
  ok: boolean
  rule_id: string
  card_id: string
  revision: number
  missing: JsonObject[]
}

export interface RulesetSpellOption {
  ref: string
  name: string
  level: number
}

/** The class's own preparation rules, exactly as the class content declares. */
export interface SpellPreparationPolicy {
  source: 'class_list' | 'spellbook'
  level_up_replace: number
  long_rest_replace: 'any' | number
  cantrip_swap_on: 'level_up' | 'long_rest' | 'none'
}

export interface SpellPreparationOptions {
  class_ref: string
  level: number
  policy: SpellPreparationPolicy | null
  prepared_capacity: number
  prepared_spell_refs: string[]
  spellbook_refs: string[]
  cantrip_capacity: number
  cantrip_refs: string[]
  cantrips: RulesetSpellOption[]
  leveled_spells: RulesetSpellOption[]
}

export interface SpellPreparationOptionsResponse extends JsonObject {
  ok: boolean
  spells: SpellPreparationOptions
}

export interface RulesetRestResponse extends JsonObject {
  ok: boolean
  rule_id: string
  rest: 'short' | 'long'
  character: JsonObject
  events: JsonObject[]
  source_ref: string
  requires_elapsed_time_confirmation: boolean
  revision?: number
  duplicate?: boolean
  pending?: boolean
  resolved?: boolean
  rest_session?: RestSessionStatus
  party_results?: Array<{ user_id: string; character_name: string; events: JsonObject[] }>
}

export interface RuleConditionDefinition {
  id: string
  name: string
  summary: string
  effects: Record<string, unknown>
}

/** Grid footprint in cells (workplan §6.14). Defaults to 1×1 when omitted. */
export interface RulesetGridFootprint {
  w: number
  h: number
}

/** One actor's authoritative grid cell; coordinates are cells, never pixels. */
export interface RulesetSpatialPosition {
  x: number
  y: number
  footprint?: RulesetGridFootprint
}

/**
 * A wall segment in cell space (anchor-to-anchor straight moves).
 *
 * `blocks_movement` and `door_state` are server facts (S0-GEO7): a wall may be
 * a hedge that stops the eye but not the feet, and a door may stand open. They
 * are optional because a hand-written board names coordinates alone, and such a
 * wall blocks -- the same default `normalize_board` applies on the server.
 * `blocks_sight` is on the wire too but has no consumer here: this board draws
 * movement, and the engine settles who can see whom.
 */
export interface RulesetGridWall {
  x0: number
  y0: number
  x1: number
  y1: number
  blocks_movement?: boolean
  door?: boolean
  door_state?: 'closed' | 'open' | 'locked'
}

/**
 * The board snapshot the server attaches to a grid combat (workplan §6.14).
 * Absent in theater/zone; the client must never invent one.
 */
export interface RulesetGridBoard {
  id: string
  width: number
  height: number
  cell_size: number
  distance_metric: string
  walls?: RulesetGridWall[]
  /**
   * The map's own ground, in whole cells (S0-TERRAIN2). Absent on every board
   * that predates the layer; the client must treat absence as "none", never as
   * "unknown".
   *
   * `difficult` and `obscured` are separate facts: a bog costs movement and
   * hides nothing, a fog bank hides and costs nothing. A level with no cells
   * is never written, so `obscured.heavily` missing means the map marks none.
   *
   * `deep_water` (S0-TERRAIN4) is a third fact with a price that depends on the
   * *mover*, not on the cell: a swimmer crosses it for free. The client draws
   * it; only the server decides what it costs, because only the server knows
   * who is swimming.
   */
  terrain?: {
    difficult?: Array<[number, number]>
    deep_water?: Array<[number, number]>
    obscured?: {
      lightly?: Array<[number, number]>
      heavily?: Array<[number, number]>
    }
  }
  scene_revision?: number
}

export interface RulesetCombatTarget {
  actor_id: string
  kind: 'player' | 'enemy'
  side?: 'party' | 'enemy'
  name: string
  hp: number
  max_hp: number
  /**
   * Temporary HP buffer in front of `hp` (S0-IT4b). Kept separate instead of
   * being folded into `hp`: the buffer is consumed before real damage, so a
   * client that adds them together shows a character as healthy right up to the
   * moment they drop.
   */
  temp_hp?: number
  position: number
  /** Grid mode only: the combat-owned cell. Theater keeps `position`. */
  spatial_position?: RulesetSpatialPosition | null
  /** Grid mode only: which module owns this token's coordinates (§6.10). */
  position_authority?: 'combat' | 'scene' | string
  /**
   * Zones that actually bear on this actor right now (S0-GEO2). Server-computed
   * from the unit-level area judgement, so a client can highlight affected
   * tokens without re-deriving membership from geometry.
   */
  zones?: string[]
  /** Server-projected death state; clients must not infer it from hp === 0. */
  is_dead?: boolean
  armor_class?: number
  speed?: number
  conditions?: Record<string, JsonObject>
  concentration?: JsonObject | null
  death_saves?: Record<string, number>
  /** Server-projected class resources of this actor (id, localized name, current/max). */
  class_resources?: CharacterClassResource[]
  spells?: Array<{ spell_ref: string; name: string; blocked_reason: string }>
}

/** One user-visible price of a server-provided combat capability. */
export interface RulesetCapabilityCost {
  kind: string
  name: string
  amount: number
  current: number
  maximum: number
}

/** Derived range projection of one action row (S0-GEO14): cells or actors. */
export interface RulesetRangeScope extends JsonObject {
  kind: 'cells' | 'targets'
  /** Grid cell keys (`x,y`) or a one-dimensional int slice for position targets. */
  cells?: Array<string | number>
  targets?: string[]
  reach_ft: number
  /** 0 means there is no second range tier. */
  long_reach_ft: number
}

export interface RulesetCombatWeapon extends JsonObject {
  id: string
  name?: string
  /** Per-instance weapon profile; null for unarmed strikes. */
  instance_id?: string | null
  weapon_ref?: string
  attack_id?: string
  damage: string
  damage_two_handed?: string
  // 徒手打击的档案带这个标记：它决定攻击面板是否给出 Grapple / Shove 两个选项。
  unarmed?: boolean
  damage_type?: string
  range?: number
  thrown_range?: number
  long_range?: number
  range_scope?: RulesetRangeScope
}

export interface RulesetCombatSpell extends JsonObject {
  spell_ref: string
  name: string
  level: number
  casting_time: string
  range: number
  range_kind?: string
  range_base?: number
  range_scope?: RulesetRangeScope
  mode: string
  available_slot_levels: number[]
  /** Server-projected ritual admission; slot 0 then means a ritual cast. */
  ritual?: boolean
  ritual_only?: boolean
  target_scope?: 'self'
  target_side?: 'ally' | 'enemy' | 'any'
  target_count?: number
  upcast_target_count?: number
  repeat_targets?: boolean
  /**
   * Area geometry, present only when `mode` is `area`. `origin_mode: 'face'`
   * means the area starts on the caster (a cube "originating from you", e.g.
   * Thunderwave): the player chooses a direction instead of a target.
   */
  shape?: string
  origin_mode?: 'center' | 'face'
  /**
   * Where the area starts when the player picks **no** point (G4-4 keeps the
   * old "aim at a creature" fallback): `'target'` = the first creature the
   * player named, `'self'` = the caster (face-origin cube, cone, line). The
   * server names it because the card cannot tell from the shape alone.
   */
  area_anchor?: 'target' | 'self'
  /**
   * What a board click means for this area (S0-GEO5). `'angle'` = the click
   * picks which way the template points, and the cast carries `direction_deg`
   * instead of an origin: cones, lines, and cubes that open from the caster.
   * The server decides (`apex.needs_direction`); inferring it from `shape`
   * here would be a second copy of that table.
   */
  area_aim?: 'point' | 'angle'
  size_ft?: number
  length_ft?: number
  width_ft?: number
  /**
   * The area only affects creatures the caster names (`subject: chosen`, e.g.
   * Sleep's "of your choice"). Everything else in the template is affected.
   */
  chosen_subject?: boolean
  resist_choice?: string[]
  /** The server exposes this only when the spell attack can still spend a Lucky point. */
  lucky_advantage_available?: boolean
  /** The server exposes this only when Overchannel can legally maximize this casting. */
  overchannel_available?: boolean
  /** S0-MV S3 teleport declaration: passengers this cast may carry and how far they land. */
  companions?: { max: number; within_ft: number; arrival_ft: number }
  /** S0-MV S3 teleport declaration: what happens to every traveller on a blocked landing. */
  failed_arrival?: { damage: string; damage_type: string }
  /** Server-projected ids that may ride along right now (same predicates as validation). */
  teleport_companions?: string[]
}

export interface RulesetCombatReactionFeature extends JsonObject {
  feature_id: string
  name: string
  mode: string
  damage_multiplier?: number
}

/** One candidate row of the S0-HT1 post-hit trigger window (`hit_trigger`). */
export interface RulesetHitTriggerOption extends JsonObject {
  trigger_id: string
  source: 'feature' | 'spell' | string
  feature_id?: string
  spell_ref?: string
  name?: string
  cost?: {
    slot?: string
    resources?: Array<{
      spell_slot?: string | number
      available_levels?: number[]
      resource_id?: string
      amount?: number
    }>
    timing?: string
  }
  damage_dice?: string
  damage_types?: string[]
  once_per_turn?: boolean
  available_slot_levels?: number[]
  default_slot_level?: number
  condition?: { code?: string; optional?: boolean; size_at_most?: string }
  heal?: { die?: string; add_ability?: string; minimum?: number }
  hit_die?: string
  hit_dice_available?: number
  casting_time?: string
  level?: number
  damage_type?: string
}

export interface RulesetPendingDecision extends JsonObject {
  decision_id: string
  kind: string
  options: string[]
  assigned_to: string
  triggers?: RulesetHitTriggerOption[]
}

export interface RulesetCombatAction extends JsonObject {
  type: string
  label: string
  actor_id?: string
  expected_version: number
  weapons?: RulesetCombatWeapon[]
  spells?: RulesetCombatSpell[]
  /** Rogue Cunning Strike: unlocked effects, their dice price, and the pool. */
  cunning_strike?: RulesetCunningStrikeMenu
  /** Server-projected items this actor may legally activate right now. */
  items?: RulesetActivatableItem[]
  /** GM-only random treasure tables; the server rolls, the client only picks a ref. */
  tables?: RulesetTreasureTable[]
  targets?: RulesetCombatTarget[]
  decisions?: RulesetPendingDecision[]
  movement_remaining?: number
  /** The table's diagonal rule and the turn's diagonal count, quoted with the budget. */
  diagonal_mode?: string
  diagonal_steps?: number
  requires?: string[]
  choice_ids?: string[]
  submitted?: Record<string, string>
  /** Feature-provided combat capability (server decides whether it is available). */
  capability_id?: string
  feature_id?: string
  costs?: RulesetCapabilityCost[]
  requires_target?: boolean
  /**
   * The extra value a capability needs beyond its target, with the closed set
   * of values the server will accept. The client picks from `options` and
   * never invents one: the same declaration is enforced on submit.
   */
  payload?: RulesetCapabilityPayload
  /** Position-targeted capabilities: how far the origin may be, and (moving an existing zone) how far it may travel. */
  target_kind?: string
  range_ft?: number
  range_kind?: string
  range_scope?: RulesetRangeScope
  origin_limit_ft?: number
  origin_move_limit_ft?: number
  /** True when the capability is only legal while a shape is active. */
  requires_active_form?: boolean
  /** Declared only for actions whose roll can still spend a Lucky point. */
  lucky_advantage_available?: boolean
}

/** One payload kind, the intent field that carries it, and its legal values. */
export interface RulesetCapabilityItemOption extends JsonObject {
  item_ref: string
  /** Addresses one item instance; submitted through `item_ref`. */
  item_target?: string
  instance_id?: string | null
  name: string
}

export interface RulesetCapabilityPayload extends JsonObject {
  kind: 'form' | 'slot_level' | 'uses' | 'item' | 'weapon'
  /** Intent key for the chosen value (e.g. `form_ref`); the server owns it. */
  field: string
  options:
    | Array<{ ref: string; name: string; cr: string }>
    | RulesetCapabilityItemOption[]
    | number[]
    | string[]
}

/**
 * Cunning Strike menu the server projects on an attack row.
 *
 * `dice` is this level's Sneak Attack pool; `count` is how many effects one
 * attack may carry (two from 11th level). The panel uses both to refuse an
 * over-budget combination before submitting — the server re-checks anyway.
 */
export interface RulesetCunningStrikeMenu extends JsonObject {
  /** False once this turn's Sneak Attack is spent: the pool below is moot. */
  available: boolean
  effects: string[]
  count: number
  costs: Record<string, number>
  dice: number
  /** Display names from the bundle locale; the panel falls back to its own. */
  names?: Record<string, string>
}

export interface RulesetActivatableItem {
  item_ref: string
  /** Instance-scoped addressing, submitted through the existing item_ref field. */
  item_target?: string
  instance_id?: string | null
  name: string
  cost: string
  target: string
  /** Spells this item can cast **right now** (IT-5b); absent for single-effect items. */
  spells?: RulesetItemSpell[]
  /** Declared spells that cannot be cast yet: no automation, no item placement, … */
  spells_pending?: number
}

/** One castable spell on one item: the item prices it, the spell owns the reach. */
export interface RulesetItemSpell {
  spell: string
  name: string
  charge_cost: number
  slot_level: number
}

export interface RulesetTreasureTable {
  table_ref: string
  name: string
}

/** Server-projected treasure roll result; refs stay canonical identities. */
export interface RulesetTreasureResult extends JsonObject {
  table_ref?: string
  items?: Array<{ item_ref: string; qty: number; label?: string }>
  coins_gp?: number
  coins?: { amount: number; unit: string }
}

export interface RulesetEncounterPreset extends JsonObject {
  id: string
  name: string
  description: string
  difficulty: string
  enemies: JsonObject[]
}

export interface RulesetEncounterPreview extends JsonObject {
  id: string
  name?: string
  description?: string
  difficulty?: string
}

/** 开放场景里公开的在场者：呈现名 + 数量，不含 stat block。 */
export interface RulesetScenePresentLine {
  creature_id: string
  count: number
  name: string
}

/** 一条阵容摘要（名字 / 挑战等级 / 数量）；挑战等级只给 GM。 */
export interface RulesetSceneRosterLine {
  name: string
  cr: string
  count: number
}

/**
 * `preview_roster(...).as_dict()` 的原样投影（S10 决策 C）：
 * 卡片不自算 XP、阈值或难度词。`present` 为空时整块为 `null`；
 * `unpriced` 非空表示无法定价，`difficulty` 为空字符串而不是「便宜」。
 */
export interface RulesetGameplaySceneDifficulty {
  source: string
  declared_difficulty: string
  difficulty: string
  xp: number
  thresholds: Record<string, number>
  blocked: boolean
  reasons: string[]
  unpriced: string[]
  roster: RulesetSceneRosterLine[]
}

/**
 * `gameplay.scene`：停点开放场景的只读投影（S10 §4.4）。
 * 服务端按视角裁剪：玩家视图没有 `title` / `roster` / `enemies` / `difficulty`。
 */
export interface RulesetGameplayScene {
  occurrence_id: string
  source: string
  id: string
  premise: string
  status: 'open' | string
  present: RulesetScenePresentLine[]
  at_ref: string
  at: number
  remaining_minutes: number
  destination: string
  edge?: { from?: string; to?: string; walked_miles?: number; walked_minutes?: number } | null
  /** 玩家视图的高危世界内预警（S10 片 ④）：只有可观察线索，无元数值；普通场景无此键。 */
  warning?: { cues: Array<{ name: string; count: number }> }
  /** GM-only：staged 阵容的标题（“2 × Wolf”）。 */
  title?: string
  roster?: RulesetSceneRosterLine[]
  enemies?: RulesetTemporaryEncounterEnemy[]
  difficulty?: RulesetGameplaySceneDifficulty | null
}

export interface RulesetTemporaryEncounterAttack extends JsonObject {
  id?: string
  name?: string
  attack_bonus?: number
  damage?: string
  range?: number
  long_range?: number
}

export interface RulesetTemporaryEncounterEnemy extends JsonObject {
  id?: string
  name?: string
  hp?: number
  armor_class?: number
  speed?: number
  position?: number
  initiative_modifier?: number
  attacks?: RulesetTemporaryEncounterAttack[]
}

export interface RulesetTemporaryEncounter extends JsonObject {
  title: string
  description: string
  enemies: RulesetTemporaryEncounterEnemy[]
  balance?: {
    difficulty?: string
    max_enemies?: number
    max_total_hp?: number
    max_enemy_hp?: number
    max_armor_class?: number
    max_attack_bonus?: number
    max_attack_average_damage?: number
  }
  planner?: JsonObject
}

export interface RulesetTemporaryEncounterResponse extends JsonObject {
  ok?: boolean
  code?: string
  error?: string
  encounter?: RulesetTemporaryEncounter
}

export interface RulesetSessionZeroAgreement extends JsonObject {
  tone: string
  difficulty: 'story' | 'standard' | 'challenging' | 'lethal' | string
  content_rating: 'family' | 'teen' | 'mature' | string
  session_length_minutes: number
  pvp_policy: 'disabled' | 'consent' | 'enabled' | string
  safety_tool: string
  lines: string[]
  veils: string[]
  table_rules: string[]
  coach_enabled?: boolean
}

export interface RulesetCampaignProposal extends JsonObject {
  proposal_id: string
  entity_id: string
  kind: 'task' | 'clue' | 'fact' | 'item' | 'relationship' | string
  title: string
  summary: string
  visibility: 'public' | 'gm' | string
  status: 'pending' | 'confirmed' | 'rejected' | string
}

export interface RulesetCampaignEntity extends JsonObject {
  id: string
  kind: string
  title: string
  summary: string
  visibility: 'public' | 'gm' | string
  status?: string
}

export interface RulesetTutorialChoice extends JsonObject {
  id: string
  label: string
  description: string
  next_step_id: string
}

export interface RulesetTutorialStep extends JsonObject {
  id: string
  chapter_id: string
  title: string
  narration: string
  objective: string
  hint: string
  requires: string
  encounter_preset_id: string
  choices: RulesetTutorialChoice[]
}

export interface RulesetEncounterReadiness extends JsonObject {
  ready_player_ids: string[]
  required_player_ids: string[]
  ready_count: number
  required_count: number
  all_ready: boolean
  players: Array<{ player_id: string; name: string; ready: boolean }>
}

export interface RulesetCombatEvent extends JsonObject {
  event_id: string
  batch_id: string
  intent_type: string
  state_version: number
  type: string
  actor_id?: string
  actor_name?: string
  target_id?: string
  target_name?: string
  previous_actor_id?: string
  previous_actor_name?: string
  text?: string
  round?: number
  natural?: number
  rolls?: number[]
  advantage_mode?: 'advantage' | 'disadvantage' | ''
  advantage_sources?: { code: string; mode: 'advantage' | 'disadvantage'; reason?: string }[]
  modifier?: number
  total?: number
  target?: number
  success?: boolean
  critical?: boolean
  delta?: number
  amount?: number
  hp?: number
  damage_type?: string
  distance?: number
  reason?: string
  resisted?: boolean
  resistance?: string
  ability?: string
}

export interface RulesetCombatTranscriptEntry {
  seq: number
  speaker_id: string
  speaker_name: string
  kind: 'speech' | 'ally_line' | 'gm_narration'
  text: string
  round: number
}

export interface RulesetPartyDecision extends JsonObject {
  status: 'open' | string
  step_id: string
  choices: RulesetTutorialChoice[]
  submitted: Record<string, string>
  submitted_count: number
  total_players: number
}

export interface RulesetCampaignOption extends JsonObject {
  key: string
  kind: 'choice' | 'int' | string
  value: string | number
  default: string | number
  values: (string | number)[]
  supported: (string | number)[]
  origin: string
  degraded: boolean
}

export interface RulesetCampaignView extends JsonObject {
  automation?: {
    mode: 'auto' | 'assist' | 'manual' | string
    configured_by?: string
  }
  rules_options?: RulesetCampaignOption[]
  world_binding?: {
    world_id: string
    source?: string
  }
  adventure_binding?: {
    adventure_id: string
    world_id: string
    recommended_world_id?: string
    compatibility: 'not_selected' | 'compatible' | 'review_required' | string
    scene_source: 'world' | 'adventure' | string
  }
  session_zero: {
    status: 'not_started' | 'pending' | 'locked' | string
    revision: number
    agreement?: RulesetSessionZeroAgreement | null
    pending_agreement?: RulesetSessionZeroAgreement | null
    responses: Record<string, { response: string; comment?: string }>
  }
  session_zero_defaults: RulesetSessionZeroAgreement
  proposals: RulesetCampaignProposal[]
  entities: Record<string, RulesetCampaignEntity[]>
  party_decision?: RulesetPartyDecision
  tutorial: {
    status: 'not_started' | 'active' | 'completed' | string
    coach_enabled: boolean
    current_step?: RulesetTutorialStep | null
    requirement_met?: boolean
    adventure: { id: string; name: string; summary: string; estimated_minutes: number; chapter_count: number }
    history: JsonObject[]
    hints_used: Record<string, number>
  }
  chapter_summaries: JsonObject[]
}

export interface RulesetGameplayView {
  state_schema_version: number
  state_version: number
  combat: {
    status: 'none' | 'active' | 'ended' | string
    outcome?: string
    round: number
    turn_index: number
    current_actor_id: string
    initiative: string[]
    position_mode: string
    /** Grid mode only: the board snapshot; absent in theater/zone (§6.14). */
    board?: RulesetGridBoard | null
    /** Grid mode only: per-actor authoritative cells keyed by actor_id. */
    spatial_position?: Record<string, RulesetSpatialPosition>
    /**
     * Grid mode only, acting token only: the cells it can still walk to, and
     * what the cheapest route to each costs in feet (S0-GEO13). Absent means
     * "no answer this turn", never "nothing is reachable".
     */
    reachable?: { budget_ft: number; cells: Record<string, number> }
    economy: Record<string, number | boolean | string>
    reactions: Record<string, number>
    pending_decisions: RulesetPendingDecision[]
    /** 只有 GM 拿得到：可施加的规则书状态（G16），玩家侧为空数组。 */
    condition_catalog?: RuleConditionDefinition[]
    actors: RulesetCombatTarget[]
    encounter_instance_id?: string
    encounter_preset_id?: string
    origin_step_id?: string
    /** story=剧情绑定遭遇；sandbox=不属于冒险包的自由遭遇。 */
    mode?: 'story' | 'sandbox' | string
    adventure_binding?: {
      adventure_id: string
      step_id: string
      encounter_preset_id: string
      encounter_instance_id: string
    } | null
  }
  /** GM-only：完整预设目录（含怪物数据块）。非 GM 视图中服务端不下发该字段。 */
  encounter_presets?: RulesetEncounterPreset[]
  /** 当前剧情指向的遭遇摘要（仅名称/描述/难度，无数值），所有入座视角可见。 */
  encounter_preview?: RulesetEncounterPreview | null
  /** 服务端权威遭遇访问状态，前端据此区分剧情绑定 / 尚未准备 / 自由遭遇。 */
  encounter_access?: {
    mode: 'blocked' | 'story' | 'sandbox' | string
    status: 'blocked' | 'pending' | 'active' | 'resolved' | string
    can_start: boolean
    unprepared: boolean
    adventure_id?: string
    encounter_preset_id?: string
    encounter_instance_id?: string
    origin_step_id?: string
    catalog?: 'adventure' | 'bundle' | string
  }
  encounter_request?: {
    status: 'pending' | string
    source?: string
    round?: number
    encounter_preset_id?: string
    encounter_instance_id?: string
    confidence?: number
    ready_player_ids?: string[]
    readiness?: RulesetEncounterReadiness
    /** GM 视图：叙事提案算好的阵容标题 / 摘要 / 价格；玩家视图不带。 */
    title?: string
    roster?: RulesetSceneRosterLine[]
    difficulty?: RulesetGameplaySceneDifficulty | null
    /** GM 视图：服务端掷定并校验过的内联阵容；玩家视图不带此字段。 */
    enemies?: RulesetTemporaryEncounterEnemy[]
  } | null
  /**
   * 停点开放场景的只读卡片投影（S10 §4.4）。没有开放场景（或无可续旅程）
   * 时为 `null`；GM 多出 `title` / `roster` / `enemies` / `difficulty`。
   */
  scene?: RulesetGameplayScene | null
  recent_combat_events?: RulesetCombatEvent[]
  combat_transcript?: RulesetCombatTranscriptEntry[]
  director?: { context?: JsonObject; proposal?: RulesetDirectorProposal }
  campaign?: RulesetCampaignView
  /**
   * 规则运行时自带的声明式面板。
   *
   * 插件不能携带 Vue 组件（`ruleset-runtime` 只贡献 rules），所以规则的
   * 专属信息（命刻、机会、冲突步骤）只能以这组声明式节点表达，由
   * `GameplayDeclarativeNode` 渲染。宿主不解释节点语义，只渲染。
   */
  panels?: GameplayDeclarativeNode[]
}

/**
 * 声明式节点：规则运行时与 gameplay provider 共用的最小渲染词汇。
 *
 * 与 `GameplayDeclarativeNode.vue` 的 `component` 分支一一对应；新增控件
 * 必须同时改渲染器和这里，否则插件发来的节点会被静默丢弃。
 */
export interface GameplayDeclarativeNode extends Record<string, unknown> {
  component: 'group' | 'text' | 'value' | 'progress' | 'button' | 'list'
  label?: string
  value?: unknown
  projected_value?: unknown
  children?: GameplayDeclarativeNode[]
  /** `button` 专用：提交为 intent 的 `type`。 */
  action?: string
  /** `button` 专用：并入 intent 的其余字段。 */
  arguments?: JsonObject
  /** `progress` 专用。 */
  min?: number
  max?: number
}

export interface RulesetDirectorProposal {
  kind?: 'narrative' | 'check' | 'party_decision' | 'combat' | 'adventure_choice' | string
  confidence?: number
  rationale?: string
  action_ids?: string[]
  encounter_preset_id?: string
  requires_gm_confirmation?: boolean
  mode?: 'auto' | 'assist' | 'manual' | string
  [key: string]: unknown
}

export interface RulesetGameplayResponse {
  ok: boolean
  game_key: string
  rule_id: string
  ruleset_runtime: RulesetRuntimeMeta
  gameplay: RulesetGameplayView
  available_actions: RulesetCombatAction[]
  result?: {
    applied: boolean
    duplicate: boolean
    replayed: boolean
    state_version: number
    event_batch: JsonObject
    pending_decision?: RulesetPendingDecision | null
    automatic_event_batches?: JsonObject[]
    resolved_event_batches?: JsonObject[]
  }
}

/**
 * A cast the server resolved **without applying** (`preview: true`).
 *
 * Deliberately not a `RulesetGameplayResponse`: the state was not touched, so
 * there is no `gameplay` block to hand back — returning one would suggest the
 * client should adopt it. `version` is the state version the preview was
 * computed against; a mismatch means the fight moved and the answer is stale.
 */
export interface RulesetIntentPreviewResponse {
  ok: boolean
  preview?: boolean
  version?: number
  code?: string
  error?: string
  result?: {
    applied?: boolean
    /** Who this cast would touch, named by the server from the projected batch. */
    affected?: string[]
    resolved_event_batches?: JsonObject[]
    event_batch?: JsonObject
  }
}

export interface RulesetBuilderChoicesResponse {
  ok: boolean
  rule_id: string
  choices: RulesetBuilderChoices
}

export interface RulesetBuilderValidationResponse {
  ok: boolean
  rule_id: string
  valid: boolean
  errors: string[]
}

export interface RulesetBuilderCharacterResponse {
  ok: boolean
  rule_id: string
  character: JsonObject
}

export interface CommandResponse {
  ok?: boolean
  error?: string
  narration?: string
  quick_actions?: string[]
  forced_waiting?: string[]
  [key: string]: unknown
}

export interface ActionSubmitResponse {
  phase?: 'dice' | string
  message?: string
  narration?: string
  check_request?: CheckRequest
  check_result?: CheckResult
  check_results?: CheckResult[]
  pending_luck_decisions?: CheckResult[]
  pending_push_decisions?: CheckResult[]
  advanced?: boolean
  roll?: {
    ok?: boolean
    dice_system?: string
    value?: number
    rolls?: number[]
    critical?: boolean
    fumble?: boolean
  }
  [key: string]: unknown
}

export interface KpQuestionResponse {
  ok: boolean
  kind: 'kp_table_talk'
  answer: string
  visibility: 'private' | 'party'
  exchange?: TableTalkExchange | null
  advanced: false
  action_consumed: false
  round_number: number
  provider_used?: string
  total_tokens?: number
}

export type KpNegotiationStance = 'open' | 'ruling_stands' | 'rule_path' | 'clarified'

export interface KpNegotiateResponse {
  ok: boolean
  kind: 'kp_negotiation'
  reply: string
  stance: KpNegotiationStance
  ruling_memo: string
  condition: string
  turn_number: number
  max_turns: number
  turns_remaining: number
  appeals_used?: number
  max_appeals?: number
  is_multiplayer?: boolean
  visibility?: 'private' | 'party'
  exchange?: TableTalkExchange | null
  round_number: number
  provider_used?: string
  total_tokens?: number
}

export interface KpAdoptRulingResponse {
  ok: boolean
  kind: 'kp_negotiation_ruling'
  directive_id: string
  target_round: number
  ruling_memo: string
  condition: string
  visibility: 'party'
  exchange?: TableTalkExchange | null
}

export interface TableTalkExchange {
  id: string
  actor_uid: string
  actor_name: string
  question: string
  answer: string
  round: number
  created_at: string
  visibility: 'party'
}

export interface TableTalkResponse {
  ok: boolean
  exchanges: TableTalkExchange[]
}

export interface LuckDecisionResponse extends ActionSubmitResponse {
  ok?: boolean
  error?: string
  ready_to_resolve?: boolean
  already_resolved?: boolean
}
export interface BotBindTokenResponse {
  bind_token: string
  [key: string]: unknown
}

export interface GmStyle {
  tone?: string
  verbosity?: 'brief' | 'normal' | 'detailed'
  pace?: 'slow' | 'normal' | 'fast'
  custom_instructions?: string
}

export interface WorldTemplateSummary {
  id?: string
  world_id?: string
  name?: string
  world_name?: string
  description?: string
  default_rule?: string
  recommended_rules?: string[]
  scene_image?: SceneImageRef
  /** Optional pool of content-provided defaults; scene_image remains the legacy primary. */
  scene_images?: SceneImageRef[]
  language?: string
  active_locale?: string
  lorebook_count?: number
  source?: 'builtin' | 'user' | 'plugin'
  game_scoped?: boolean
  plugin_id?: string
  plugin_name?: string
  gm_style?: GmStyle | null
  [key: string]: unknown
}

export interface WorldSummary {
  id?: string
  world_id?: string
  name?: string
  world_name?: string
  description?: string
  entry_count?: number
  /** 这个世界的 world 域资料册本数，与 entry_count 同口径（主册 + 额外书）。 */
  book_count?: number
  language?: string
  scene_image?: SceneImageRef
  /** Optional pool of content-provided defaults; scene_image remains the legacy primary. */
  scene_images?: SceneImageRef[]
  gm_style?: GmStyle | null
  [key: string]: unknown
}

export interface WorldCloneResponse {
  ok: boolean
  error?: string
  world_id?: string
  name?: string
  language?: string
}

export interface WorldDefinition {
  world_id: string
  world_name: string
  description: string
  world_setting: string
  starter_scene: string
  language: string
  source: 'builtin' | 'user' | 'plugin'
  editable: boolean
}

export interface WorldDefinitionResponse {
  ok: boolean
  error?: string
  world?: WorldDefinition
}

export interface WorldTemplatesResponse {
  templates?: WorldTemplateSummary[]
}

export interface AdventureSummary {
  adventure_id: string
  source_kind?: 'builtin' | 'user' | 'plugin'
  source_id?: string
  version: string
  format: string
  world_policy: 'fixed' | 'portable' | 'agnostic'
  recommended_world_id: string
  required_runtime?: { id: string; minimum_version: number }
  name: string
  summary: string
  estimated_minutes: number
  compatibility: 'compatible' | 'incompatible'
  incompatibility_reasons: string[]
  directory_id?: string
  source?: 'builtin' | 'custom'
  custom?: boolean
  editable?: boolean
  in_use?: number
}

export interface AdventuresResponse {
  ok: boolean
  error?: string
  adventures: AdventureSummary[]
}

export interface AdventureDetail {
  adventure_id: string
  directory_id: string
  version: string
  format: string
  content_digest: string
  custom: boolean
  editable: boolean
  bound_games: string[]
  files: Record<string, unknown>
}

export interface AdventureDetailResponse {
  ok: boolean
  adventure: AdventureDetail
}

export interface WorldListResponse {
  worlds?: WorldSummary[]
}

export interface WorldCandidate {
  id: string
  name: string
  description: string
  source: string
  default_rule: string
  scene_image?: SceneImageRef
  entry_count?: number
}

export interface RuleAttributeEdit {
  key: string
  name: string
  min: number
  max: number
}

export interface RuleSummary {
  rule_id: string
  rule_name?: string
  rule_name_en?: string
  description?: string
  dice_system?: string
  combat_model?: string
  attr_count?: number
  custom?: boolean
  file?: string
  source_rule_id?: string
  scene_image?: SceneImageRef
  /** Optional pool of content-provided defaults; scene_image remains the legacy primary. */
  scene_images?: SceneImageRef[]
  ruleset_runtime?: RulesetRuntimeMeta
  [key: string]: unknown
}

export interface RulesResponse {
  rules?: RuleSummary[]
  total?: number
}

export interface CharacterSchemaResponse {
  ok?: boolean
  error?: string
  rule_attrs?: RuleAttribute[]
  rule_attrs_total?: number
  rule_classes?: string[]
  rule_special_stats?: SpecialStatSpec[]
  rule_meta?: RuleMeta
  skill_pool?: Array<string | SkillSpec>
  ruleset_runtime?: RulesetRuntimeMeta
}

export interface RuleSpecialStat extends JsonObject {
  key: string
  name?: string
  max?: number
  initial?: number
}

export interface RuleTemplate extends JsonObject {
  rule_id?: string
  gm_title?: string
  rule_name?: string
  source_rule_id?: string
  scene_image?: SceneImageRef
  /** Optional pool of content-provided defaults; scene_image remains the legacy primary. */
  scene_images?: SceneImageRef[]
  description?: string
  dice_system?: string
  combat_model?: string
  mechanics?: string
  ruleset_level?: string
  attribute_points?: number
  max_skills?: number
  skill_point_total?: number
  currency?: string
  currency_system?: CurrencySystem
  hp_formula?: string
  special_stats?: RuleSpecialStat[]
  gm_prompt_appendix?: string
  attributes?: RuleAttributeEdit[]
  skill_pool?: SkillSpec[]
  skills?: SkillSpec[]
  custom?: boolean
}

export interface RuleDetailResponse {
  ok?: boolean
  rule?: RuleTemplate
  error?: string
  ruleset_runtime?: RulesetRuntimeMeta
}

export interface RuleForm {
  rule_id: string
  rule_name: string
  description: string
  dice_system: string
  combat_model: string
  mechanics: string
  ruleset_level: string
  attribute_points: number
  max_skills: number
  skill_point_total: number
  currency: string
  currency_has_minor: boolean
  currency_major: string
  currency_minor: string
  currency_rate: number
  currency_symbol: string
  currency_simple_editable: boolean
  hp_formula: string
  special_stats: RuleSpecialStat[]
  gm_prompt_appendix: string
  attributes: RuleAttributeEdit[]
}

export type RuleEditorState =
  | { mode: 'new'; source_rule_id: string; id: string; name: string }
  | { mode: 'copy'; source_rule_id: string; id: string; name: string }
  | { mode: 'edit'; id: string; name: string }
export interface PluginField {
  type: string
  title?: string
  description?: string
  default?: unknown
  enum?: string[]
  minimum?: number
  maximum?: number
  exclusiveMinimum?: number
  exclusiveMaximum?: number
  minLength?: number
  maxLength?: number
  ui?: {
    control?: string
    group?: string
    sensitive?: boolean
    order?: number
    generate?: boolean
    env?: string
    options_source?: string
    api_format?: string
    provider_ref_field?: string
    provider_base_url_env?: string
    provider_api_key_env?: string
    provider_api_format_env?: string
  }
}

export interface PluginInfo {
  id: string
  name: string
  version?: string
  description?: string
  plugin_type?: string
  support?: { level: 'supported' | 'partial' | 'reserved' | 'unsupported'; summary: string }
  has_entrypoint?: boolean
  enabled: boolean
  running: boolean
  status: string
  schema?: { properties?: Record<string, PluginField> }
  config?: Record<string, unknown>
  error?: string
  capabilities?: string[]
  permissions?: string[]
  permission_details?: Array<{ id: string; description?: string }>
  min_app_version?: string
  needs_core_update?: boolean
  tool_ui?: string
  tools?: PluginToolDescriptor[]
  contributions?: PluginContribution[]
  docs?: string
  /** 宿主投影的硬依赖（requires.plugins）：装到哪个版本、是否满足。 */
  dependencies?: PluginDependency[]
  /** 反向边：装了哪些插件依赖它。 */
  dependents?: string[]
}

export interface PluginDependency {
  id: string
  minimum_version: string
  available: boolean
  satisfied: boolean
  version?: string
}

export interface PluginToolDescriptor {
  plugin_id: string
  plugin_name: string
  name: string
  title?: string
  description?: string
  input_schema: JsonObject
  tool_ui?: string
}

export interface PluginToolsResponse {
  ok: boolean
  error?: string
  tools: PluginToolDescriptor[]
  total?: number
}

export interface PluginToolInvokeResponse {
  ok: boolean
  error?: string
  plugin_id?: string
  tool_name?: string
  result?: JsonObject
}

export interface PluginContribution {
  plugin_id: string
  plugin_name: string
  plugin_type: string
  kind: string
  key: string
  path: string
  title?: string
  description?: string
}

export interface PluginThemeLayoutEntry {
  region: string
  hide?: boolean
  order?: number
}

export interface PluginTheme {
  schema_version: 2 | 3
  id: string
  name: string
  description?: string
  plugin_id: string
  plugin_name?: string
  tokens?: {
    base?: Record<string, string>
    dark?: Record<string, string>
    light?: Record<string, string>
  }
  /** v3 only: same-origin plugin asset URLs for full stylesheets. */
  styles?: string[]
  /** v3 only: assets declared by this theme's plugin; nothing else is fetchable. */
  assets?: string[]
  /** v3 only: server-side content/asset revision for cache busting. */
  revision?: string
  /** v3 only: existing i18n keys overridden per locale. */
  copy?: Record<string, Record<string, string>>
  /** v3 only: whitelisted region visibility/order directives. */
  layout?: PluginThemeLayoutEntry[]
}

export interface PluginThemesResponse {
  ok: boolean
  error?: string
  themes: PluginTheme[]
  total?: number
}

export interface PluginContentResource {
  id?: string
  name?: string
  character_name?: string
  description?: string
  plugin_id?: string
  plugin_name?: string
  source?: string
  readonly?: boolean
  [key: string]: unknown
}

export interface PluginContentResponse {
  ok: boolean
  error?: string
  resources: Record<string, PluginContentResource[]>
  total?: number
}

export interface PluginContentImportResponse {
  ok?: boolean
  error?: string
  imported_as?: 'character_card' | 'lorebook_entry' | string
  card?: CharacterCard
  entry?: LoreEntry
  source_plugin_id?: string
  [key: string]: unknown
}

export interface PluginMarketplaceItem {
  id: string
  name: string
  version?: string
  description?: string
  plugin_type?: string
  support?: { level: 'supported' | 'partial' | 'reserved' | 'unsupported'; summary: string }
  repository_url?: string
  archive_url?: string
  release_tag?: string
  release_url?: string
  branch?: string
  stars?: number
  distribution?: 'repository' | 'bundled' | string
  listing_status?: 'approved' | 'paused' | 'withdrawn' | string
  listing_status_reason?: string
  listing_status_at?: string
  risk_level?: 'declarative' | 'unrestricted-process' | 'bundled' | 'unknown' | string
  update_policy?: 'automatic' | 'notify' | 'application' | 'approval-required' | 'blocked' | string
  author?: unknown
  license?: string
  tags?: string[]
  capabilities?: string[]
  permissions?: string[]
  tool_ui?: string
  min_app_version?: string
  needs_core_update?: boolean
  docs?: string
  homepage?: string
  installed?: boolean
  installed_version?: string
  installed_commit_sha?: string
  installed_update_policy?: string
  trust_level?: 'official' | 'verified' | 'community' | string
  commit_sha?: string
  approved_release_tag?: string
  approved_commit?: string
  approved_archive_url?: string
  approved_artifact_sha256?: string
  approved_permissions?: string[]
  permission_changes?: string[]
  verified?: boolean
  installable?: boolean
  verification_error?: string
  latest?: {
    version?: string
    release_tag?: string
    release_url?: string
    commit_sha?: string
    published_at?: string
    requires_approval?: boolean
  }
  manifest?: Record<string, unknown>
  stats?: {
    downloads_total?: number
    downloads_30d?: number
    installs_total?: number
    likes?: number
    rating_count?: number
    rating_average?: number
    rating_score?: number
  }
  security?: {
    install_allowed?: boolean
    blocking_reasons?: string[]
    warning_reasons?: string[]
    [key: string]: unknown
  }
  readme?: {
    available?: boolean
    status?: string
    content_hash?: string | null
    synced_at?: string | null
  }
  liked?: boolean
  own_rating?: { stars: number; tags: string[] } | null
  // Hub 详情把"当前安装实例是否已点赞/已评分"放在 viewer 里（installation 维度）
  viewer?: {
    liked?: boolean
    rating?: { stars: number; tags: string[] } | null
  }
  generated_at?: string
}

export interface PluginUiView {
  plugin_id: string
  plugin_name: string
  descriptor: Record<string, unknown>
}

export interface PluginUiResponse {
  ok: boolean
  views: PluginUiView[]
  diagnostics?: Array<{ plugin_id: string; error: string }>
  error?: string
}

export interface PluginMarketplaceResponse {
  ok: boolean
  error?: string
  plugins: PluginMarketplaceItem[]
  total?: number
  source?: {
    mirror_name?: string
    mirror_id?: string
    mirror_index?: number
    total_mirrors?: number
    elapsed_ms?: number
    url?: string
    error?: string
    hub?: boolean
    stale?: boolean
  }
}

export interface HubPreferences {
  ok: boolean
  available: boolean
  telemetry_enabled: boolean
  choice_made: boolean
  identity_created: boolean
  legal_version: string
  legal_accepted: boolean
  legal_documents: Record<'terms' | 'privacy', {
    version: string
    updated_at: string
    language: 'zh' | 'en'
    sha256: string
  }>
}

export interface HubPluginReadmeResponse {
  ok: boolean
  plugin_id: string
  html: string
  markdown?: string
  content_hash?: string
  synced_at?: string
  source?: {
    hub?: boolean
    github?: boolean
    cached?: boolean
    stale?: boolean
    error?: string
  }
}

export interface HubRatingSummary {
  ok: boolean
  count: number
  average: number
  bayesian_score: number
  distribution: Record<'1' | '2' | '3' | '4' | '5', number>
}

export interface PluginMirror {
  id: string
  name: string
  raw_prefix: string
  clone_prefix: string
  enabled: boolean
  priority: number
}

export interface PluginMirrorsResponse {
  ok: boolean
  error?: string
  mirrors: PluginMirror[]
}

export interface PluginMirrorTestResult {
  ok: boolean
  error?: string
  mirror_id?: string
  mirror_name?: string
  mirror_index?: number
  total_mirrors?: number
  elapsed_ms?: number
  status?: number
  url?: string
}

export interface PluginMirrorTestResponse {
  ok: boolean
  error?: string
  results: PluginMirrorTestResult[]
}

export interface SecretField {
  configured: boolean
  masked: string
}

export interface AiProvider {
  id: string
  name: string
  base_url: string
  api_format: 'openai' | 'anthropic' | string
  models?: string[]
  model_capabilities?: Record<string, 'chat' | 'image' | 'embedding' | 'tts' | 'asr'>
  api_key?: SecretField
}

export interface BotTokenResponse {
  ok: boolean
  token: string
  masked: string
  regenerated: boolean
}

export interface GamePreferences {
  push_enabled: boolean
  quick_actions_enabled: boolean
  dice_reveal_mode: 'auto' | 'click'
  luck_timeout_seconds: number
  narrative_perspective: 'auto' | 'immersive' | 'third_person'
  story_mode: StoryMode
  gm_style_override: GmStyle | null
  advancement_mode: 'milestone' | 'xp'
  advancement_authority: 'ai_gm' | 'gm'
}

export interface AppConfig {
  game_defaults?: GamePreferences
  /** 服务器版本（/api/config 公开下发，供客户端做版本兼容提示） */
  server_version?: string
  /** 服务器仍能正确服务的最低客户端版本；客户端版本低于它应提示升级 App */
  min_client_version?: string
  model?: string
  ai_providers?: AiProvider[]
  llm_provider_ref?: string
  fallback1_provider_ref?: string
  fallback2_provider_ref?: string
  embedding_provider_ref?: string
  tts_provider_ref?: string
  asr_provider_ref?: string
  imagegen_provider_ref?: string
  fallback1_enabled?: boolean
  fallback1_model?: string
  fallback2_enabled?: boolean
  fallback2_model?: string
  embedding_enabled?: boolean
  embedding_source?: 'external' | 'local' | string
  embedding_local_model_id?: string
  embedding_local_models?: Array<{ id: string; display_name?: string; version?: string; dimension?: number; license?: string; status?: string; error?: string }>
  embedding_model_catalog?: Array<{ id: string; display_name?: string; version?: string; dimension?: number; license?: string; status?: string; size_bytes?: number; error?: string }>
  embedding_config_revision?: string
  embedding_model?: string
  embedding_max_input?: number
  embedding_status?: {
    profile?: string | null
    total_active?: number
    ready_current_profile?: number
    pending?: number
    state?: 'ready' | 'rebuilding' | 'disabled' | string
    rebuild_error?: string
  }
  narrative_max_tokens?: number
  character_gen_max_tokens?: number
  summary_max_tokens?: number
  brief_max_tokens?: number
  analysis_max_tokens?: number
  text_gen_max_tokens?: number
  assistant_agent_max_tokens?: number
  assistant_agent_task_max_tokens?: number
  llm_generation_options?: Partial<Record<'temperature' | 'top_p' | 'frequency_penalty' | 'presence_penalty', number>>
  context_recent_rounds?: number
  check_model_enabled?: boolean
  check_provider_ref?: string
  check_model?: string
  proxy_enabled?: boolean
  proxy_url?: string
  proxy_source?: string
  proxy_supported?: boolean
  public_base_url?: string
  web_cors_origins?: string
  web_cors_origins_source?: 'env' | 'config' | string
  access_password?: SecretField
  bot_token?: SecretField
  bot_token_source?: 'env' | 'generated'
  update_channel?: 'stable' | 'preview'
  tts_provider?: 'browser' | 'openai-compatible' | 'gpt-sovits' | 'edge-tts' | 'local-kokoro'
  tts_model?: string
  tts_audio_format?: 'mp3' | 'opus' | 'aac' | 'flac' | 'wav' | 'pcm'
  tts_default_voice?: string
  tts_gm_voice?: string
  tts_player_voice?: string
  tts_timeout_seconds?: number
  tts_cache_mb?: number
  asr_provider?: 'disabled' | 'openai-compatible'
  asr_model?: string
  asr_timeout_seconds?: number
  imagegen_enabled?: boolean
  imagegen_auto_scene?: boolean
  imagegen_manual_scene?: boolean
  imagegen_auto_storyboard?: boolean
  imagegen_auto_use_manual_prompt?: boolean
  imagegen_manual_rules?: string
  imagegen_manual_prompt?: string
  imagegen_auto_rules?: string
  imagegen_auto_prompt?: string
  imagegen_provider?: 'openai-compatible' | 'minimax'
  imagegen_model?: string
  imagegen_square_size?: string
  imagegen_landscape_size?: string
  imagegen_quality?: string
  imagegen_style_prefix?: string
  imagegen_timeout_seconds?: number
  test_timeout_seconds?: number
  model_request_timeout_seconds?: number
  [key: string]: unknown
}

export interface TtsVoiceProfile {
  id: string
  name: string
  engine: 'openai-compatible' | 'gpt-sovits' | 'edge-tts' | string
  voice_id?: string
  language?: string
  description?: string
  plugin_id?: string
  plugin_name?: string
  preview_url?: string
  license?: string
  source?: 'personal' | 'plugin' | 'provider' | string
}

export interface TtsPersonalVoiceProfile {
  id: string
  name: string
  engine: 'openai-compatible' | 'gpt-sovits' | 'edge-tts'
  voice_id?: string
  language?: string
  description?: string
  prompt_text?: string
  prompt_language?: string
  server_reference_path?: string
  has_reference_audio?: boolean
  source: 'personal'
}

export interface TtsPersonalVoiceProfileInput {
  name: string
  engine: 'openai-compatible' | 'gpt-sovits' | 'edge-tts'
  voice_id?: string
  language?: string
  description?: string
  prompt_text?: string
  prompt_language?: string
  server_reference_path?: string
  file_data?: string
  file_name?: string
}

export interface TtsPersonalVoiceProfilesResponse {
  ok: boolean
  profiles: TtsPersonalVoiceProfile[]
  total: number
}

export interface TtsVoiceArchetype {
  id: string
  archetype_id: string
  gender: 'male' | 'female' | 'neutral' | string
  age_group: string
  browser_pitch: number
  browser_rate: number
  browser_tokens: string[]
}

export interface TtsVoiceCatalog {
  ok: boolean
  provider: 'browser' | 'openai-compatible' | 'gpt-sovits' | 'edge-tts' | 'local-kokoro'
  backend_enabled: boolean
  model?: string
  audio_format?: string
  default_voice?: string
  gm_voice?: string
  player_voice?: string
  max_text_chars?: number
  voices: TtsVoiceProfile[]
  archetypes?: TtsVoiceArchetype[]
}

export interface TtsSpeechRequest {
  text: string
  voice?: string
  language?: string
  speed?: number
}

export interface TestResult {
  ok: boolean
  error?: string
  response?: string
  elapsed?: number
  tokens?: number
  dimension?: number
  status?: number
}

export interface LoginAuditEntry {
  at: string
  ip: string
  success: boolean
}

export interface LoginAuditResponse {
  entries: LoginAuditEntry[]
  max_entries: number
}

export interface UpdateAsset {
  name: string
  download_url: string
  size?: number
}
export interface UpdateRelease {
  version:string
  tag_name?:string
  name?:string
  body?:string
  html_url?:string
  published_at?:string
  prerelease?:boolean
  assets?:UpdateAsset[]
}
export interface UpdateCheckResponse {
  ok:boolean
  error?:string
  message?:string
  current_version:string
  repository?:string
  update_available:boolean
  no_release?:boolean
  channel?:string
  latest?:UpdateRelease
  release_url?:string
  releases_url?:string
  source_url?:string
  install_hint?:Record<string,string>
}
export interface UpdateSelfUpdateInfo {
  supported:boolean
  mode?:'portable' | 'source' | 'development' | 'docker'
  reason:string
  hint:string
}
export interface UpdateStatusResponse {
  state:'idle' | 'downloading' | 'verifying' | 'staged' | 'applying' | 'restarting' | 'done' | 'rolled-back' | 'failed'
  operation?:'update' | 'rollback'
  version?:string
  kind?:'source' | 'portable' | 'docker'
  asset?:string
  downloaded_bytes?:number
  total_bytes?:number
  mirror_used?:string
  error?:string
  path?:string
  sha256?:string
  downloaded_at?:number
  restart_needed?:boolean
  candidate_dir?:string
  backup_dir?:string
  rollback?: {
    available:boolean
    mode?:'portable' | 'docker' | 'source' | 'development' | ''
    target_version?:string
    reason?:string
    restores_data?: boolean
  }
  current_version:string
  self_update:UpdateSelfUpdateInfo
}
export interface UpdateDownloadResponse {
  ok:boolean
  error?:string
  state?:string
  version?:string
  asset?:string
  no_release?:boolean
}

export interface TunnelProvider {
  plugin_id: string
  name: string
  running: boolean
  min_app_version?: string
  needs_core_update?: boolean
}

export interface TunnelStatus {
  ok: boolean
  active: boolean
  url?: string
  published_at?: number
  public_base_url?: string
  providers: TunnelProvider[]
  error?: string
}

export interface RendezvousPeerInvitation {
  peer_id: string
  token: string
}

export interface RendezvousRoomResponse {
  ok: boolean
  protocol_version: 2
  topology: 'host-star'
  room_code: string
  host_peer_id: string
  host_token: string
  invitations: RendezvousPeerInvitation[]
  expires_at: string
  websocket_url: string
}

export interface RendezvousConfigResponse {
  ok: boolean
  enabled: boolean
  entry_visible: boolean
  load_level: 'normal' | 'busy' | 'nearly_full'
  max_peers_per_room: number
  retry_after: number
  message: string
}

export interface UpdateApplyResponse {
  ok:boolean
  error?:string
  state?:string
  version?:string
  operation?:'update' | 'rollback'
}
export interface ApplicationRestartResponse {
  ok:boolean
  error?:string
  restarting?:boolean
  boot_id:string
}
export interface ApplicationHealthResponse {
  ok:boolean
  version:string
  pid:number
  boot_id:string
}

export interface NetworkAddress {
  host: string
  url: string
}
export interface NetworkAddressesResponse {
  ok: boolean
  scheme: string
  port: number
  addresses: NetworkAddress[]
}
export interface PairingCodeResponse {
  ok: boolean
  code: string
  expires_in: number
  expires_at: number
}
export interface PairedDevice {
  id: string
  label: string
  created_at: string
  last_seen_at: string
}
export interface PairedDeviceListResponse {
  ok: boolean
  devices: PairedDevice[]
}
