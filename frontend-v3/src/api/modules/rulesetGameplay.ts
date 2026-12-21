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

export interface AdvancementPreviewResponse {
  ok?: boolean
  revision?: number
  advancement?: JsonRecord
  error?: string
  [key: string]: unknown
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

export interface RestSubmissionOptions {
  preparedSpells?: {
    prepared_spell_refs: string[]
    cantrip_refs?: string[]
  }
  landTerrain?: string
  freeCast?: Record<string, string>
  recovery?: Record<string, { slots?: Record<string, number>; points?: number }>
  bookOfShadows?: { cantrips: string[]; rituals: string[] }
}

function rulePath(ruleId: string, suffix: string, language = ''): string {
  const query = language ? `?language=${encodeURIComponent(language)}` : ''
  return `/rules/${encodeURIComponent(ruleId)}/${suffix}${query}`
}

export const rulesetGameplayApi = {
  // Authoritative Ruleset Gameplay Intents & Decisions
  availableActions: (gameKey: string) =>
    api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/available-actions`),

  submitIntent: (gameKey: string, intent: JsonRecord) => {
    const gesture = intent.entropy === undefined ? sampleGestureEntropy() : null
    const body = gesture
      ? { ...intent, entropy: gesture.entropy, entropy_source: gesture.entropySource }
      : intent
    return api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/intents`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },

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

  // Advancement (Live Character, Character Card, Standalone Ruleset)
  previewLiveAdvancement: (gameKey: string, userId: string, choices: JsonRecord) =>
    api<AdvancementPreviewResponse>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/advancement/preview`,
      { method: 'POST', body: JSON.stringify({ choices }) },
    ),

  applyLiveAdvancement: (
    gameKey: string,
    userId: string,
    choices: JsonRecord,
    expectedRevision: number,
    operationId: string,
  ) =>
    api<AdvancementApplyResponse>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/advancement/apply`,
      {
        method: 'POST',
        body: JSON.stringify({
          choices,
          expected_revision: expectedRevision,
          operation_id: operationId,
        }),
      },
    ),

  previewCardAdvancement: (cardId: string, choices: JsonRecord) =>
    api<AdvancementPreviewResponse>(
      `/character-cards/${encodeURIComponent(cardId)}/advancement/preview`,
      { method: 'POST', body: JSON.stringify({ choices }) },
    ),

  applyCardAdvancement: (
    cardId: string,
    choices: JsonRecord,
    expectedRevision: number,
    operationId: string,
  ) =>
    api<AdvancementApplyResponse>(
      `/character-cards/${encodeURIComponent(cardId)}/advancement/apply`,
      {
        method: 'POST',
        body: JSON.stringify({
          choices,
          expected_revision: expectedRevision,
          operation_id: operationId,
        }),
      },
    ),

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

  previewRulesetAdvancement: (
    ruleId: string,
    character: JsonRecord,
    choices: JsonRecord,
    language = '',
  ) =>
    api<AdvancementPreviewResponse>(rulePath(ruleId, 'advancement/preview', language), {
      method: 'POST',
      body: JSON.stringify({ character, choices }),
    }),

  applyRulesetAdvancement: (
    ruleId: string,
    character: JsonRecord,
    choices: JsonRecord,
    language = '',
  ) =>
    api<AdvancementApplyResponse>(rulePath(ruleId, 'advancement/apply', language), {
      method: 'POST',
      body: JSON.stringify({ character, choices }),
    }),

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
