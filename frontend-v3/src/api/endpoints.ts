import { api, apiBlob, setAccessToken } from './client'
import type { AppConfig, CharacterCard, GameDetail, GameSummary, LogEntry, LoreEntry, LorebookCard, MarketplaceItem, MemoryEntry, MirrorSource, PlayerSeat, PluginInfo, PrivateMessage, RuleSummary, SceneImageRef, TacticalSceneProjection, WorldSummary } from './types'

export const assistantApi = {
  chat: (messages: Array<{ role: string; content: string }>, gameKey = '') =>
    api<{ ok?: boolean; reply?: string; content?: string; text?: string }>('/assistant/chat', {
      method: 'POST',
      body: JSON.stringify({ messages, game_key: gameKey || undefined }),
    }),
  capabilities: () => api<Record<string, unknown>>('/assistant/agent/capabilities'),
  plan: (goal: string, gameKey = '') =>
    api<Record<string, unknown>>('/assistant/agent/plan', {
      method: 'POST',
      body: JSON.stringify({ goal, prompt: goal, game_key: gameKey || undefined }),
    }),
}

export const gamesApi = {
  list: () => api<{ games: GameSummary[] }>('/games'),
  detail: (gameKey: string) => api<GameDetail>(`/games/${encodeURIComponent(gameKey)}`),
  characters: (gameKey: string) =>
    api<{ players?: PlayerSeat[]; npcs?: Array<Record<string, unknown>> }>(`/games/${encodeURIComponent(gameKey)}/characters`),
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
    api<{ ok?: boolean; game_key?: string; error?: string }>('/games/create', { method: 'POST', body: JSON.stringify(payload) }),
  createFromSeed: (seedCode: string) =>
    api<{ ok?: boolean; game_key?: string; error?: string }>('/games/create-from-seed', { method: 'POST', body: JSON.stringify({ seed_code: seedCode }) }),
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
  submitAction: (gameKey: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/action`, { method: 'POST', body: JSON.stringify(payload) }),
  askGm: (gameKey: string, question: string, userId?: string) =>
    api<{ answer?: string; reply?: string; text?: string; negotiation?: Record<string, unknown>; can_negotiate?: boolean }>(`/games/${encodeURIComponent(gameKey)}/kp-question`, {
      method: 'POST',
      body: JSON.stringify({ question, ...(userId ? { user_id: userId } : {}) }),
    }),
  negotiateGm: (gameKey: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/kp-negotiate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  adoptNegotiation: (gameKey: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/kp-negotiate/adopt`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  claimGm: (gameKey: string) =>
    api<{ ok?: boolean; gm_uid?: string }>(`/games/${encodeURIComponent(gameKey)}/claim-gm`, {
      method: 'POST',
      body: '{}',
    }),
  setMode: (gameKey: string, solo: boolean) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/mode`, {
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
    api<{ requests?: Array<{ id: string; label?: string; formula?: string; skill?: string; reason?: string; status?: string }> }>(
      `/games/${encodeURIComponent(gameKey)}/roll-requests`,
    ),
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
  checkPush: (gameKey: string, checkId: string, op: 'request' | 'offer' | 'reject' | 'decline' | 'confirm') =>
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
  advance: (gameKey: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/advance`, { method: 'POST', body: '{}' }),
  rollback: (gameKey: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/rollback`, { method: 'POST', body: '{}' }),
  storyRecap: (gameKey: string) =>
    api<{ ok?: boolean; recap?: string; text?: string }>(`/games/${encodeURIComponent(gameKey)}/story-recap`, {
      method: 'POST',
      body: '{}',
    }),
  generateSceneImage: (gameKey: string) =>
    api<{ ok?: boolean; asset_id?: string }>(`/games/${encodeURIComponent(gameKey)}/scene-image`, {
      method: 'POST',
      body: '{}',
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
  updateAiSeat: (gameKey: string, userId: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/ai-seats/seats/${encodeURIComponent(userId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  setPlayerAway: (gameKey: string, userId: string, away: boolean) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/players/${encodeURIComponent(userId)}/away`, {
      method: 'POST',
      body: JSON.stringify({ away }),
    }),
  createSeatToken: (gameKey: string, userId: string) =>
    api<{ token?: string; seat_token?: string; url?: string }>(
      `/games/${encodeURIComponent(gameKey)}/players/${encodeURIComponent(userId)}/seat-token`,
      { method: 'POST', body: '{}' },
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
  advancementPreview: (gameKey: string, userId: string, choices: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/advancement/preview`, {
      method: 'POST',
      body: JSON.stringify({ choices }),
    }),
  advancementApply: (gameKey: string, userId: string, choices: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/character/${encodeURIComponent(userId)}/advancement/apply`, {
      method: 'POST',
      body: JSON.stringify({ choices }),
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
  speech: (gameKey: string, text: string) =>
    apiBlob(`/games/${encodeURIComponent(gameKey)}/speech`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),
  tableSpeech: (gameKey: string) =>
    api<{ lines?: Array<{ id?: string; speaker?: string; speaker_name?: string; user_id?: string; text?: string; at?: string; created_at?: string }>; entries?: Array<{ id?: string; speaker?: string; text?: string; at?: string }> }>(
      `/games/${encodeURIComponent(gameKey)}/speech`,
    ),
  tableTalk: (gameKey: string) =>
    api<{ exchanges?: Array<{ id?: string; speaker?: string; user_id?: string; text?: string; reply?: string; at?: string }>; messages?: Array<{ id?: string; speaker?: string; text?: string; at?: string }> }>(
      `/games/${encodeURIComponent(gameKey)}/table-talk`,
    ),
  say: (gameKey: string, text: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/say`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),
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
    api<{ ok?: boolean; preferences?: Record<string, unknown>; defaults?: Record<string, unknown>; push_supported?: boolean }>(`/games/${encodeURIComponent(gameKey)}/preferences`),
  preferencesSave: (gameKey: string, patch: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/preferences`, {
      method: 'POST',
      body: JSON.stringify({ preferences: patch }),
    }),
  setRoomPassword: (gameKey: string, password: string) =>
    api<{ ok?: boolean }>(`/games/${encodeURIComponent(gameKey)}/room-password`, {
      method: 'POST',
      body: JSON.stringify({ password }),
    }),
}

export const generationApi = {
  generateWorld: (prompt: string, language = 'zh-CN') =>
    api<{ ok?: boolean; world_name?: string; world_description?: string; opening_prompt?: string; world?: Record<string, unknown> }>(
      '/generate-world',
      { method: 'POST', body: JSON.stringify({ prompt, language }) },
    ),
  generateRule: (prompt: string, language = 'zh-CN') =>
    api<{ ok?: boolean; rule?: Record<string, unknown>; rule_id?: string }>('/generate-rule', {
      method: 'POST',
      body: JSON.stringify({ prompt, language }),
    }),
  generateCharacter: (prompt: string, ruleId = '') =>
    api<{ ok?: boolean; character?: Record<string, unknown>; character_name?: string }>('/generate-character', {
      method: 'POST',
      body: JSON.stringify({ prompt, rule_id: ruleId }),
    }),
  generateText: (prompt: string, systemHint = '', language = 'zh-CN') =>
    api<{ ok?: boolean; text?: string; content?: string }>('/generate-text', {
      method: 'POST',
      body: JSON.stringify({ prompt, system_hint: systemHint, language }),
    }),
  generateImage: (prompt: string, size = 'square') =>
    api<{ ok?: boolean; asset_id?: string; url?: string; image_url?: string }>('/generated-images', {
      method: 'POST',
      body: JSON.stringify({ prompt, size, kind: 'portrait' }),
    }),
}

export const configApi = {
  get: () => api<AppConfig>('/config'),
  save: (patch: Record<string, unknown>) =>
    api<{ ok?: boolean; config?: AppConfig; error?: string }>('/config', { method: 'POST', body: JSON.stringify(patch) }),
  test: (kind: 'model' | 'embedding' | 'proxy', payload?: Record<string, unknown>) => {
    const path = kind === 'proxy' ? '/test-proxy' : kind === 'embedding' ? '/test-embedding' : '/test-connection'
    return api<{ ok: boolean; message?: string; error?: string; latency_ms?: number }>(path, {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    })
  },
  testProvider: (payload: Record<string, unknown>) =>
    api<{ ok: boolean; message?: string; error?: string; latency_ms?: number }>('/test-connection', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  fetchProviderModels: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; models?: string[]; error?: string }>('/config/providers/models', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateAccessPassword: async (password: string) => {
    const res = await api<{ ok?: boolean }>('/config', { method: 'POST', body: JSON.stringify({ access_token: password }) })
    setAccessToken(password)
    return res
  },
  loginHistory: () => api<{ entries: Array<{ at: string; ip: string; success: boolean }> }>('/login-history'),
  botToken: (action: 'reveal' | 'regenerate') =>
    api<{ token: string }>('/config/bot-token', { method: 'POST', body: JSON.stringify({ action }) }),
  clearProxy: () => api<{ ok?: boolean }>('/config', { method: 'POST', body: JSON.stringify({ proxy_enabled: false, proxy_url: '' }) }),
  embeddingModels: () => api<{ models?: Array<Record<string, unknown>> }>('/embedding/models'),
  installEmbedding: (modelId: string) =>
    api<Record<string, unknown>>(`/embedding/models/${encodeURIComponent(modelId)}/install`, { method: 'POST', body: '{}' }),
  activateEmbedding: (modelId: string) =>
    api<Record<string, unknown>>(`/embedding/models/${encodeURIComponent(modelId)}/activate`, { method: 'POST', body: '{}' }),
  uninstallEmbedding: (modelId: string, expectedRevision?: number) =>
    api<Record<string, unknown>>(`/embedding/models/${encodeURIComponent(modelId)}`, {
      method: 'DELETE',
      body: JSON.stringify(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}),
    }),
  refreshEmbeddingCatalog: () => api<Record<string, unknown>>('/embedding/catalog/refresh', { method: 'POST', body: '{}' }),
  rebuildEmbedding: () => api<Record<string, unknown>>('/embedding/rebuild', { method: 'POST', body: '{}' }),
  ttsVoices: () => api<{ voices?: Array<Record<string, unknown>> }>('/tts/voices'),
  refreshTtsVoices: () => api<{ voices?: Array<Record<string, unknown>> }>('/tts/voices/refresh', { method: 'POST', body: '{}' }),
  ttsPreview: (voice: string) => apiBlob('/tts/preview', { method: 'POST', body: JSON.stringify({ voice }) }),
  ttsTest: (payload: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>('/tts/test', { method: 'POST', body: JSON.stringify(payload) }),
  ttsLocalStatus: () => api<{ ok?: boolean; model?: Record<string, unknown>; runtime?: Record<string, unknown> }>('/tts/local/status'),
  ttsLocalInstallRuntime: () => api<Record<string, unknown>>('/tts/local/runtime/install', { method: 'POST', body: '{}' }),
  ttsLocalInstallModel: () => api<Record<string, unknown>>('/tts/local/install', { method: 'POST', body: '{}' }),
  ttsLocalInstallArchive: (form: FormData) => api<Record<string, unknown>>('/tts/local/install-archive', { method: 'POST', body: form }),
  ttsLocalUninstallModel: () => api<Record<string, unknown>>('/tts/local/model', { method: 'DELETE' }),
  optimizeImagePrompt: (prompt: string) =>
    api<{ ok?: boolean; prompt?: string; optimized_prompt?: string }>('/image-prompts/optimize', {
      method: 'POST',
      body: JSON.stringify({ prompt }),
    }),
  hubPreferences: () => api<Record<string, unknown>>('/hub/preferences'),
  updateHubPreferences: (patch: Record<string, unknown>) =>
    api<Record<string, unknown>>('/hub/preferences', { method: 'PATCH', body: JSON.stringify(patch) }),
  resetHubIdentity: () => api<{ ok?: boolean }>('/hub/identity', { method: 'DELETE' }),
  ttsProfiles: () => api<{ profiles?: Array<Record<string, unknown>> }>('/tts/profiles'),
  createTtsProfile: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; profile?: Record<string, unknown> }>('/tts/profiles', { method: 'POST', body: JSON.stringify(payload) }),
  deleteTtsProfile: (profileId: string) =>
    api<{ ok?: boolean }>(`/tts/profiles/${encodeURIComponent(profileId)}`, { method: 'DELETE' }),
  asrTest: (audioBlob?: Blob, lang = '') => {
    const path = lang ? `/asr/test?lang=${encodeURIComponent(lang)}` : '/asr/test'
    if (audioBlob) {
      return api<{ ok?: boolean; text?: string; message?: string; error?: string }>(path, {
        method: 'POST',
        headers: { 'Content-Type': audioBlob.type || 'audio/webm' },
        body: audioBlob,
      })
    }
    return api<{ ok?: boolean; text?: string; message?: string; error?: string }>(path, { method: 'POST', body: '{}' })
  },
}

export const systemApi = {
  updateCheck: (force = false) => api<Record<string, unknown>>(`/system/update-check${force ? '?force=1' : ''}`),
  updateStatus: () => api<Record<string, unknown>>('/system/update/status'),
  updateDownload: (kind = 'source') => api<Record<string, unknown>>(`/system/update/download?kind=${encodeURIComponent(kind)}`, { method: 'POST', body: '{}' }),
  updateApply: () => api<Record<string, unknown>>('/system/update/apply', { method: 'POST', body: '{}' }),
  updateRollback: () => api<Record<string, unknown>>('/system/update/rollback', { method: 'POST', body: '{}' }),
  updateHealth: () => api<Record<string, unknown>>('/system/update/health'),
  uiBundleStatus: () => api<Record<string, unknown>>('/system/ui-bundle/status'),
  uiBundleCheck: () => api<Record<string, unknown>>('/system/ui-bundle/check'),
  uiBundleDownload: (onConflict: 'prompt' | 'backup_and_replace' = 'prompt') => api<Record<string, unknown>>('/system/ui-bundle/download', { method: 'POST', body: JSON.stringify({ on_conflict: onConflict }) }),
  uiBundleApplyStaged: (onConflict: 'backup_and_replace' | 'force' = 'backup_and_replace') => api<Record<string, unknown>>('/system/ui-bundle/apply-staged', { method: 'POST', body: JSON.stringify({ on_conflict: onConflict }) }),
  uiBundleInstall: (form: FormData) => api<Record<string, unknown>>('/system/ui-bundle/install', { method: 'POST', body: form }),
  uiBundleActivate: (bundleId: string, onConflict: 'prompt' | 'backup_and_replace' | 'force' = 'prompt') => api<Record<string, unknown>>('/system/ui-bundle/activate', { method: 'POST', body: JSON.stringify({ bundle_id: bundleId, on_conflict: onConflict }) }),
  uiBundleRollback: () => api<Record<string, unknown>>('/system/ui-bundle/rollback', { method: 'POST', body: '{}' }),
  runtimeLogs: () => api<{ ok: boolean; retention_days: number; file_count: number; total_bytes: number }>('/system/runtime-logs'),
  clearRuntimeLogs: () => api<{ ok: boolean; cleared_bytes?: number }>('/system/runtime-logs/clear', { method: 'POST', body: '{}' }),
  exportRuntimeLogs: () => apiBlob('/system/runtime-logs/export'),
  restart: () => api<{ ok?: boolean; boot_id?: string }>('/system/restart', { method: 'POST', body: '{}' }),
  securityStatus: () => api<Record<string, unknown>>('/system/security/transport'),
  securityAction: (action: 'prepare' | 'activate' | 'disable', payload: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/system/security/transport/${action}`, {
      method: 'POST',
      body: JSON.stringify(action === 'prepare' && !payload.mode ? { mode: 'self_signed', ...payload } : payload),
    }),
  regenerateSelfSigned: () =>
    api<Record<string, unknown>>('/system/security/certificates/self-signed/regenerate', { method: 'POST', body: '{}' }),
  networkAddresses: () =>
    api<{ addresses?: Array<{ url: string; label?: string; kind?: string }> }>('/system/network'),
  createPairing: () => api<{ code?: string; url?: string; expires_at?: string; expires_in?: number }>('/pairing', { method: 'POST', body: '{}' }),
  devices: () => api<{ devices?: Array<Record<string, unknown>> }>('/devices'),
  revokeDevice: (deviceId: string) => api<{ ok?: boolean }>(`/devices/${encodeURIComponent(deviceId)}`, { method: 'DELETE' }),
  revokeAllDevices: () => api<{ ok?: boolean }>('/devices/revoke-all', { method: 'POST', body: '{}' }),
  tunnelStatus: () => api<Record<string, unknown>>('/system/tunnel'),
  tunnelPublish: () => api<Record<string, unknown>>('/bot/tunnel/publish', { method: 'POST', body: '{}' }),
  tunnelRelease: () => api<Record<string, unknown>>('/bot/tunnel/release', { method: 'POST', body: '{}' }),
  honorsState: () => api<Record<string, unknown>>('/honors'),
  honorsActivate: (token: string) =>
    api<Record<string, unknown>>('/honors/activate', { method: 'POST', body: JSON.stringify({ token }) }),
  honorsFeatured: (badgeId: string) => api<Record<string, unknown>>('/honors/featured', { method: 'POST', body: JSON.stringify({ badge_id: badgeId }) }),
  honorsClear: () => api<Record<string, unknown>>('/honors', { method: 'DELETE' }),
  honorsWall: (params?: { page?: number; limit?: number; badge?: string; q?: string; refresh?: boolean }) => {
    const sp = new URLSearchParams()
    if (params?.page) sp.set('page', String(params.page))
    if (params?.limit) sp.set('limit', String(params.limit))
    if (params?.badge) sp.set('badge', params.badge)
    if (params?.q) sp.set('q', params.q)
    if (params?.refresh) sp.set('refresh', '1')
    const qs = sp.toString()
    return api<Record<string, unknown>>(`/honors/wall${qs ? `?${qs}` : ''}`)
  },
  announcements: (lang = '') =>
    api<{ content?: string; hash?: string; fetched?: boolean; stale?: boolean }>(
      lang ? `/announcements?lang=${encodeURIComponent(lang)}` : '/announcements',
    ),
  legal: (doc: 'terms' | 'privacy') => api<{ title?: string; content?: string; markdown?: string }>(`/legal/${doc}`),
}

export const pluginsApi = {
  list: () => api<{ plugins: PluginInfo[] }>('/plugins'),
  detail: (id: string) => api<Record<string, unknown>>(`/plugins/${encodeURIComponent(id)}`),
  docs: (id: string) => api<{ docs?: string; markdown?: string; content?: string }>(`/plugins/${encodeURIComponent(id)}/docs`),
  updateConfig: (id: string, config: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(id)}/config`, { method: 'PUT', body: JSON.stringify(config) }),
  updatePlugin: (id: string) => api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(id)}/update`, { method: 'POST', body: '{}' }),
  tools: () => api<{ tools?: Array<Record<string, unknown>> }>('/plugins/tools'),
  uiExtensions: () => api<{ extensions?: Array<Record<string, unknown>>; views?: Array<Record<string, unknown>>; diagnostics?: Array<Record<string, unknown>> }>('/plugins/ui'),
  restartPlugin: (id: string) => api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(id)}/restart`, { method: 'POST', body: '{}' }),
  clearCardCache: (id: string) => api<{ ok?: boolean; cleared?: number }>(`/plugins/${encodeURIComponent(id)}/card-cache/clear`, { method: 'POST', body: '{}' }),
  importAllContent: (payload: Record<string, unknown>) =>
    api<Record<string, unknown>>('/plugins/content/import-all', { method: 'POST', body: JSON.stringify(payload) }),
  runTool: (pluginId: string, toolName: string, args: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/plugins/tools/${encodeURIComponent(pluginId)}/${encodeURIComponent(toolName)}`, {
      method: 'POST',
      body: JSON.stringify({ arguments: args, context: {} }),
    }),
  content: () => api<{ items?: Array<Record<string, unknown>> }>('/plugins/content'),
  importContent: (payload: Record<string, unknown>) =>
    api<Record<string, unknown>>('/plugins/content/import', { method: 'POST', body: JSON.stringify(payload) }),
  marketplace: () =>
    api<{ items?: MarketplaceItem[]; plugins?: MarketplaceItem[]; source?: { mirror_name?: string; elapsed_ms?: number } }>('/plugins/marketplace'),
  toggleRunning: (id: string, running: boolean) =>
    api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(id)}/${running ? 'start' : 'stop'}`, { method: 'POST', body: '{}' }),
  installMarket: (id: string, overwrite = false) =>
    api<{ ok?: boolean; error?: string }>('/plugins/marketplace/install', { method: 'POST', body: JSON.stringify({ plugin_id: id, overwrite }) }),
  installLocal: (form: FormData) =>
    api<{ ok?: boolean; error?: string }>('/plugins/install', { method: 'POST', body: form }),
  hubDetail: (id: string) => api<Record<string, unknown>>(`/hub/plugins/${encodeURIComponent(id)}`),
  hubReadme: (id: string) => api<{ readme?: string; content?: string }>(`/hub/plugins/${encodeURIComponent(id)}/readme`),
  ratePlugin: (id: string, stars: number, tags: string[] = []) =>
    api<{ ok?: boolean }>(`/hub/plugins/${encodeURIComponent(id)}/rating`, { method: 'PUT', body: JSON.stringify({ stars, tags }) }),
  likePlugin: (id: string) =>
    api<{ ok?: boolean; liked?: boolean }>(`/hub/plugins/${encodeURIComponent(id)}/like`, { method: 'PUT', body: '{}' }),
  themes: () => api<{ themes?: Array<Record<string, unknown>> }>('/plugins/themes'),
  uninstall: (id: string) =>
    api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  rescan: () => api<{ ok?: boolean }>('/plugins/rescan', { method: 'POST', body: '{}' }),
  mirrors: () => api<{ mirrors: MirrorSource[] }>('/plugins/mirrors'),
  addMirror: (payload: { id?: string; name: string; raw_prefix?: string; clone_prefix?: string; url?: string; priority?: number; enabled?: boolean }) =>
    api<{ ok?: boolean; mirrors?: MirrorSource[] }>('/plugins/mirrors', { method: 'POST', body: JSON.stringify(payload) }),
  updateMirror: (id: string, payload: Partial<MirrorSource>) =>
    api<{ ok?: boolean; mirrors?: MirrorSource[] }>(`/plugins/mirrors/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  removeMirror: (id: string) =>
    api<{ ok?: boolean }>(`/plugins/mirrors/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  testMirrors: () => api<{ results?: Record<string, unknown> }>('/plugins/mirrors/test', { method: 'POST', body: '{}' }),
}

export const charactersApi = {
  listCards: () => api<{ cards: CharacterCard[] }>('/character-cards'),
  createCard: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; card?: CharacterCard }>('/character-cards', { method: 'POST', body: JSON.stringify(payload) }),
  updateCard: (id: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/character-cards/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  updateCardProfile: (id: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/character-cards/${encodeURIComponent(id)}/profile`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteCard: (id: string) => api<{ ok?: boolean }>(`/character-cards/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  importCards: (payload: FormData | Record<string, unknown>) =>
    api<{ ok?: boolean; imported?: number; cards?: CharacterCard[] }>('/character-cards/import', {
      method: 'POST',
      body: payload instanceof FormData ? payload : JSON.stringify(payload),
    }),
  issuePassport: (label: string) =>
    api<{ ok?: boolean; token?: string; passport?: Record<string, unknown> }>('/player-passports', {
      method: 'POST',
      body: JSON.stringify({ label }),
    }),
  verifyPassport: (token: string) =>
    api<{ ok?: boolean; passport?: Record<string, unknown> }>('/player-passports/me', {
      headers: { 'X-Player-Passport': token },
    }),
  exportCards: (cardIds: string[]) => apiBlob('/character-cards/export', { method: 'POST', body: JSON.stringify({ card_ids: cardIds }) }),
  builderChoices: (ruleId: string, draft: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/rules/${encodeURIComponent(ruleId)}/builder/choices`, { method: 'POST', body: JSON.stringify(draft) }),
  builderRollAbilities: (ruleId: string) =>
    api<{ ok?: boolean; values?: number[]; total_sum?: number }>(`/rules/${encodeURIComponent(ruleId)}/builder/roll-abilities`, { method: 'POST', body: '{}' }),
  builderFinalize: (ruleId: string, draft: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/rules/${encodeURIComponent(ruleId)}/builder/finalize`, { method: 'POST', body: JSON.stringify(draft) }),
  listAvatars: () =>
    api<{ ok?: boolean; avatars?: Array<{ asset_id: string; url?: string; file_name?: string; created_at?: string }> }>('/avatars'),
  uploadAvatar: (payload: { file_data: string; file_name: string }) =>
    api<{ ok?: boolean; asset_id?: string; url?: string; path?: string }>('/avatars', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteAvatar: (assetId: string) =>
    api<{ ok?: boolean }>(`/avatars/${encodeURIComponent(assetId)}`, { method: 'DELETE' }),
  cardAdvancementPreview: (cardId: string, choices: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/character-cards/${encodeURIComponent(cardId)}/advancement/preview`, {
      method: 'POST',
      body: JSON.stringify({ choices }),
    }),
  cardAdvancementApply: (cardId: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/character-cards/${encodeURIComponent(cardId)}/advancement/apply`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
}

export const lorebookApi = {
  worlds: () => api<{ worlds?: WorldSummary[]; templates?: WorldSummary[] }>('/worlds'),
  createWorld: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; world?: WorldSummary }>('/worlds', { method: 'POST', body: JSON.stringify(payload) }),
  updateWorld: (worldId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/worlds/${encodeURIComponent(worldId)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  cloneWorld: (worldId: string) =>
    api<{ ok?: boolean; world?: WorldSummary }>('/worlds/clone-from-template', {
      method: 'POST',
      body: JSON.stringify({ template_id: worldId }),
    }),
  deleteWorld: (worldId: string) => api<{ ok?: boolean }>(`/worlds/${encodeURIComponent(worldId)}`, { method: 'DELETE' }),
  books: (worldId?: string, includeAll = false) => {
    const params = new URLSearchParams()
    if (worldId) params.set('world_id', worldId)
    if (includeAll || !worldId) params.set('scope', 'all')
    const qs = params.toString()
    return api<{ books?: LorebookCard[]; lorebooks?: LorebookCard[] }>(qs ? `/lorebooks?${qs}` : '/lorebooks')
  },
  listBindings: (bookId: string) =>
    api<{ bindings?: Array<Record<string, unknown>> }>(`/lorebooks/${encodeURIComponent(bookId)}/bindings`),
  addBinding: (bookId: string, binding: { id?: string; scope_kind: string; scope_id: string }) =>
    api<{ ok?: boolean; binding?: Record<string, unknown> }>(`/lorebooks/${encodeURIComponent(bookId)}/bindings`, {
      method: 'POST',
      body: JSON.stringify({
        id: binding.id || `bind_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
        ...binding,
      }),
    }),
  deleteBinding: (bindingId: string) =>
    api<{ ok?: boolean }>(`/lorebook-bindings/${encodeURIComponent(bindingId)}`, { method: 'DELETE' }),
  createBook: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; book?: LorebookCard }>('/lorebooks', { method: 'POST', body: JSON.stringify(payload) }),
  updateBook: (bookId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteBook: (bookId: string) => api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}`, { method: 'DELETE' }),
  importPreview: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; entries?: LoreEntry[]; name?: string; summary?: Record<string, unknown>; plan_digest?: string }>('/lorebooks/import/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  importBook: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>('/lorebooks/import', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  exportBook: (bookId: string) => apiBlob(`/lorebooks/${encodeURIComponent(bookId)}/export`),
  generateLore: (worldId: string, prompt: string, count = 4) =>
    api<{ ok?: boolean; entries?: LoreEntry[] }>(`/lorebook/${encodeURIComponent(worldId)}/generate`, {
      method: 'POST',
      body: JSON.stringify({ prompt, count }),
    }),
  worldPerspectivePreview: (worldId: string, params: { perspective?: string; character_id?: string } = {}) => {
    const sp = new URLSearchParams()
    if (params.perspective) sp.set('perspective', params.perspective)
    if (params.character_id) sp.set('character_id', params.character_id)
    const qs = sp.toString()
    return api<Record<string, unknown>>(`/lorebook/${encodeURIComponent(worldId)}/preview${qs ? `?${qs}` : ''}`)
  },
  activationPreview: (payload: {
    book_id?: string
    game_key?: string
    action_text?: string
    text?: string
    viewer?: { is_gm?: boolean; uid?: string; name?: string }
    perspective?: string
  }) =>
    api<{ matched?: Array<Record<string, unknown>>; entries?: Array<Record<string, unknown>>; trace?: Array<Record<string, unknown>> }>('/lorebooks/activation-preview', {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        action_text: payload.action_text ?? payload.text ?? '',
      }),
    }),
  moveEntry: (bookId: string, entryId: string, targetBookId: string) =>
    api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}/entries/${encodeURIComponent(entryId)}/move`, {
      method: 'POST',
      body: JSON.stringify({ target_book_id: targetBookId }),
    }),
  entries: (bookId: string) => api<{ entries: LoreEntry[] }>(`/lorebooks/${encodeURIComponent(bookId)}/entries`),
  createEntry: (bookId: string, entry: Partial<LoreEntry>) =>
    api<{ ok?: boolean; entry?: LoreEntry }>(`/lorebooks/${encodeURIComponent(bookId)}/entries`, { method: 'POST', body: JSON.stringify(entry) }),
  updateEntry: (bookId: string, entryId: string, entry: Partial<LoreEntry>) =>
    api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}/entries/${encodeURIComponent(entryId)}`, {
      method: 'PUT',
      body: JSON.stringify(entry),
    }),
  deleteEntry: (bookId: string, entryId: string) =>
    api<{ ok?: boolean }>(`/lorebooks/${encodeURIComponent(bookId)}/entries/${encodeURIComponent(entryId)}`, { method: 'DELETE' }),
}

export const catalogApi = {
  rules: () => api<{ rules: RuleSummary[] }>('/rules'),
  gameplays: () => api<{ gameplays?: Array<Record<string, unknown>> }>('/gameplays'),
  createRule: (payload: Record<string, unknown>) => api<{ ok?: boolean }>('/rules', { method: 'POST', body: JSON.stringify(payload) }),
  updateRule: (ruleId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/rules/${encodeURIComponent(ruleId)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteRule: (ruleId: string) => api<{ ok?: boolean }>(`/rules/${encodeURIComponent(ruleId)}`, { method: 'DELETE' }),
  worlds: () => api<{ worlds?: WorldSummary[]; templates?: WorldSummary[] }>('/world-templates'),
  adventures: () => api<{ adventures?: Array<Record<string, unknown>> }>('/adventures'),
  createAdventure: (payload: Record<string, unknown>) => api<{ ok?: boolean }>('/adventures', { method: 'POST', body: JSON.stringify(payload) }),
  updateAdventure: (id: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/adventures/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  aiDraftAdventure: (prompt: string, language = 'zh-CN') =>
    api<{ ok?: boolean; text?: string; content?: string; adventure?: Record<string, unknown> }>('/generate-text', {
      method: 'POST',
      body: JSON.stringify({
        prompt,
        system_hint: 'Draft a tabletop RPG adventure outline as JSON with keys: title, description, opening_prompt.',
        language,
      }),
    }),
  copyAdventure: (id: string) => api<{ ok?: boolean }>(`/adventures/${encodeURIComponent(id)}/copy`, { method: 'POST', body: '{}' }),
  exportAdventure: (id: string) => apiBlob(`/adventures/${encodeURIComponent(id)}/export`),
  importAdventure: (form: FormData) => api<{ ok?: boolean }>('/adventures/import', { method: 'POST', body: form }),
  adventureScriptPreview: (form: FormData, language = '') =>
    api<Record<string, unknown>>(language ? `/adventures/script/preview?language=${encodeURIComponent(language)}` : '/adventures/script/preview', {
      method: 'POST',
      body: form,
    }),
  adventureScriptReview: (body: Record<string, unknown>) =>
    api<Record<string, unknown>>('/adventures/script/review', { method: 'POST', body: JSON.stringify(body) }),
  adventureScriptCommit: (body: Record<string, unknown>) =>
    api<Record<string, unknown>>('/adventures/script/commit', { method: 'POST', body: JSON.stringify(body) }),
  deleteAdventure: (id: string) => api<{ ok?: boolean }>(`/adventures/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  modules: () => api<{ modules?: Array<Record<string, unknown>> }>('/modules'),
  modulesMarketplace: (params?: { keyword?: string; ruleset?: string }) => {
    const sp = new URLSearchParams()
    if (params?.keyword) sp.set('keyword', params.keyword)
    if (params?.ruleset) sp.set('ruleset', params.ruleset)
    const qs = sp.toString()
    return api<{ items?: Array<Record<string, unknown>>; modules?: Array<Record<string, unknown>> }>(`/modules/marketplace${qs ? `?${qs}` : ''}`)
  },
  moduleDetail: (moduleId: string) =>
    api<{ ok?: boolean; module?: Record<string, unknown> }>(`/modules/${encodeURIComponent(moduleId)}`),
  moduleCompatibility: (moduleId: string) =>
    api<Record<string, unknown>>(`/modules/${encodeURIComponent(moduleId)}/compatibility`),
  moduleUsages: (moduleId: string) =>
    api<{ games?: Array<Record<string, unknown>> }>(`/modules/${encodeURIComponent(moduleId)}/usages`),
  moduleLorebook: (moduleId: string, key: string) =>
    api<Record<string, unknown>>(`/modules/${encodeURIComponent(moduleId)}/content/lorebook/${encodeURIComponent(key)}`),
  importModule: (form: FormData) => api<{ ok?: boolean }>('/modules/import', { method: 'POST', body: form }),
  installModule: (moduleId: string) => api<{ ok?: boolean }>(`/modules/${encodeURIComponent(moduleId)}/install`, { method: 'POST', body: '{}' }),
  toggleModule: (moduleId: string, enabled: boolean) =>
    api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(moduleId)}/${enabled ? 'start' : 'stop'}`, { method: 'POST', body: '{}' }),
  uninstallModule: (moduleId: string, deleteData = false) =>
    api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(moduleId)}`, { method: 'DELETE', body: JSON.stringify({ delete_data: deleteData }) }),
  rendezvousConfig: () => api<Record<string, unknown>>('/hub/rendezvous/config'),
  createRendezvousRoom: (peerCount: number) =>
    api<Record<string, unknown>>('/hub/rendezvous/rooms', {
      method: 'POST',
      body: JSON.stringify({ peer_count: peerCount }),
    }),
  townThemes: () => api<{ themes?: Array<Record<string, unknown>> }>('/town/themes'),
  townSaves: () => api<{ saves?: Array<Record<string, unknown>> }>('/town/saves'),
  townCreate: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; save?: Record<string, unknown>; town_id?: string }>('/town/saves', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  townDetail: (townId: string) => api<Record<string, unknown>>(`/town/saves/${encodeURIComponent(townId)}`),
  townDelete: (townId: string) => api<{ ok?: boolean }>(`/town/saves/${encodeURIComponent(townId)}`, { method: 'DELETE' }),
  townCommand: (townId: string, command: string) =>
    api<Record<string, unknown>>(`/town/saves/${encodeURIComponent(townId)}/command`, {
      method: 'POST',
      body: JSON.stringify({ command, text: command }),
    }),
  townTick: (townId: string) =>
    api<Record<string, unknown>>(`/town/saves/${encodeURIComponent(townId)}/tick`, { method: 'POST', body: '{}' }),
  creatorProjects: () => api<{ projects?: Array<Record<string, unknown>> }>('/creator/projects'),
  creatorDetail: (id: string) => api<{ project?: Record<string, unknown> }>(`/creator/projects/${encodeURIComponent(id)}`),
  createCreatorProject: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; project?: Record<string, unknown> }>('/creator/projects', { method: 'POST', body: JSON.stringify(payload) }),
  saveCreatorProject: (id: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean; project?: Record<string, unknown>; revision?: number }>(`/creator/projects/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteCreatorProject: (id: string) => api<{ ok?: boolean }>(`/creator/projects/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  buildCreatorProject: (id: string, expectedRevision?: number) =>
    apiBlob(`/creator/projects/${encodeURIComponent(id)}/build`, {
      method: 'POST',
      body: JSON.stringify(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}),
    }),
  creatorAction: (id: string, action: 'compile' | 'validate' | 'preview' | 'build' | 'install' | 'playtest' | 'undo' | 'submission', payload: Record<string, unknown> = {}) =>
    api<{ ok?: boolean; valid?: boolean; issues?: unknown[]; message?: string; output?: unknown; game_key?: string; manifest?: unknown }>(
      `/creator/projects/${encodeURIComponent(id)}/${action}`,
      { method: 'POST', body: JSON.stringify(payload) },
    ),
  exportPluginPackage: (payload: Record<string, unknown>) =>
    apiBlob('/plugins/export', { method: 'POST', body: JSON.stringify(payload) }),
  contentReview: (action: 'preview' | 'review' | 'commit', body: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/content-review/${action}`, { method: 'POST', body: JSON.stringify(body) }),
  dnd5eImportPreview: (gameKey: string, body: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/dnd5e/characters/preview`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  dnd5eImportCommit: (gameKey: string, body: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/dnd5e/characters/commit`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  validateCreatorProject: (id: string) =>
    api<{ ok?: boolean; valid?: boolean; issues?: unknown[]; message?: string }>(`/creator/projects/${encodeURIComponent(id)}/validate`, {
      method: 'POST',
      body: '{}',
    }),
  tacticalScenes: (gameKey: string) =>
    api<{ scenes: TacticalSceneProjection[]; active_scene_ref: string | null; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes`),
  tacticalSceneDetail: (gameKey: string, sceneId: string) =>
    api<{ scene: TacticalSceneProjection; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}`),
  createTacticalScene: (gameKey: string, scene: Record<string, unknown>, expectedRevision?: number) =>
    api<{ ok?: boolean; scene?: TacticalSceneProjection; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes`, {
      method: 'POST',
      body: JSON.stringify({ scene, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }),
    }),
  activateTacticalScene: (gameKey: string, sceneId: string, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/activate`, {
      method: 'POST',
      body: JSON.stringify(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}),
    }),
  quickBattleScene: (gameKey: string) =>
    api<{ ok?: boolean; scene_id?: string; token_count?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/quick-battle`, {
      method: 'POST',
      body: '{}',
    }),
  previewImportTacticalScene: (gameKey: string, definition: unknown) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/import/preview`, {
      method: 'POST',
      body: JSON.stringify({ definition }),
    }),
  importTacticalScene: (gameKey: string, definition: unknown, extras: Record<string, unknown> = {}) =>
    api<{ ok?: boolean; scene_id?: string }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/import`, {
      method: 'POST',
      body: JSON.stringify({ definition, confirm: true, ...extras }),
    }),
  foundryScenePreview: (gameKey: string, scene: unknown, sourceVersion?: string) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/foundry/scenes/preview`, {
      method: 'POST',
      body: JSON.stringify({ scene, ...(sourceVersion ? { source_version: sourceVersion } : {}) }),
    }),
  foundrySceneCommit: (gameKey: string, body: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/foundry/scenes/commit`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  deleteTacticalScene: (gameKey: string, sceneId: string, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}`, {
      method: 'DELETE',
      body: JSON.stringify(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}),
    }),
  addTacticalPlaceable: (gameKey: string, sceneId: string, collection: string, placeable: Record<string, unknown>, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(
      `/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/${encodeURIComponent(collection)}`,
      {
        method: 'POST',
        body: JSON.stringify({ placeable, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }),
      },
    ),
  updateTacticalPlaceable: (gameKey: string, sceneId: string, collection: string, placeableId: string, placeable: Record<string, unknown>, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(
      `/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/${encodeURIComponent(collection)}/${encodeURIComponent(placeableId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify({ placeable, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }),
      },
    ),
  deleteTacticalPlaceable: (gameKey: string, sceneId: string, collection: string, placeableId: string, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(
      `/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/${encodeURIComponent(collection)}/${encodeURIComponent(placeableId)}`,
      {
        method: 'DELETE',
        body: JSON.stringify(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}),
      },
    ),
  addTacticalToken: (gameKey: string, sceneId: string, payload: Record<string, unknown>, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/tokens`, {
      method: 'POST',
      body: JSON.stringify({ placeable: payload, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }),
    }),
  updateTacticalScene: (gameKey: string, sceneId: string, payload: Record<string, unknown>, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ scene: payload, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }),
    }),
  addTacticalWall: (gameKey: string, sceneId: string, payload: Record<string, unknown>, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/walls`, {
      method: 'POST',
      body: JSON.stringify({ placeable: payload, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }),
    }),
  addTacticalLight: (gameKey: string, sceneId: string, payload: Record<string, unknown>, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/lights`, {
      method: 'POST',
      body: JSON.stringify({ placeable: payload, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }),
    }),
  updateTacticalToken: (gameKey: string, sceneId: string, tokenId: string, payload: Record<string, unknown>, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(
      `/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/tokens/${encodeURIComponent(tokenId)}`,
      { method: 'PATCH', body: JSON.stringify({ placeable: payload, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }) },
    ),
  deleteTacticalToken: (gameKey: string, sceneId: string, tokenId: string, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(
      `/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/tokens/${encodeURIComponent(tokenId)}`,
      { method: 'DELETE', body: JSON.stringify(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) },
    ),
}
