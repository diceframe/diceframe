import { api } from '@/api/client'
import { sampleGestureEntropy } from '@/lib/gestureEntropy'

export type JsonRecord = Record<string, unknown>

export interface RulesetCombatTranscriptEntry {
  seq: number
  speaker_id: string
  speaker_name: string
  kind: 'speech' | 'ally_line' | 'gm_narration'
  text: string
  round: number
}

export interface GameplayResponse {
  ok?: boolean
  error?: string
  code?: string
  gameplay?: JsonRecord
  available_actions?: JsonRecord[]
  panels?: JsonRecord[]
  pending_decisions?: JsonRecord[]
  combat?: JsonRecord
  combat_transcript?: RulesetCombatTranscriptEntry[]
  recent_combat_events?: JsonRecord[]
  campaign?: JsonRecord
  encounter?: JsonRecord
  result?: JsonRecord
  version?: number
  [key: string]: unknown
}

export type TurnControlCommandAction = 'takeover' | 'restore_for_turn' | 'restore_persistent'

export interface TurnControlCommandBody {
  action: TurnControlCommandAction
  actor_ref?: string
}

export interface SpellPreviewResponse {
  ok: boolean
  preview?: boolean
  version?: number
  code?: string
  error?: string
  result?: { affected?: string[] }
}

export interface TravelMutationResponse {
  ok: boolean
  error?: string
  code?: string
  [key: string]: unknown
}

export interface TacticalSceneLightProjection {
  canonical_id: string
  position: { x: number; y: number }
  rotation: number
  radius: { dim: number; bright: number }
  color: string
  intensity: number
  angle: number
  hidden?: boolean
}

export interface TacticalSceneEnvironment {
  darkness: number
  global_illumination: boolean
  weather?: string
}

export interface TacticalSceneProjection {
  canonical_id: string
  display_name?: string
  dimensions: {
    width: number
    height: number
    offset_x?: number
    offset_y?: number
  }
  grid: {
    type: string
    size: number
    distance?: number
  }
  background?: {
    source_path?: string
    asset_id?: string
  } | null
  environment?: TacticalSceneEnvironment | null
  placeables: {
    tokens?: Record<string, { actor_ref?: { kind?: string; id?: string } | null }>
    lights?: Record<string, TacticalSceneLightProjection>
  }
}

export interface TacticalSceneReadResponse {
  ok: boolean
  scene?: TacticalSceneProjection | null
}

export interface EncounterMapPrepareResponse {
  ok: boolean
  scene_id: string
  variant?: string
  token_count?: number
  activated?: boolean
  idempotent?: boolean
  error?: string
}

export interface AdvancementApplyResponse {
  ok?: boolean
  revision?: number
  character?: JsonRecord
  error?: string
  [key: string]: unknown
}

export interface PendingChoicesResponse {
  ok?: boolean
  revision?: number
  missing?: JsonRecord[]
}

export type RestVote = 'agree' | 'agree_abstain' | 'disagree'

export interface RestSubmissionOptions {
  /** Ballot cast by this request; omitted callers agree and join the rest. */
  vote?: RestVote
  preparedSpells?: {
    prepared_spell_refs: string[]
    cantrip_refs?: string[]
  }
  landTerrain?: string
  freeCast?: Record<string, string>
  recovery?: Record<string, { slots?: Record<string, number>; points?: number }>
  bookOfShadows?: { cantrips: string[]; rituals: string[] }
}

export const rulesetGameplayApi = {
  // Authoritative Ruleset Gameplay Intents & Decisions
  availableActions: (gameKey: string) =>
    api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/available-actions`),

  submitIntent: (gameKey: string, intent: JsonRecord) => {
    // Closed-shape server intents (adventure commands, scene facts, spell
    // adjudication replies) accept an exact field set; injecting gestural
    // entropy into them is rejected as unexpected fields.
    const type = String(intent.type || '')
    const closedShape = type.startsWith('adventure.')
      || type.startsWith('scene.')
      || type === 'spell.adjudication.resolve'
    const gesture = intent.entropy === undefined && !closedShape ? sampleGestureEntropy() : null
    const body = gesture
      ? { ...intent, entropy: gesture.entropy, entropy_source: gesture.entropySource }
      : intent
    return api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/intents`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },

  submitTurnControl: (gameKey: string, body: TurnControlCommandBody) =>
    api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/turn-control`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  previewIntent: (gameKey: string, intent: JsonRecord) =>
    api<SpellPreviewResponse>(`/games/${encodeURIComponent(gameKey)}/intents`, {
      method: 'POST',
      body: JSON.stringify({ ...intent, preview: true }),
    }),

  resolveDecision: (gameKey: string, decisionId: string, intent: JsonRecord) =>
    api<GameplayResponse>(
      `/games/${encodeURIComponent(gameKey)}/decisions/${encodeURIComponent(decisionId)}`,
      { method: 'POST', body: JSON.stringify(intent) },
    ),

  // Encounter Planning & Tactical Scene Queries
  planTemporaryEncounter: (gameKey: string) =>
    api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/ruleset/temporary-encounter`, {
      method: 'POST',
      body: '{}',
    }),

  advanceCombatScheduler: (gameKey: string) =>
    api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/combat/scheduler/advance`, {
      method: 'POST',
      body: '{}',
    }),

  prepareEncounterMap: (gameKey: string, options: { activate?: boolean } = {}) =>
    api<EncounterMapPrepareResponse>(`/games/${encodeURIComponent(gameKey)}/encounter-map/prepare`, {
      method: 'POST',
      body: JSON.stringify({
        confirm: true,
        ...(options.activate ? { activate: true } : {}),
      }),
    }),

  fetchActiveTacticalScene: (gameKey: string) =>
    api<TacticalSceneReadResponse>(`/games/${encodeURIComponent(gameKey)}/tactical-scene`),

  fetchTacticalScene: (gameKey: string, sceneId: string) =>
    api<TacticalSceneReadResponse>(
      `/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}`,
    ),

  // S10 Road Scene & Travel Resume / Revision
  resumeTravel: (gameKey: string, body: { destination?: string; actor_id?: string } = {}) =>
    api<TravelMutationResponse>(`/games/${encodeURIComponent(gameKey)}/travel/resume`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  revokeScene: (gameKey: string, body: { occurrence_id: string; reason?: string }) =>
    api<TravelMutationResponse>(`/games/${encodeURIComponent(gameKey)}/scene/revoke`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  replaceScene: (gameKey: string, body: { occurrence_id: string; reason?: string }) =>
    api<TravelMutationResponse>(`/games/${encodeURIComponent(gameKey)}/scene/replace`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  createManualRollRequest: (gameKey: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/roll-requests`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Advancement card pending-choice repair
  fetchCardPendingChoices: (cardId: string) =>
    api<PendingChoicesResponse>(
      `/character-cards/${encodeURIComponent(cardId)}/choices/pending`,
    ),

  completeCardChoices: (
    cardId: string,
    repairs: JsonRecord,
    expectedRevision: number,
    operationId: string,
  ) =>
    api<AdvancementApplyResponse>(
      `/character-cards/${encodeURIComponent(cardId)}/choices/complete`,
      {
        method: 'POST',
        body: JSON.stringify({
          repairs,
          expected_revision: expectedRevision,
          operation_id: operationId,
        }),
      },
    ),

  // Rest, Spell Preparation & Rituals
  restOptions: (gameKey: string, userId: string) =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/rest/options`,
    ),

  spellOptions: (gameKey: string, userId: string) =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/spells`,
    ),

  submitRest: (
    gameKey: string,
    userId: string,
    rest: 'short' | 'long',
    hitDice: Record<string, number>,
    expectedRevision: number,
    operationId: string,
    options: RestSubmissionOptions | null = null,
  ) => {
    const body: JsonRecord = {
      rest,
      hit_dice: rest === 'short' ? hitDice : {},
      confirm_elapsed_time: true,
      expected_revision: expectedRevision,
      operation_id: operationId,
    }
    if (options?.vote) body.vote = options.vote
    if (options?.preparedSpells) body.prepared_spells = options.preparedSpells
    if (options?.landTerrain) body.land_terrain = options.landTerrain
    if (options?.freeCast && Object.keys(options.freeCast).length) {
      body.free_cast = options.freeCast
    }
    if (options?.recovery && Object.keys(options.recovery).length) {
      body.recovery = options.recovery
    }
    const book = options?.bookOfShadows
    if (book?.cantrips.length && book.rituals.length) {
      body.book_of_shadows = { cantrips: book.cantrips, rituals: book.rituals }
    }
    return api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/rest`,
      { method: 'POST', body: JSON.stringify(body) },
    )
  },

  decideRest: (gameKey: string, approve: boolean, operationId: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/rest/decide`, {
      method: 'POST',
      body: JSON.stringify({ approve, operation_id: operationId }),
    }),

  pauseRestPlan: (gameKey: string, userId: string) =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/rest/pause`,
      { method: 'POST', body: '{}' },
    ),

  resumeRestPlan: (gameKey: string, userId: string) =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/rest/resume`,
      { method: 'POST', body: '{}' },
    ),

  ritualOptions: (gameKey: string, userId: string) =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/ritual/options`,
    ),

  performRitual: (
    gameKey: string,
    userId: string,
    options: { resource_id?: string; expected_revision: number; operation_id: string },
  ) =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/ritual`,
      {
        method: 'POST',
        body: JSON.stringify({ ...options, confirm_elapsed_time: true }),
      },
    ),
}
