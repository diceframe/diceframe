import { api, apiBlob } from '@/api/client'
import { sampleGestureEntropy } from '@/lib/gestureEntropy'

export type JsonRecord = Record<string, unknown>

export interface ProfileActor {
  uid: string
  name: string
  stats?: Record<string, unknown>
  health?: number
  stress?: number
  harm?: number
  inventory: string[]
}

export interface ProfileHistoryEvent {
  revision: number
  actor_uid: string
  move_id?: string
  roll?: number
  success?: boolean
  weather?: string
  shortage?: boolean
}

export interface ProfileView {
  game_name: string
  status: string
  is_gm: boolean
  gm_uid: string
  actor_uid: string
  control_mode: 'human' | 'ai' | string
  revision: number
  run_id: string
  control_revision: number
  can_advance: boolean
  weather?: string
  progression: { mode: string; phase?: string; cycle?: number; day?: number }
  profile?: { id: string; title?: string; ui_sections: string[] } | null
  resources: Record<string, number>
  clocks: Record<string, number>
  actors: ProfileActor[]
  actions: Array<{ id: string; label?: string }>
  history: ProfileHistoryEvent[]
}

export interface GameplayResponse {
  ok?: boolean
  error?: string
  code?: string
  gameplay?: JsonRecord
  available_actions?: JsonRecord
  panels?: JsonRecord[]
  pending_decisions?: JsonRecord[]
  combat?: JsonRecord
  campaign?: JsonRecord
  encounter?: JsonRecord
  [key: string]: unknown
}

export const rulesetsApi = {
  // Game Profiles
  profileCatalog: () => api<{ profiles?: JsonRecord[] }>('/game-profiles'),
  createProfileGame: (body: JsonRecord) =>
    api<JsonRecord>('/game-profiles/create', { method: 'POST', body: JSON.stringify(body) }),
  profileView: (gameKey: string, actorUid?: string) => {
    const q = actorUid ? `?actor=${encodeURIComponent(actorUid)}` : ''
    return api<ProfileView>(`/games/${encodeURIComponent(gameKey)}/profile${q}`)
  },
  profileAction: (gameKey: string, body: JsonRecord) =>
    api<{ ok: boolean; view: ProfileView }>(`/games/${encodeURIComponent(gameKey)}/profile/actions`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Gameplay Provider Projections
  gameplayView: (gameKey: string) =>
    api<JsonRecord & { ok?: boolean; diagnostic?: string; code?: string }>(
      `/games/${encodeURIComponent(gameKey)}/gameplay-view`,
    ),
  gameplayAction: (gameKey: string, actionName: string, args: JsonRecord) =>
    api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(gameKey)}/gameplay-actions/${encodeURIComponent(actionName)}`,
      { method: 'POST', body: JSON.stringify(args) },
    ),

  // Authoritative Ruleset Intents & Decisions
  availableActions: (gameKey: string) =>
    api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/available-actions`),
  submitIntent: (gameKey: string, intent: JsonRecord) => {
    // Adventure commands accept an exact field set on the server; injecting
    // gestural entropy into them is rejected as an unexpected command field.
    const adventureCommand = String(intent.type || '').startsWith('adventure.')
    const gesture = intent.entropy === undefined && !adventureCommand ? sampleGestureEntropy() : null
    const body = gesture
      ? { ...intent, entropy: gesture.entropy, entropy_source: gesture.entropySource }
      : intent
    return api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/intents`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
  previewIntent: (gameKey: string, intent: JsonRecord) =>
    api<GameplayResponse>(`/games/${encodeURIComponent(gameKey)}/intents`, {
      method: 'POST',
      body: JSON.stringify({ ...intent, preview: true }),
    }),
  resolveDecision: (gameKey: string, decisionId: string, intent: JsonRecord) =>
    api<GameplayResponse>(
      `/games/${encodeURIComponent(gameKey)}/decisions/${encodeURIComponent(decisionId)}`,
      { method: 'POST', body: JSON.stringify(intent) },
    ),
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

  // Rest / Spells / Rituals / Advancement
  restOptions: (gameKey: string, userId: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/rest/options`),
  spellOptions: (gameKey: string, userId: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/spells`),
  submitRest: (gameKey: string, userId: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/rest`, {
      method: 'POST',
      body: JSON.stringify({ confirm_elapsed_time: true, ...body }),
    }),
  decideRest: (gameKey: string, approve: boolean, operationId: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/rest/decide`, {
      method: 'POST',
      body: JSON.stringify({ approve, operation_id: operationId }),
    }),
  ritualOptions: (gameKey: string, userId: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/ritual/options`),
  performRitual: (gameKey: string, userId: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/ritual`, {
      method: 'POST',
      body: JSON.stringify({ confirm_elapsed_time: true, ...body }),
    }),
  advancementPreview: (gameKey: string, userId: string, choices: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/advancement/preview`, {
      method: 'POST',
      body: JSON.stringify({ choices }),
    }),
  advancementApply: (gameKey: string, userId: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/advancement/apply`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  advancementControl: (gameKey: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/advancement/control`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Ruleset metadata & character builder
  ruleExperience: (ruleId: string, language = '') => {
    const q = language ? `?language=${encodeURIComponent(language)}` : ''
    return api<JsonRecord>(`/rules/${encodeURIComponent(ruleId)}/experience${q}`)
  },
  ruleBuilderChoices: (ruleId: string, draft: JsonRecord, language = '') => {
    const q = language ? `?language=${encodeURIComponent(language)}` : ''
    return api<JsonRecord>(`/rules/${encodeURIComponent(ruleId)}/builder/choices${q}`, {
      method: 'POST',
      body: JSON.stringify(draft),
    })
  },
}

export const playDeepApi = {
  // Check Reveal & Push Decision (5-step authoritative negotiation)
  revealCheck: (gameKey: string, checkId: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/checks/${encodeURIComponent(checkId)}/reveal`, {
      method: 'POST',
      body: '{}',
    }),
  pushDecision: (
    gameKey: string,
    checkId: string,
    operation: 'request' | 'offer' | 'reject' | 'confirm' | 'decline' | 'self',
    body: { run_id: string; round_number: number; expected_revision: number; reason?: string; consequence?: string },
  ) =>
    api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(gameKey)}/checks/${encodeURIComponent(checkId)}/push/${operation}`,
      { method: 'POST', body: JSON.stringify(body) },
    ),

  // Economy Payments
  createPayment: (gameKey: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/payments`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  resolvePayment: (gameKey: string, paymentId: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/payments/${encodeURIComponent(paymentId)}`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Adventure Projection
  adventure: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/adventure`),

  // Run Story & Finale / Carry-over
  runStory: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/run-story`),
  runStoryGenerate: async (gameKey: string, kind: 'plan' | 'finale', body: JsonRecord = {}) => {
    const res = await apiBlob(`/games/${encodeURIComponent(gameKey)}/run-story/generate/${kind}`, {
      method: 'POST',
      body: JSON.stringify({ token_consent: true, ...body }),
    })
    const text = await res.text()
    let lastResult: JsonRecord = { ok: true }
    for (const line of text.split('\n')) {
      const trimmed = line.trim()
      if (!trimmed) continue
      try {
        const parsed = JSON.parse(trimmed) as JsonRecord
        if (parsed.type === 'error') throw new Error(String(parsed.error || 'run_story_failed'))
        if (parsed.type === 'result') lastResult = parsed
      } catch (e) {
        if (e instanceof Error && e.message && !e.message.includes('JSON')) throw e
      }
    }
    return lastResult
  },
  runStoryAction: (
    gameKey: string,
    action: 'plan' | 'advance' | 'intermission' | 'prepare' | 'materials' | 'cancel' | 'commit' | 'carry',
    body: JsonRecord = {},
  ) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/run-story/${action}`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  runStoryAdventureDraft: (gameKey: string, body: JsonRecord = {}) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/run-story/adventure-draft`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  runStoryExport: (gameKey: string) =>
    apiBlob(`/games/${encodeURIComponent(gameKey)}/run-story/export`),

  // Resource Recovery
  recovery: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/recovery`),
  recoveryMutate: (
    gameKey: string,
    action: 'request' | 'approve' | 'reject' | 'claim' | 'reward' | 'luck',
    body: JsonRecord,
  ) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/recovery/${action}`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Check Modes Negotiation
  checkModes: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/check-modes`),
  checkModeSeat: (
    gameKey: string,
    userId: string,
    operation: 'request' | 'grant' | 'reject' | 'clear',
    body: JsonRecord = {},
  ) =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/check-modes/seats/${encodeURIComponent(userId)}/${operation}`,
      { method: 'POST', body: JSON.stringify(body) },
    ),

  // Story Speakers & Storyboard Illustrations
  storySpeakers: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/story-speakers`),
  mergeStorySpeakers: (gameKey: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/story-speakers/merge`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateSpeakerPortrait: (gameKey: string, speakerId: string, body: JsonRecord) =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/story-speakers/${encodeURIComponent(speakerId)}/portrait`,
      { method: 'PUT', body: JSON.stringify(body) },
    ),
  gameImages: (gameKey: string) =>
    api<{ images?: JsonRecord[]; items?: JsonRecord[] }>(`/games/${encodeURIComponent(gameKey)}/generated-images`),
  generateCurrentRoundImage: (gameKey: string, body: JsonRecord = {}) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/generated-images/current-round`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  storyboardDraft: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/generated-images/storyboard`),
  analyzeStoryboard: (gameKey: string, body: JsonRecord = {}) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/generated-images/storyboard/analyze`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // GM Room Controls, Health, Travel & Claims
  claimGm: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/claim-gm`, { method: 'POST', body: '{}' }),
  setMode: (gameKey: string, solo: boolean) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/mode`, {
      method: 'POST',
      body: JSON.stringify({ solo }),
    }),
  setPlayerAccess: (gameKey: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/player-access`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  setGmStyle: (gameKey: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/settings/gm-style`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  setRewardPolicy: (gameKey: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/settings/reward-policy`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  setAwayPolicy: (gameKey: string, body: JsonRecord) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/settings/away-control-policy`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  health: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/health`),
  healthAction: (gameKey: string, eventId: string, action: 'resolve' | 'ignore') =>
    api<JsonRecord>(
      `/games/${encodeURIComponent(gameKey)}/health/${encodeURIComponent(eventId)}/${action}`,
      { method: 'POST', body: '{}' },
    ),
  travelOptions: (gameKey: string) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/travel/options`),
  travelDecide: (gameKey: string, approve: boolean, body: JsonRecord = {}) =>
    api<JsonRecord>(`/games/${encodeURIComponent(gameKey)}/travel/decide`, {
      method: 'POST',
      body: JSON.stringify({ approve, ...body }),
    }),
}
