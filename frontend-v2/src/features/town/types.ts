export type BiomeType = 'valley' | 'lakeside' | 'forest'
export type SeasonType = 'spring' | 'summer' | 'autumn' | 'winter'
export type WeatherType = 'sunny' | 'rainy'
export type Direction = 'down' | 'up' | 'left' | 'right'
export type ExpressionType = 'neutral' | 'happy' | 'surprised' | 'serious'

export type TileKind =
  | 'grass'
  | 'grass_flower'
  | 'dirt_path'
  | 'stone_path'
  | 'water'
  | 'bridge'
  | 'soil_dry'
  | 'soil_wet'

export type CropId = 'wheat' | 'berry'

export interface CropPlot {
  cropId: CropId
  stage: number
  wateredToday: boolean
  daysGrown: number
}

export type StructureKind =
  | 'farmhouse'
  | 'smithy'
  | 'tavern'
  | 'general_store'
  | 'mine_entrance'
  | 'notice_board'
  | 'tree'
  | 'rock'
  | 'lamp'
  | 'fence'
  | 'brew_barrel'
  | 'flower_pot'
  | 'shop_stall'
  | 'workbench'

export interface TownStructure {
  id: string
  kind: StructureKind
  tx: number
  ty: number
  width: number
  height: number
  labelKey?: string
  emitsLight?: boolean
}

export type ToolId =
  | 'hoe'
  | 'watercan'
  | 'seed_wheat'
  | 'seed_berry'
  | 'harvest'
  | 'build_fence'
  | 'build_barrel'
  | 'build_lamp'
  | 'build_pot'
  | 'build_stall'

export type PlayerOrigin = 'farmer' | 'merchant' | 'miner'
export type PlayStyle = 'cozy' | 'rival' | 'sandbox'
export type BondLevel = 'stranger' | 'acquaintance' | 'best_friend' | 'partner'

export interface TownPlayerProfile {
  name: string
  hairColor: string
  outfitColor: string
  skinColor: string
  accentColor: string
  origin: PlayerOrigin
  avatarUrl?: string
  spriteSheetUrl?: string
}

export interface TownCastDraft {
  id: string
  sourceCardId?: string
  name: string
  roleTitle: string
  personality: string
  greeting: string
  avatarUrl: string
  spriteSheetUrl: string
  accentColor: string
}

export interface TownRecipe {
  id: string
  label: string
  output_id: string
  output_qty: number
  inputs: Record<string, number>
}

export interface TownShopSlot {
  id: string
  itemId: string
  qty: number
  price: number
}

export interface TownFestivalState {
  name: string
  nextDay: number
  intervalDays: number
  prizeGold: number
  active: boolean
  trophies: number
  lastResult: {
    won: boolean
    playerScore: number
    rivalScore: number
    prize: number
    itemId: string
  } | null
}

export interface InventoryItem {
  id: string
  nameKey: string
  category: 'seed' | 'crop' | 'material' | 'product' | 'structure'
  quantity: number
  basePrice: number
  icon: string
}

export type TownStoryteller = 'peaceful' | 'dramatic' | 'randy'

export interface TownMemoryItem {
  id: string
  day: number
  text: string
  importance: number
  confidence: 'candidate' | 'supported' | 'rejected'
  source: string
}

export interface TownBulletinNote {
  id: string
  day: number
  authorId: string
  authorName: string
  title: string
  content: string
  isAnonymous: boolean
  isRumor: boolean
  readByNpcIds: string[]
  createdAt: number
}

export interface TownStorytellerEvent {
  id: string
  day: number
  tickSeq: number
  storyteller: TownStoryteller
  kind: string
  detail: string
}

export interface TownNpcRelation {
  score: number
  label: string
  targetName?: string
}

export interface TownSpeechRecord {
  id: string
  day: number
  timeText: string
  partnerId: string
  partnerName: string
  location: string
  speech: string
  innerThought: string
}

export interface TownDialogueTurn {
  speakerId: string
  speakerName: string
  roleTitle?: string
  listenerId?: string
  listenerName?: string
  speech: string
  innerThought: string
  mood: ExpressionType
  action?: string
}

export interface TownWorldEffect {
  type: 'schedule_meetup' | 'post_bulletin' | 'verify_rumor' | 'move_goal' | string
  actorName: string
  targetName?: string
  locationId?: string
  locationName?: string
  detail?: string
}

export interface TownScenarioBeat {
  kind: string
  phase: string
  eventKey: string
  actorName?: string
  targetName?: string
  detail?: string
  winner?: string
  round?: number
}

export interface TownLiveEvent {
  id: string
  tickSeq: number
  day: number
  timeText: string
  locationId: string
  speakerAId: string
  speakerBId: string
  turns: TownDialogueTurn[]
  hearsay: string
  topicCause?: string
  triggerCause?: string
  worldEffect?: TownWorldEffect | null
  scenarioBeat?: TownScenarioBeat | null
  clueUnlocked?: string
  clueTitle?: string
  ambientMoves?: Array<{ npcId: string; locationId: string; objectId?: string }>
  dramaScore: number
  providerMode: string
  model?: string
}

export interface TownScenarioClue {
  id: string
  title: string
  detail: string
  unlocked: boolean
}

export interface TownScenarioState {
  title?: string
  hook?: string
  phases?: string[]
  phaseIndex?: number
  currentPhase?: string
  clues?: TownScenarioClue[]
}

export interface TownWorldLocation {
  id: string
  name: string
  description?: string
  indoor?: boolean
  x?: number
  y?: number
  w?: number
  h?: number
}

export interface TownInteractiveObject {
  id: string
  name: string
  description: string
  interactions?: string[]
}

export interface TownNpcNeeds {
  energy: number
  social: number
  curiosity: number
  peace: number
}

export interface TownWardrobeItem {
  id: string
  worldId: string
  label: string
  labelEn?: string
  roleTitle: string
  roleTitleEn?: string
  personality?: string
  personalityEn?: string
  greeting?: string
  greetingEn?: string
  accentColor?: string
  spriteSheetUrl: string
  portraitUrl: string
}

export interface TownMapTemplateProp {
  kind: TownPropKind
  label: string
  x: number
  y: number
  scale?: number
  rotY?: number
  imageUrl?: string
}

export interface TownMapTemplate {
  id: string
  builtin: boolean
  nameKey?: string
  name?: string
  description?: string
  themeId?: string
  topology: string
  seed: string
  recommendedThemes?: string[]
  props: TownMapTemplateProp[]
  buildingCount: number
  propCount: number
  updatedAt?: number
}

export interface TownTimelineFrame {
  tickSeq: number
  day: number
  timeText: string
  phase: string
  event: TownLiveEvent
  npcLocations: Record<string, string>
}

export interface OverlayAnchor {
  id: string
  name: string
  roleTitle: string
  screenX: number
  screenY: number
  zoom: number
  isSpeaking: boolean
  isFollowed: boolean
  mood: ExpressionType
  statusText: string
  bubbleSpeech: string
  bubbleThought: string
}

export interface MinimapEntityDot {
  id: string
  nx: number
  ny: number
  color: string
  isPlayer?: boolean
  isSpeaking?: boolean
  isFollowed?: boolean
}

export interface CameraViewportNorm {
  x: number
  y: number
  w: number
  h: number
  zoom: number
}

export interface TownTickResponse {
  ok: boolean
  event?: TownLiveEvent
  state?: TownSaveData
  code?: string
}

export interface TownSandboxChatResponse {
  ok: boolean
  providerMode: 'llm' | 'fallback'
  model?: string
  reply: string
  innerThought: string
  mood: ExpressionType
}

export interface TownNpc {
  id: string
  sourceCardId?: string
  name: string
  roleKey: string
  roleTitle?: string
  accentColor: string
  hairColor: string
  outfitColor: string
  skinColor: string
  avatarUrl?: string
  spriteSheetUrl?: string
  pixelX?: number
  pixelY?: number
  locationId?: string
  motivation?: string
  appearanceHint?: string
  needs?: TownNpcNeeds
  tx: number
  ty: number
  homeTx: number
  homeTy: number
  workTx: number
  workTy: number
  gold: number
  trust: number
  mood: ExpressionType
  personalityKey: string
  personality?: string
  greetingKey: string
  greeting?: string
  memories: string[]
  wantsItemId: string
  sellsItemId: string
  aiTier: 'deep' | 'routine'
  bond?: BondLevel
  statusText?: string
  innerThought?: string
  pendingWhisper?: string
  relations?: Record<string, TownNpcRelation>
  speechHistory?: TownSpeechRecord[]
  traits?: string[]
  currentGoal?: { key: string; targetLocationId: string; progress: number }
  memoryStream?: TownMemoryItem[]
  coreBeliefs?: Array<{ day: number; text: string; confidence: string }>
  pocketItems?: Array<{ id: string; itemKey: string; secret: boolean }>
  scheduleSlot?: string
}

export interface TownContract {
  id: string
  npcId: string
  npcName: string
  title: string
  terms: string
  dailyPayoutGold: number
  supplyItemId: string
  supplyQtyPerDay: number
  daysRemaining: number
  signedDay: number
  status: 'active' | 'completed' | 'breached'
}

export interface MarketPrice {
  itemId: string
  price: number
  trend: 'up' | 'down' | 'flat'
  stock: number
}

export interface GazetteEntry {
  id: string
  day: number
  tag: 'market' | 'weather' | 'social' | 'contract'
  text: string
}

export interface TownQuest {
  id: string
  title: string
  hint: string
  metric: string
  target: number
  progress: number
  reward_gold: number
  target_npc_id?: string
  completed: boolean
  claimed: boolean
}

export interface TownCaravanState {
  name: string
  nextArrivalDay: number
  intervalDays: number
  targetItemId: string
  targetQty: number
  baseBidCap: number
  rivalNpcId: string
  active: boolean
  lastResult: {
    won: boolean
    playerBid: number
    rivalBid: number
    earned: number
  } | null
}

export interface TownProjectState {
  id: string
  title: string
  requiredWood: number
  requiredGold: number
  rewardGold: number
  contributedWood: number
  contributedGold: number
  completed: boolean
  customName: string
}

export interface TownThemeLabels {
  landmarks?: Record<string, string>
  items?: Record<string, string>
  craftRecipe?: {
    output_id: string
    input_id: string
    input_qty: number
    label: string
  }
  recipes?: TownRecipe[]
}

export interface DialogueMessage {
  id: string
  sender: 'player' | 'npc' | 'system'
  text: string
  expression?: ExpressionType
  badge?: string
}

export interface TownSaveSummary {
  id: string
  name: string
  themeId: string
  seed: string
  biome: BiomeType
  day: number
  season: SeasonType
  gold: number
  npcCount?: number
  updatedAt: number
}

export interface TownThemeSummary {
  id: string
  featured?: boolean
  engineMode?: string
  worldPackId?: string
  name: string
  name_en: string
  subtitle: string
  subtitle_en: string
  default_biome: BiomeType
  default_seed: string
  thumbnailUrl?: string
  characterCount?: number
  defaultCast?: TownCastDraft[]
  scenarioTitle?: string
  scenarioHook?: string
  defaultTopology?: string
  defaultScenarioKind?: TownScenarioKind
  palette?: Record<string, string>
}

export interface DfLorebookPreview {
  id: string
  name: string
  description: string
  entryCount: number
}

export interface DfCharacterCardPreview {
  id: string
  name: string
  roleTitle?: string
  summary: string
  personality?: string
  greeting?: string
  avatarUrl: string
  portrait?: {
    kind?: string
    id?: string
    asset_id?: string
    plugin_id?: string
    path?: string
  } | null
}

export interface TownMailItem {
  id: string
  day: number
  fromNpcId: string
  fromName: string
  giftItemId: string
  giftQty: number
  giftGold: number
  noteCode: string
  claimed: boolean
}

export interface TownOnlinePeer {
  peerId: string
  name: string
  color: string
  tx: number
  ty: number
}

export type TownPlayMode = 'trpg' | 'aquarium' | 'sandbox'
export type TownRuleSystem = 'd20' | 'd100' | 'narrative'
export type TownUiTheme = 'obsidian' | 'parchment'
export type TownSkillName = 'perception' | 'insight' | 'persuasion' | 'stealth'

export interface TownAvatarStats {
  perception: number
  insight: number
  persuasion: number
  stealth: number
}

export interface TownFateClue {
  id: string
  targetType: 'npc' | 'object' | 'scene'
  targetId: string
  targetName: string
  skill: TownSkillName
  dc: number
  clueKey: string
  pointsToNpcId: string
  discovered: boolean
  discoveredByCheckId: string
}

export interface TownFateSeed {
  code: string
  culpritNpcId: string
  redHerringNpcId: string
  motiveKey: string
  revealed: boolean
  clues: TownFateClue[]
}

export interface TownDoomClock {
  enabled: boolean
  total: number
  remaining: number
  urgency: 'calm' | 'rising' | 'critical' | 'expired'
}

export interface TownSkillCheckRecord {
  id: string
  timestamp: number
  day: number
  ruleSystem: TownRuleSystem
  skill: TownSkillName
  targetType: 'npc' | 'object' | 'scene'
  targetId: string
  targetName: string
  approach: string
  dieSides: number
  roll: number
  modifier: number
  total: number
  dc: number
  outcome: 'crit_success' | 'success' | 'failure' | 'crit_failure'
  effectKey: string
  trustDelta: number
  unlockedClue: TownFateClue | null
}

export interface TownEndingState {
  endingKey: 'true_culprit_caught' | 'lucky_arrest' | 'wrong_accusation' | 'peaceful_pact' | 'culprit_escaped'
  resolvedAt: number
  day: number
  tickSeq: number
  accusedNpcId: string
  accusedNpcName: string
  culpritNpcId: string
  culpritNpcName: string
  motiveKey: string
  motiveNote: string
  cluesDiscovered: number
  cluesTotal: number
  checksTaken: number
}

export interface TownCustomLoreEntry {
  id: string
  title: string
  keywords: string[]
  content: string
  source: string
}

export interface TownBuildingPlot {
  id: string
  locationId: string
  name: string
  level: number
  maxLevel: number
  x: number
  y: number
  width: number
  height: number
  customImageUrl: string
  styleTag: string
  upgradeCostGold: number
  upgradeCostWood: number
}

export type TownBuildingKind =
  | 'build_cottage'
  | 'build_tavern'
  | 'build_smithy'
  | 'build_archive'
  | 'build_store'
  | 'build_council'
  | 'build_watchtower'
  | 'build_apothecary'
  | 'build_shrine'
  | 'build_dockhouse'
  | 'build_hut'
  | 'build_gatehouse'

export type TownWorldPropKind =
  | 'campfire'
  | 'lantern_post'
  | 'wind_lantern'
  | 'brazier'
  | 'bench'
  | 'stall'
  | 'noticeboard'
  | 'stone_well'
  | 'statue'
  | 'supply_crate'
  | 'barrel_stack'
  | 'camp_tent'
  | 'signpost'
  | 'flower_bed'
  | 'altar'
  | 'drying_rack'
  | 'wooden_boat'
  | 'haystack'
  | 'wood_fence'
  | 'stone_table'

export type TownPropKind = TownBuildingKind | TownWorldPropKind

export const TOWN_BUILDING_KINDS: TownBuildingKind[] = [
  'build_cottage',
  'build_tavern',
  'build_smithy',
  'build_archive',
  'build_store',
  'build_council',
  'build_watchtower',
  'build_apothecary',
  'build_shrine',
  'build_dockhouse',
  'build_hut',
  'build_gatehouse',
]

export const TOWN_WORLD_PROP_KINDS: TownWorldPropKind[] = [
  'campfire',
  'lantern_post',
  'wind_lantern',
  'brazier',
  'bench',
  'stall',
  'noticeboard',
  'stone_well',
  'statue',
  'stone_table',
  'flower_bed',
  'altar',
  'camp_tent',
  'supply_crate',
  'barrel_stack',
  'signpost',
  'drying_rack',
  'wooden_boat',
  'haystack',
  'wood_fence',
]

export function isTownBuildingKind(kind: string): kind is TownBuildingKind {
  return String(kind || '').startsWith('build_')
}
export type TownScenarioKind = 'mystery' | 'council_vote' | 'relic_hunt' | 'werewolf' | 'battle_royale' | 'slice_of_life'

export interface TownWerewolfSeat {
  npcId: string
  name: string
  role: 'werewolf' | 'seer' | 'guard' | 'villager'
  alive: boolean
  eliminatedReason: string
}

export interface TownWerewolfState {
  round: number
  phase: 'day_social' | 'dusk_vote' | 'night_action' | 'dawn_report'
  hideRoles: boolean
  seats: TownWerewolfSeat[]
  ballots: Array<{ voterId: string; voterName: string; targetId: string; targetName: string }>
  nightLog: Array<{ round: number; event: string; targetName: string }>
  winner: '' | 'villagers_win' | 'wolves_win'
}

export interface TownBattleRoyaleSurvivor {
  npcId: string
  name: string
  hp: number
  alive: boolean
  kills: number
  weapon: string
}

export interface TownBattleRoyaleState {
  tideRing: number
  maxRings: number
  survivors: TownBattleRoyaleSurvivor[]
  supplyDrops: Array<{ ring: number; itemKey: string; claimedBy: string }>
  combatLog: Array<{ ring: number; event: string; actor: string; target: string; itemKey: string }>
  rescueBoatArrived: boolean
  winnerNpcId: string
  winnerName: string
}

export interface TownCouncilBallot {
  voterId: string
  voterName: string
  candidateId: string
  candidateName: string
  reasonKey: string
}

export interface TownCouncilVoteState {
  round: number
  topicKey: string
  phase: 'campaign' | 'speeches' | 'voting' | 'verdict'
  candidates: Array<{ npcId: string; name: string; roleTitle: string }>
  endorsements: Record<string, string>
  ballots: TownCouncilBallot[]
  winnerNpcId: string
  winnerName: string
}

export interface TownRelicHuntState {
  relicId: string
  relicKey: string
  holderType: 'npc' | 'player' | 'hidden'
  holderId: string
  holderName: string
  alliedHolderId: string
  transferLog: Array<{ day: number; from: string; to: string; method: string }>
}

export interface TownAppointment {
  id: string
  npcId: string
  npcName: string
  locationId: string
  locationName: string
  targetMinutes: number
  day: number
  status: string
}

export interface TownSocialLinksState {
  possessNpcId: string
  companionNpcId: string
  appointments: TownAppointment[]
}

export interface TownConfrontationRecord {
  id: string
  day: number
  npcId: string
  npcName: string
  clueId: string
  clueKey: string
  outcome: 'culprit_shaken' | 'culprit_deflected' | 'alibi_confirmed'
}

export interface TownDecorProp {
  id: string
  kind?: TownPropKind
  isNightLight?: boolean
  label: string
  imageUrl: string
  x: number
  y: number
  scale: number
  rotY?: number
  zoneId?: string
}

export interface TownZone {
  id: string
  kind: 'overworld' | 'interior'
  nameKey: string
  customName: string
  mapUrl: string
  tmjUrl: string
  worldWidth: number
  worldHeight: number
  isCustom: boolean
}

export interface TownVisitorCard {
  id: string
  name: string
  originTown: string
  note: string
  daysRemaining: number
  arrivedDay: number
  spriteSheetUrl: string
  portraitUrl: string
}

export interface DfAdventurePreview {
  id: string
  title: string
  summary: string
  ruleId: string
  source: string
}

export interface TownAiProviderSummary {
  id: string
  name: string
  baseUrl: string
  apiFormat: 'openai' | 'anthropic'
  hasKey: boolean
  models: string[]
}

export interface TownAiStatus {
  ok: boolean
  llm: { ready: boolean; providerRef: string; model: string }
  imagegen: { enabled: boolean; ready: boolean; providerRef: string; model: string }
  providers: TownAiProviderSummary[]
}

export interface NearbyInteractable {
  targetType: 'npc' | 'object'
  targetId: string
  name: string
  screenX: number
  screenY: number
}

export interface TownSaveData {
  id: string
  name: string
  themeId?: string
  engineMode?: string
  worldPackId?: string
  worldWidth?: number
  worldHeight?: number
  mapUrl?: string
  tmjUrl?: string
  thumbnailUrl?: string
  timeFormat?: string
  locations?: TownWorldLocation[]
  interactiveObjects?: TownInteractiveObject[]
  themeLabels?: TownThemeLabels
  playerProfile?: TownPlayerProfile
  playStyle?: PlayStyle
  playMode?: TownPlayMode
  ruleSystem?: TownRuleSystem
  avatarStats?: TownAvatarStats
  artStyle?: { preset: string; prompt: string }
  fateSeed?: TownFateSeed
  doomClock?: TownDoomClock
  checkLog?: TownSkillCheckRecord[]
  endingState?: TownEndingState | null
  customLoreEntries?: TownCustomLoreEntry[]
  buildingPlots?: TownBuildingPlot[]
  decorProps?: TownDecorProp[]
  zones?: TownZone[]
  activeZoneId?: string
  visitors?: TownVisitorCard[]
  storyteller?: TownStoryteller
  storytellerLog?: TownStorytellerEvent[]
  bulletinBoard?: TownBulletinNote[]
  scenarioKind?: TownScenarioKind
  hd2dTopology?: string
  councilVote?: TownCouncilVoteState
  relicHunt?: TownRelicHuntState
  werewolfGame?: TownWerewolfState
  battleRoyale?: TownBattleRoyaleState
  socialLinks?: TownSocialLinksState
  clearedNpcIds?: string[]
  confrontationLog?: TownConfrontationRecord[]
  confrontationBonus?: number
  reputation?: number
  decorScore?: number
  mineDepth?: number
  shopShelf?: TownShopSlot[]
  festival?: TownFestivalState
  welcomeBanner?: {
    npcId: string
    text: string
    dismissed: boolean
  }
  seed: string
  biome: BiomeType
  createdAt: number
  updatedAt: number
  width: number
  height: number
  day: number
  season: SeasonType
  minutesOfDay: number
  weather: WeatherType
  gold: number
  stamina: number
  maxStamina: number
  recentFoods?: string[]
  playerTx: number
  playerTy: number
  tiles: TileKind[]
  crops: Record<string, CropPlot>
  structures: TownStructure[]
  inventory: InventoryItem[]
  npcs: TownNpc[]
  contracts: TownContract[]
  market: MarketPrice[]
  gazette: GazetteEntry[]
  quests?: TownQuest[]
  stats?: Record<string, number>
  caravan?: TownCaravanState
  project?: TownProjectState
  toolLevel?: number
  mailbox?: TownMailItem[]
  shareCode?: string
  lorebookWorldIds?: string[]
  aiUsage?: {
    callsToday: number
    dailyCallLimit: number
    totalTokens: number
  }
  sandboxEnabled: boolean
  scenario?: TownScenarioState
  tickSeq?: number
  liveEvents?: TownLiveEvent[]
  timelineHistory?: TownTimelineFrame[]
  activeSpotlight?: TownLiveEvent | null
}

export interface TownCommandResult {
  ok: boolean
  code: string
  params?: Record<string, unknown>
  questsCompleted?: Array<{ id: string; title: string; rewardGold: number }>
  state?: TownSaveData | null
}

export interface TownDialogueResponse {
  ok: boolean
  providerMode: 'llm' | 'fallback'
  model?: string
  reply: string
  expression: ExpressionType
  proposeContract: boolean
  loreHitCount: number
  state?: TownSaveData
}

export type SandboxBrush = 'grass' | 'dirt_path' | 'stone_path' | 'water' | 'tree' | 'lamp' | 'clear'
export type BookTab = 'bag' | 'residents' | 'market' | 'system'
