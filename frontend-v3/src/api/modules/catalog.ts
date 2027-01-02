import { api, apiBlob } from '../client'
import type { RuleSummary, TacticalSceneProjection, WorldSummary } from '../types'

export interface RuleCapabilitiesResponse {
  ok?: boolean
  dice_systems?: Array<{
    id: string
    supports_max_check_dc?: boolean
    default_check_mechanic?: Record<string, unknown>
  }>
  supported_dice_system_ids?: string[]
  max_check_dc_range?: [number, number]
  safe_hp_formula_functions?: string[]
  editable_fields?: string[]
}

export const catalogApi = {
  rules: (language?: string) => api<{ rules: RuleSummary[] }>(language ? `/rules?language=${encodeURIComponent(language)}` : '/rules'),
  ruleCapabilities: () => api<RuleCapabilitiesResponse>('/rules/capabilities'),
  ruleDetail: (ruleId: string, language = '') =>
    api<{ ok?: boolean; rule?: Record<string, unknown> }>(
      `/rules/${encodeURIComponent(ruleId)}${language ? `?language=${encodeURIComponent(language)}` : ''}`,
    ),
  gameplays: () => api<{ gameplays?: Array<Record<string, unknown>> }>('/gameplays'),
  createRule: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; rule?: { rule_id?: string; rule_name?: string } }>('/rules', { method: 'POST', body: JSON.stringify(payload) }),
  updateRule: (ruleId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean; rule?: { rule_id?: string; rule_name?: string } }>(`/rules/${encodeURIComponent(ruleId)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteRule: (ruleId: string) => api<{ ok?: boolean }>(`/rules/${encodeURIComponent(ruleId)}`, { method: 'DELETE' }),
  worlds: (language?: string) => api<{ worlds?: WorldSummary[]; templates?: WorldSummary[] }>(language ? `/world-templates?language=${encodeURIComponent(language)}` : '/world-templates'),
  adventures: (params?: { rule_id?: string; world_id?: string; language?: string }) => {
    const sp = new URLSearchParams()
    if (params?.rule_id) sp.set('rule_id', params.rule_id)
    if (params?.world_id) sp.set('world_id', params.world_id)
    if (params?.language) sp.set('language', params.language)
    const qs = sp.toString()
    return api<{ ok?: boolean; adventures?: Array<Record<string, unknown>> }>(`/adventures${qs ? `?${qs}` : ''}`)
  },
  createAdventure: (payload: Record<string, unknown>) => api<{ ok?: boolean }>('/adventures', { method: 'POST', body: JSON.stringify(payload) }),
  adventureDetail: (id: string, language = '') =>
    api<{ ok?: boolean; adventure?: Record<string, unknown> }>(
      `/adventures/${encodeURIComponent(id)}${language ? `?language=${encodeURIComponent(language)}` : ''}`,
    ),
  updateAdventure: (id: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/adventures/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  aiDraftAdventure: (prompt: string, language?: string) =>
    api<{ ok?: boolean; text?: string; content?: string; adventure?: Record<string, unknown> }>('/generate-text', {
      method: 'POST',
      body: JSON.stringify({
        prompt,
        system_hint: 'Draft a tabletop RPG adventure outline as JSON with keys: title, description, opening_prompt.',
        ...(language ? { language } : {}),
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
    api<{ ok?: boolean; valid?: boolean; revision?: number; issues?: unknown[]; message?: string; output?: unknown; game_key?: string; manifest?: unknown; structure?: unknown[]; files?: Record<string, string>; selection_required?: boolean; adventures?: { adventure_id: string; name: string }[] }>(
      `/creator/projects/${encodeURIComponent(id)}/${action}`,
      { method: 'POST', body: JSON.stringify(payload) },
    ),
  creatorToolTest: (id: string, payload: { expected_revision?: number; tool?: string; arguments?: Record<string, unknown> }) =>
    api<Record<string, unknown>>(
      `/creator/projects/${encodeURIComponent(id)}/tool-test`,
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
  proposeTacticalScene: (gameKey: string, hint = '') =>
    api<{ ok?: boolean; proposal?: Record<string, unknown> }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/propose`, {
      method: 'POST',
      body: JSON.stringify({ hint }),
    }),
  generateProceduralTacticalScene: (
    gameKey: string,
    options: {
      theme?: string
      genre?: string
      seed?: string | number
      title?: string
      ambush?: boolean
      night?: boolean
      one_room?: boolean
      enemies?: Array<Record<string, unknown>>
      activate?: boolean
    } = {},
  ) =>
    api<{ ok?: boolean; scene_id?: string; revision?: number; theme?: string; seed?: number; token_count?: number; activated?: boolean; scene?: TacticalSceneProjection }>(
      `/games/${encodeURIComponent(gameKey)}/tactical-scenes/procedural`,
      {
        method: 'POST',
        body: JSON.stringify(options),
      },
    ),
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
  convertMapBackgroundToTacticalScene: (gameKey: string) =>
    api<{
      ok?: boolean
      created?: boolean
      scene_id?: string
      revision?: number
      active_scene_ref?: string | null
      scene?: TacticalSceneProjection
    }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/from-map-background`, {
      method: 'POST',
      body: JSON.stringify({ confirm: true }),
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
  updateTacticalTurn: (gameKey: string, sceneId: string, turn: unknown, expectedRevision?: number) =>
    api<{ ok?: boolean; revision?: number }>(`/games/${encodeURIComponent(gameKey)}/tactical-scenes/${encodeURIComponent(sceneId)}/turn`, {
      method: 'POST',
      body: JSON.stringify({ turn, ...(expectedRevision !== undefined ? { expected_revision: expectedRevision } : {}) }),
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
