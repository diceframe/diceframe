import { api, apiBlob } from '../client'
import type { KpAdoptRulingResponse, KpNegotiateResponse, KpQuestionResponse } from '../kpNegotiation'
import type { CharacterCard, GameDetail, GameSummary, LogEntry, MemoryEntry, PlayerSeat, PrivateMessage, SceneImageRef } from '../types'

export interface PlayViewerQuery {
  user?: string
  share?: string
  delegate?: boolean
}
function withViewerQuery(path: string, query?: PlayViewerQuery): string {
  if (!query) return path
  const sp = new URLSearchParams()
  if (query.user) sp.set('user', query.user)
  if (query.share) sp.set('share', query.share)
  if (query.delegate) sp.set('delegate', '1')
  const qs = sp.toString()
  if (!qs) return path
  return `${path}${path.includes('?') ? '&' : '?'}${qs}`
}
export const gamesApi = {
  list: () => api<{ games: GameSummary[] }>('/games'),
  detail: (gameKey: string) => api<GameDetail>(`/games/${encodeURIComponent(gameKey)}`),
  characters: (gameKey: string) =>
    api<{ players?: PlayerSeat[]; companions?: Array<{ id?: string; name?: string }>; npcs?: Array<Record<string, unknown>>; rule_attrs?: Array<Record<string, unknown>>; rule_meta?: Record<string, unknown> }>(`/games/${encodeURIComponent(gameKey)}/characters`),
  characterCards: (gameKey: string) =>
    api<{ ok?: boolean; cards: CharacterCard[]; owner_scope?: string }>(`/games/${encodeURIComponent(gameKey)}/character-cards`),
  log: (gameKey: string, page?: number, perPage?: number) => {
    const q = new URLSearchParams()
    if (page !== undefined) q.set('page', String(page))
    if (perPage !== undefined) q.set('per_page', String(perPage))
    const qs = q.toString()
    return api<{ log?: LogEntry[]; total?: number; check_reveals?: Record<string, unknown>; dice_reveal_mode?: 'auto' | 'click' }>(
      `/games/${encodeURIComponent(gameKey)}/log${qs ? `?${qs}` : ''}`,
    )
  },
  map: (gameKey: string) => api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/map`),
  health: (gameKey: string, includeResolved = false) =>
    api<{ events?: Array<Record<string, unknown>> }>(
      `/games/${encodeURIComponent(gameKey)}/health${includeResolved ? '?include_resolved=true' : ''}`,
    ),
  setSceneImage: (gameKey: string, payload: { file_data?: string; file_name?: string; use_default?: boolean }) =>
    api<{ ok?: boolean; error?: string; scene_image?: SceneImageRef }>(`/games/${encodeURIComponent(gameKey)}/scene-image`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  create: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; game_key?: string; world_name?: string; generated_password?: string; error?: string; error_code?: string }>('/games/create', { method: 'POST', body: JSON.stringify(payload) }),
  createFromSeed: (payload: string | Record<string, unknown>) =>
    api<{ ok?: boolean; game_key?: string; world_name?: string; error?: string; error_code?: string }>('/games/create-from-seed', {
      method: 'POST',
      body: JSON.stringify(typeof payload === 'string' ? { seed_code: payload } : payload),
    }),
  importSave: (form: FormData) =>
    api<{ ok?: boolean; game_key?: string; player_access_closed?: boolean; error?: string }>('/games/import', { method: 'POST', body: form }),
  remove: (gameKey: string) => api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}`, { method: 'DELETE' }),
  batchDelete: (gameKeys: string[]) =>
    api<{ deleted?: string[]; failed?: Array<Record<string, unknown>> }>('/games/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ game_keys: gameKeys }),
    }),
  pause: (gameKey: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/gm-command`, { method: 'POST', body: JSON.stringify({ command: '/pause' }) }),
  resume: (gameKey: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/gm-command`, { method: 'POST', body: JSON.stringify({ command: '/resume' }) }),
  reset: (gameKey: string) => api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/reset`, { method: 'POST', body: '{}' }),
  restart: (gameKey: string) => api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/restart`, { method: 'POST', body: '{}' }),
  exportSave: (gameKey: string) => apiBlob(`/games/${encodeURIComponent(gameKey)}/export`),
  submitAction: (gameKey: string, payload: Record<string, unknown>, viewer?: PlayViewerQuery) =>
    api<Record<string, unknown>>(withViewerQuery(`/games/${encodeURIComponent(gameKey)}/action`, viewer), { method: 'POST', body: JSON.stringify(payload) }),
  askGm: (gameKey: string, question: string, options?: { userId?: string; visibility?: 'private' | 'party' }) =>
    api<KpQuestionResponse>(`/games/${encodeURIComponent(gameKey)}/kp-question`, {
      method: 'POST',
      body: JSON.stringify({
        question,
        ...(options?.userId ? { user_id: options.userId } : {}),
        ...(options?.visibility ? { visibility: options.visibility } : {}),
      }),
    }),
  negotiateGm: (gameKey: string, payload: Record<string, unknown>) =>
    api<KpNegotiateResponse>(`/games/${encodeURIComponent(gameKey)}/kp-negotiate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  adoptNegotiation: (gameKey: string, payload: Record<string, unknown>) =>
    api<KpAdoptRulingResponse>(`/games/${encodeURIComponent(gameKey)}/kp-negotiate/adopt`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  claimGm: (gameKey: string) =>
    api<{ ok?: boolean; gm_uid?: string }>(`/games/${encodeURIComponent(gameKey)}/claim-gm`, {
      method: 'POST',
      body: '{}',
    }),
  setMode: (gameKey: string, solo: boolean) =>
    api<{ ok?: boolean; solo_mode?: boolean; error?: string }>(`/games/${encodeURIComponent(gameKey)}/mode`, {
      method: 'POST',
      body: JSON.stringify({ solo }),
    }),
  setPlayerControl: (gameKey: string, userId: string, mode: 'human' | 'ai' | 'unclaimed') =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/players/${encodeURIComponent(userId)}/control`, {
      method: 'POST',
      body: JSON.stringify({ mode }),
    }),
  gmCommand: (gameKey: string, command: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/gm-command`, {
      method: 'POST',
      body: JSON.stringify({ command }),
    }),
  freeRoll: (
    gameKey: string,
    formula: string,
    reason = '',
    options?: {
      operation_id?: string
      run_id?: string
      user_id?: string
      visibility?: 'party' | 'private'
      include_in_ai_context?: boolean
      entropy?: string
      entropy_source?: string
    },
  ) => {
    const operation_id = options?.operation_id || `qr_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`
    return api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/roll-requests/quick`, {
      method: 'POST',
      body: JSON.stringify({
        operation_id,
        formula,
        label: reason,
        reason,
        visibility: options?.visibility || 'party',
        include_in_ai_context: options?.include_in_ai_context ?? true,
        ...(options?.run_id ? { run_id: options.run_id } : {}),
        ...(options?.user_id ? { user_id: options.user_id } : {}),
        ...(options?.entropy ? { entropy: options.entropy, entropy_source: options.entropy_source } : {}),
      }),
    })
  },
  rollRequests: (gameKey: string) =>
    api<{ requests?: Array<{ id: string; label?: string; formula?: string; skill?: string; reason?: string; purpose?: string; status?: string; visibility?: string; target?: number | null; check?: { skill?: string; ability?: string }; target_uids?: string[]; target_names?: Record<string, string>; results?: Record<string, { total: number; target?: number | null; verdict?: string }> }> }>(
      `/games/${encodeURIComponent(gameKey)}/roll-requests`,
    ),
  createRollRequest: (gameKey: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean; request?: Record<string, unknown> }>(`/games/${encodeURIComponent(gameKey)}/roll-requests`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  resolveRoll: (gameKey: string, requestId: string, payload?: { run_id?: string; target_uid?: string }) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/roll-requests/${encodeURIComponent(requestId)}/roll`, {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    }),
  cancelRoll: (gameKey: string, requestId: string, payload?: { run_id?: string }) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/roll-requests/${encodeURIComponent(requestId)}/cancel`, {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    }),
  checkLuck: (gameKey: string, checkId: string, spend: boolean) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/checks/${encodeURIComponent(checkId)}/luck`, {
      method: 'POST',
      body: JSON.stringify({ spend, accept: spend }),
    }),
  checkReveal: (gameKey: string, checkId: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/checks/${encodeURIComponent(checkId)}/reveal`, {
      method: 'POST',
      body: '{}',
    }),
  checkPush: (gameKey: string, checkId: string, op: 'request' | 'offer' | 'reject' | 'decline' | 'confirm' | 'self') =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/checks/${encodeURIComponent(checkId)}/push/${op}`, {
      method: 'POST',
      body: '{}',
    }),
  resolveDecision: (gameKey: string, decisionId: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/decisions/${encodeURIComponent(decisionId)}`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  rerollRound: (gameKey: string, round: number, guidance = '', tempOffset = 0) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/swipe/${round}`, {
      method: 'PUT',
      body: JSON.stringify({ guidance, temp_offset: tempOffset }),
    }),
  selectSwipe: (gameKey: string, round: number, swipeIndex: number) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/swipe/${round}`, {
      method: 'POST',
      body: JSON.stringify({ swipe_index: swipeIndex }),
    }),
  continueStory: (gameKey: string, round: number) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/rounds/${round}/continue`, {
      method: 'POST',
      body: '{}',
    }),
  editNarration: (gameKey: string, round: number, text: string) =>
    api<{ ok?: boolean; narration?: string }>(`/games/${encodeURIComponent(gameKey)}/rounds/${round}/narration`, {
      method: 'PATCH',
      body: JSON.stringify({ text }),
    }),
  pinMemory: (gameKey: string, text: string, round = 1) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/pins`, {
      method: 'POST',
      body: JSON.stringify({ text, round }),
    }),
  deletePin: (gameKey: string, pinId: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/pins`, {
      method: 'DELETE',
      body: JSON.stringify({ pin_id: pinId }),
    }),
  addFact: (gameKey: string, text: string, round = 1) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/facts`, {
      method: 'POST',
      body: JSON.stringify({ text, round }),
    }),
  directorGet: (gameKey: string) =>
    api<{ ok?: boolean; armed?: boolean; preset?: string; text?: string }>(`/games/${encodeURIComponent(gameKey)}/director`),
  directorSet: (gameKey: string, payload: { preset?: string; text?: string }) =>
    api<{ ok?: boolean; armed?: boolean; preset?: string; text?: string }>(`/games/${encodeURIComponent(gameKey)}/director`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  directorClear: (gameKey: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/director`, { method: 'DELETE' }),
  contextTrace: (gameKey: string) =>
    api<{ ok?: boolean; trace?: Record<string, unknown> | null }>(`/games/${encodeURIComponent(gameKey)}/context-trace`),
  partyBackstoryGet: (gameKey: string) =>
    api<{ ok?: boolean; backstory?: string; text?: string }>(`/games/${encodeURIComponent(gameKey)}/party-backstory`),
  partyBackstorySave: (gameKey: string, text: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/party-backstory`, {
      method: 'POST',
      body: JSON.stringify({ text, backstory: text }),
    }),
  advance: (gameKey: string, force = false) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/advance`, {
      method: 'POST',
      body: JSON.stringify(force ? { force: true } : {}),
    }),
  rollback: (gameKey: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/rollback`, { method: 'POST', body: '{}' }),
  storyRecap: (gameKey: string) =>
    api<{
      ok?: boolean
      recap?: string | { id?: string; text?: string; from_round?: number; to_round?: number } | null
      text?: string
    }>(`/games/${encodeURIComponent(gameKey)}/story-recap`, {
      method: 'POST',
      body: '{}',
    }),
  generateSceneImage: (gameKey: string, prompt = '') =>
    api<{ ok?: boolean; asset_id?: string }>(`/games/${encodeURIComponent(gameKey)}/generated-images`, {
      method: 'POST',
      body: JSON.stringify({
        purpose: 'scene',
        prompt: prompt.trim() || 'Atmospheric tabletop RPG scene illustration matching the current story setting',
        aspect_ratio: '16:9',
      }),
    }),
  generatedImages: (gameKey: string) =>
    api<{ images?: Array<{ asset_id: string; prompt?: string; round?: number; created_at?: string }> }>(
      `/games/${encodeURIComponent(gameKey)}/generated-images`,
    ),
  generateRoundImage: (gameKey: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/generated-images/current-round`, {
      method: 'POST',
      body: '{}',
    }),
  multiplayerStatus: (gameKey: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/multiplayer`),
  aiSeats: (gameKey: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/ai-seats`),
  updateAiSeatDefaults: (gameKey: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/ai-seats/defaults`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  updateAiSeat: (gameKey: string, userId: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/ai-seats/seats/${encodeURIComponent(userId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  retryAiSeat: (gameKey: string, userId: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/ai-seats/seats/${encodeURIComponent(userId)}/retry`, {
      method: 'POST',
      body: '{}',
    }),
  botBindToken: (gameKey: string, rotate = false) =>
    api<{ ok?: boolean; bind_token?: string; error?: string; error_code?: string }>(`/games/${encodeURIComponent(gameKey)}/bot-bind-token`, {
      method: 'POST',
      body: JSON.stringify({ rotate }),
    }),
  botBinding: (gameKey: string) =>
    api<{
      ok?: boolean
      state?: 'bound' | 'pending' | 'unbound'
      group_id?: string
      bound_at?: string
      adapter?: { id?: string; name?: string; installed?: boolean; running?: boolean; ready?: boolean }
      error?: string
      error_code?: string
    }>(`/games/${encodeURIComponent(gameKey)}/bot-binding`),
  setPlayerAway: (gameKey: string, userId: string, away: boolean) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/players/${encodeURIComponent(userId)}/away`, {
      method: 'POST',
      body: JSON.stringify({ away }),
    }),
  createSeatToken: (gameKey: string, userId: string, options?: { rotate?: boolean; check?: string }) =>
    api<{ ok?: boolean; user_id?: string; token?: string; seat_token?: string; reused?: boolean; url?: string; error?: string; error_code?: string }>(
      `/games/${encodeURIComponent(gameKey)}/players/${encodeURIComponent(userId)}/seat-token`,
      {
        method: 'POST',
        body: JSON.stringify({
          ...(options?.rotate !== undefined ? { rotate: options.rotate } : {}),
          ...(options?.check ? { check: options.check } : {}),
        }),
      },
    ),
  updateCharacter: (gameKey: string, userId: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  updateCharacterProfile: (gameKey: string, userId: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/profile`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  gmAdjustCharacter: (gameKey: string, userId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean; character?: Record<string, unknown>; adjusted?: Record<string, unknown>; error?: string }>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/gm-adjust`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),
  deleteCharacter: (gameKey: string, userId: string) =>
    api<{ ok?: boolean; error?: string; error_code?: string }>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}`,
      { method: 'DELETE' },
    ),
  proposeSheetChange: (gameKey: string, userId: string, changes: Record<string, unknown>, reason = '') =>
    api<{ ok?: boolean; proposal?: Record<string, unknown>; error?: string }>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/sheet-proposals`,
      { method: 'POST', body: JSON.stringify({ changes, reason }) },
    ),
  updateNpcPortrait: (gameKey: string, npcId: string, portrait: unknown) =>
    api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(gameKey)}/npc/${encodeURIComponent(npcId)}/portrait`,
      { method: 'PUT', body: JSON.stringify({ portrait }) },
    ),
  updateNpcVoice: (gameKey: string, npcId: string, voiceProfile: string | null) =>
    api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(gameKey)}/npc/${encodeURIComponent(npcId)}/voice`,
      { method: 'PUT', body: JSON.stringify({ voice_profile: voiceProfile || null }) },
    ),
  advancementPreview: (gameKey: string, userId: string, choices: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/advancement/preview`, {
      method: 'POST',
      body: JSON.stringify({ choices }),
    }),
  advancementApply: (gameKey: string, userId: string, payload: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/advancement/apply`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  sheetProposals: (gameKey: string) =>
    api<{ proposals?: Array<Record<string, unknown>> }>(`/games/${encodeURIComponent(gameKey)}/sheet-proposals`),
  resolveSheetProposal: (gameKey: string, proposalId: string, approved: boolean) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/sheet-proposals/${encodeURIComponent(proposalId)}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ approved, decision: approved ? 'approve' : 'reject' }),
    }),
  travelOptions: (gameKey: string) =>
    api<{ options?: Array<Record<string, unknown>> }>(`/games/${encodeURIComponent(gameKey)}/travel/options`),
  travelRequest: (gameKey: string, destination: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/travel/request`, {
      method: 'POST',
      body: JSON.stringify({ destination, target: destination }),
    }),
  temporaryEncounter: (gameKey: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/ruleset/temporary-encounter`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  memories: (gameKey: string, params?: { keyword?: string; q?: string; limit?: number; offset?: number }) => {
    const sp = new URLSearchParams()
    const kw = params?.keyword ?? params?.q
    if (kw) sp.set('keyword', kw)
    if (params?.limit !== undefined) sp.set('limit', String(params.limit))
    if (params?.offset !== undefined) sp.set('offset', String(params.offset))
    const qs = sp.toString()
    return api<{ memories?: MemoryEntry[]; entries?: MemoryEntry[]; total?: number }>(
      `/games/${encodeURIComponent(gameKey)}/memories${qs ? `?${qs}` : ''}`,
    )
  },
  updateMemory: (gameKey: string, entryId: string, payload: { entity?: string; relation?: string; value?: string; confidence?: number }) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/memories/${encodeURIComponent(entryId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteMemory: (gameKey: string, entryId: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/memories/${encodeURIComponent(entryId)}`, { method: 'DELETE' }),
  verifyRoomPassword: (gameKey: string, password: string) =>
    api<{ ok?: boolean; room_token?: string; error?: string }>(`/games/${encodeURIComponent(gameKey)}/verify-room-password`, {
      method: 'POST',
      body: JSON.stringify({ password }),
    }),
  claimSeatToken: (gameKey: string, token: string) =>
    api<{ ok?: boolean; user_id?: string; seat_token?: string; error?: string }>(`/games/${encodeURIComponent(gameKey)}/players`, {
      method: 'POST',
      headers: { 'X-Seat-Token': token },
      body: JSON.stringify({ join_as_new: false }),
    }),
  joinAsPlayer: (gameKey: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean; user_id?: string; seat_token?: string; error?: string }>(`/games/${encodeURIComponent(gameKey)}/players`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  speech: (gameKey: string, text: string, opts?: { voice?: string; language?: string; speed?: number }) =>
    apiBlob(`/games/${encodeURIComponent(gameKey)}/speech`, {
      method: 'POST',
      body: JSON.stringify({
        text,
        ...(opts?.voice ? { voice: opts.voice } : {}),
        ...(opts?.language ? { language: opts.language } : {}),
        ...(opts?.speed !== undefined ? { speed: opts.speed } : {}),
      }),
    }),
  tableSpeech: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ ok?: boolean; utterances?: Array<{ id?: string; actor_uid?: string; actor_name?: string; text?: string; mode?: string; audience?: string; round?: number; created_at?: string }>; cursor?: number }>(
      withViewerQuery(`/games/${encodeURIComponent(gameKey)}/speech`, viewer),
    ),
  tableTalk: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ ok?: boolean; exchanges?: Array<{ id?: string; actor_uid?: string; actor_name?: string; question?: string; answer?: string; created_at?: string }> }>(
      withViewerQuery(`/games/${encodeURIComponent(gameKey)}/table-talk`, viewer),
    ),
  say: (gameKey: string, text: string, options?: { mode?: 'in_character' | 'out_of_character'; audience?: string; userId?: string }, viewer?: PlayViewerQuery) =>
    api<{ ok?: boolean; utterance?: { id?: string; actor_uid?: string; actor_name?: string; text?: string; mode?: string; audience?: string; round?: number; created_at?: string } }>(
      withViewerQuery(`/games/${encodeURIComponent(gameKey)}/say`, viewer),
      { method: 'POST', body: JSON.stringify({ text, ...(options?.mode ? { mode: options.mode } : {}), ...(options?.audience ? { audience: options.audience } : {}), ...(options?.userId ? { user_id: options.userId } : {}) }) },
    ),
  privateLog: (gameKey: string) =>
    api<{ messages?: PrivateMessage[]; private_log?: PrivateMessage[]; entries?: PrivateMessage[] }>(
      `/games/${encodeURIComponent(gameKey)}/private-log`,
    ),
  privateMessage: (gameKey: string, payload: { user_id?: string; target_user_id?: string; text: string }) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/private-message`, {
      method: 'POST',
      body: JSON.stringify({
        user_id: payload.user_id || payload.target_user_id || '',
        text: payload.text,
      }),
    }),
  availableActions: (gameKey: string) =>
    api<{ actions?: Array<{ id?: string; label?: string; kind?: string; description?: string }>; combat?: Record<string, unknown> }>(
      `/games/${encodeURIComponent(gameKey)}/available-actions`,
    ),
  combatAction: (gameKey: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/combat/action`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  combatAdvance: (gameKey: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/combat/scheduler/advance`, {
      method: 'POST',
      body: '{}',
    }),
  characterSpells: (gameKey: string, userId: string) =>
    api<Record<string, unknown>>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/spells`,
    ),
  restOptions: (gameKey: string, userId: string) =>
    api<Record<string, unknown>>(
      `/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/rest/options`,
    ),
  requestRest: (gameKey: string, userId: string, kind: 'short' | 'long', expectedRevision = 0) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/rest`, {
      method: 'POST',
      body: JSON.stringify({
        rest: kind,
        kind,
        rest_type: kind,
        expected_revision: expectedRevision,
        operation_id: `rest_${Date.now().toString(36)}`,
        confirm_elapsed_time: true,
      }),
    }),
  preferencesGet: (gameKey: string) =>
    api<{ ok?: boolean; preferences?: Record<string, unknown>; defaults?: Record<string, unknown>; push_supported?: boolean; can_save_defaults?: boolean }>(`/games/${encodeURIComponent(gameKey)}/preferences`),
  preferencesSave: (gameKey: string, patch: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/preferences`, { method: 'POST', body: JSON.stringify({ preferences: patch }) }),
  preferencesApplyDefaults: (gameKey: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/preferences`, { method: 'POST', body: JSON.stringify({ apply_defaults: true }) }),
  removePlayer: (gameKey: string, userId: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}`, { method: 'DELETE' }),
  playerContext: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ preview?: boolean; delegate?: boolean; user_id?: string }>(withViewerQuery(`/games/${encodeURIComponent(gameKey)}/player-context`, viewer)),
  gameLorebooks: (gameKey: string) =>
    api<{ ok?: boolean; error?: string; game_key: string; world_id: string; world_name: string; mode: 'auto' | 'explicit'; max_books: number; books: Array<{ id: string; name: string; enabled: boolean; entry_count: number; selected: boolean; locked?: boolean }> }>(`/games/${encodeURIComponent(gameKey)}/lorebooks`),
  setRoomPassword: (gameKey: string, password: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/room-password`, { method: 'POST', body: JSON.stringify({ password }) }),
}
