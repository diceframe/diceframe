import { api } from '@/api/client'
import type {
  BiomeType,
  DfAdventurePreview,
  DfCharacterCardPreview,
  DfLorebookPreview,
  PlayStyle,
  TownAiStatus,
  TownAvatarStats,
  TownBuildingPlot,
  TownCastDraft,
  TownCommandResult,
  TownCustomLoreEntry,
  TownDialogueResponse,
  TownEndingState,
  TownPlayerProfile,
  TownPlayMode,
  TownRuleSystem,
  TownSandboxChatResponse,
  TownSaveData,
  TownSaveSummary,
  TownSkillCheckRecord,
  TownSkillName,
  TownStoryteller,
  TownThemeSummary,
  TownTickResponse,
  TownWardrobeItem,
  TownZone,
} from './types'

export async function fetchTownThemes(): Promise<TownThemeSummary[]> {
  const res = await api<{ ok: boolean; themes?: TownThemeSummary[] }>('/town/themes')
  return res.themes ?? []
}

export async function fetchTownSaves(): Promise<TownSaveSummary[]> {
  const res = await api<{ ok: boolean; saves?: TownSaveSummary[] }>('/town/saves')
  return res.saves ?? []
}

export async function createTownOnServer(payload: {
  name: string
  seed: string
  biome: BiomeType
  themeId: string
  lorebookWorldIds?: string[]
  playerProfile?: TownPlayerProfile
  playStyle?: PlayStyle
  importCardIds?: string[]
  playMode?: TownPlayMode
  ruleSystem?: TownRuleSystem
  doomTicks?: number
  avatarStats?: TownAvatarStats
  artStyle?: { preset: string; prompt: string }
  customScenario?: { title: string; hook: string; phases: string[]; source?: string }
  adventureId?: string
  customLoreEntries?: TownCustomLoreEntry[]
  customNpcs?: Array<{ name: string; roleTitle: string; personality: string; greeting?: string }>
  initialNpcs?: TownCastDraft[]
  startWeather?: 'sunny' | 'rainy'
  startMinutes?: number
  customMapImageBase64?: string
  customMapAssetUrl?: string
  customTmj?: Record<string, unknown>
  initialProps?: Array<{ kind: import('./types').TownPropKind; label: string; imageUrl?: string; x: number; y: number }>
  mapMode?: 'preset' | 'procedural'
  assetPackId?: string
  storyteller?: TownStoryteller
  scenarioKind?: import('./types').TownScenarioKind
  hd2dTopology?: string
  mapTemplateId?: string
}): Promise<TownSaveData> {
  const res = await api<{ ok: boolean; town: TownSaveData }>('/town/saves', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return res.town
}

function shareQuery(shareCode?: string): string {
  return shareCode ? `?share=${encodeURIComponent(shareCode)}` : ''
}

export async function fetchTownById(townId: string, shareCode = ''): Promise<TownSaveData> {
  const res = await api<{ ok: boolean; town: TownSaveData }>(
    `/town/saves/${encodeURIComponent(townId)}${shareQuery(shareCode)}`,
  )
  return res.town
}

export async function deleteTownOnServer(townId: string): Promise<void> {
  await api(`/town/saves/${encodeURIComponent(townId)}`, { method: 'DELETE' })
}

export async function sendTownCommand(
  townId: string,
  command: Record<string, unknown>,
  shareCode = '',
): Promise<TownCommandResult> {
  return api<TownCommandResult>(
    `/town/saves/${encodeURIComponent(townId)}/command${shareQuery(shareCode)}`,
    {
      method: 'POST',
      body: JSON.stringify(command),
    },
  )
}

export async function sendTownDialogue(
  townId: string,
  payload: { npcId: string; message: string; language: string },
  shareCode = '',
): Promise<TownDialogueResponse> {
  return api<TownDialogueResponse>(
    `/town/saves/${encodeURIComponent(townId)}/dialogue${shareQuery(shareCode)}`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}

export async function toggleTownShareCode(
  townId: string,
  disable = false,
): Promise<{ ok: boolean; shareCode: string; state: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/share`, {
    method: 'POST',
    body: JSON.stringify({ disable }),
  })
}

export async function exportNpcToDfCard(
  townId: string,
  npcId: string,
): Promise<{ ok: boolean; card: Record<string, unknown> }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/export-character`, {
    method: 'POST',
    body: JSON.stringify({ npcId }),
  })
}

export async function fetchDfLorebooks(): Promise<DfLorebookPreview[]> {
  const res = await api<{ ok: boolean; lorebooks?: DfLorebookPreview[] }>('/town/df/lorebooks')
  return res.lorebooks ?? []
}

export async function updateTownLorebooks(townId: string, lorebookWorldIds: string[]): Promise<TownSaveData> {
  const res = await api<{ ok: boolean; state: TownSaveData }>(
    `/town/saves/${encodeURIComponent(townId)}/lorebooks`,
    { method: 'POST', body: JSON.stringify({ lorebookWorldIds }) },
  )
  return res.state
}

export async function fetchDfCharacters(): Promise<DfCharacterCardPreview[]> {
  const res = await api<{ ok: boolean; characters?: DfCharacterCardPreview[] }>('/town/df/characters')
  return res.characters ?? []
}

export async function importDfCharacterToTown(
  townId: string,
  cardId: string,
  options?: { spriteSheetUrl?: string; customPortraitUrl?: string },
): Promise<{ ok: boolean; state: TownSaveData; npc?: TownSaveData['npcs'][number] }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/import-character`, {
    method: 'POST',
    body: JSON.stringify({
      cardId,
      spriteSheetUrl: options?.spriteSheetUrl || '',
      customPortraitUrl: options?.customPortraitUrl || '',
    }),
  })
}

export async function fetchTownWardrobe(): Promise<TownWardrobeItem[]> {
  const res = await api<{ ok: boolean; wardrobe?: TownWardrobeItem[] }>('/town/wardrobe')
  return res.wardrobe ?? []
}

export async function forkTownTimeline(
  townId: string,
  name = '',
): Promise<{ ok: boolean; town?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/fork`, {
    method: 'POST',
    body: JSON.stringify({ name }),
  })
}

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error('Failed to read image file'))
    reader.readAsDataURL(blob)
  })
}

export async function uploadCustom21FrameSprite(
  file: File,
): Promise<{ ok: boolean; spriteId: string; spriteSheetUrl: string; portraitUrl: string }> {
  const imageBase64 = await blobToDataUrl(file)
  return api('/town/custom-sprites', {
    method: 'POST',
    body: JSON.stringify({ imageBase64 }),
  })
}

export async function stepTownTick(
  townId: string,
  language: string,
  shareCode = '',
): Promise<TownTickResponse> {
  return api<TownTickResponse>(
    `/town/saves/${encodeURIComponent(townId)}/tick${shareQuery(shareCode)}`,
    {
      method: 'POST',
      body: JSON.stringify({ language }),
    },
  )
}

export async function sendTownSandboxChat(
  townId: string,
  payload: {
    npcId: string
    disguise: string
    message: string
    history: Array<{ role: string; content: string }>
    language: string
  },
  shareCode = '',
): Promise<TownSandboxChatResponse> {
  return api<TownSandboxChatResponse>(
    `/town/saves/${encodeURIComponent(townId)}/sandbox-chat${shareQuery(shareCode)}`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}

export async function performSkillCheckOnServer(
  townId: string,
  payload: { targetType: 'npc' | 'object' | 'scene'; targetId: string; skill: TownSkillName; approach?: string },
  shareCode = '',
): Promise<{ ok: boolean; check?: TownSkillCheckRecord; ending?: TownEndingState | null; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/skill-check${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function resolveCaseOnServer(
  townId: string,
  payload: { accusedNpcId: string; motiveNote?: string },
  shareCode = '',
): Promise<{ ok: boolean; ending?: TownEndingState; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/resolve-case${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function fetchDfAdventures(): Promise<DfAdventurePreview[]> {
  const res = await api<{ ok: boolean; adventures?: DfAdventurePreview[] }>('/town/df/adventures')
  return res.adventures ?? []
}

export async function fetchTownAiStatus(): Promise<TownAiStatus> {
  return api<TownAiStatus>('/town/ai-status')
}

export async function testTownAiProvider(providerRef: string): Promise<{ ok: boolean; status?: number; code?: string }> {
  return api('/town/ai-status/test', {
    method: 'POST',
    body: JSON.stringify({ providerRef }),
  })
}

export async function saveCanonicalDfConfig(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return api('/config', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function parseLoreTextOnServer(
  text: string,
  filename = '',
): Promise<TownCustomLoreEntry[]> {
  const res = await api<{ ok: boolean; entries?: TownCustomLoreEntry[] }>('/town/lore/parse', {
    method: 'POST',
    body: JSON.stringify({ text, filename }),
  })
  return res.entries ?? []
}

export async function generateLoreOnServer(payload: {
  topic: string
  styleHint?: string
  language?: string
}): Promise<{ ok: boolean; mode?: string; entries: TownCustomLoreEntry[] }> {
  return api('/town/lore/generate', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function generateScenarioOnServer(payload: {
  prompt: string
  themeId?: string
  language?: string
}): Promise<{ ok: boolean; mode?: string; scenario?: { title: string; hook: string; phases: string[]; source?: string } }> {
  return api('/town/scenario/generate', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function saveCustomLoreOnServer(
  townId: string,
  entries: TownCustomLoreEntry[],
): Promise<{ ok: boolean; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/custom-lore`, {
    method: 'POST',
    body: JSON.stringify({ entries }),
  })
}

export async function upgradeBuildingPlotOnServer(
  townId: string,
  plotId: string,
): Promise<{ ok: boolean; code?: string; plot?: TownBuildingPlot; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/plots/upgrade`, {
    method: 'POST',
    body: JSON.stringify({ plotId }),
  })
}

export async function uploadPlotImageOnServer(
  townId: string,
  plotId: string,
  file: Blob,
  styleTag = '',
): Promise<{ ok: boolean; assetUrl?: string; plot?: TownBuildingPlot; state?: TownSaveData }> {
  const imageBase64 = await blobToDataUrl(file)
  return api(`/town/saves/${encodeURIComponent(townId)}/plots/${encodeURIComponent(plotId)}/image`, {
    method: 'POST',
    body: JSON.stringify({ imageBase64, styleTag }),
  })
}

export async function clearPlotImageOnServer(
  townId: string,
  plotId: string,
): Promise<{ ok: boolean; plot?: TownBuildingPlot; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/plots/${encodeURIComponent(plotId)}/clear-image`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export async function saveZoneMapOnServer(
  townId: string,
  payload: {
    zoneId: string
    zoneName: string
    kind: 'overworld' | 'interior'
    imageBase64?: string
    tmj: Record<string, unknown>
    worldWidth: number
    worldHeight: number
  },
): Promise<{ ok: boolean; zone?: TownZone; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/zones/save-map`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function switchZoneOnServer(
  townId: string,
  zoneId: string,
  shareCode = '',
): Promise<{ ok: boolean; zone?: TownZone; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/zones/switch${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify({ zoneId }),
  })
}

export async function uploadCustomPortrait(
  file: File,
): Promise<{ ok: boolean; portraitId: string; portraitUrl: string }> {
  const imageBase64 = await blobToDataUrl(file)
  return api('/town/custom-portraits', {
    method: 'POST',
    body: JSON.stringify({ imageBase64 }),
  })
}

export async function generateTownArtOnServer(payload: {
  kind: 'portrait' | 'sprite21' | 'prop' | 'building' | 'map'
  prompt?: string
  styleHint?: string
  propKind?: import('./types').TownPropKind
  extraInstructions?: string
}): Promise<{
  ok: boolean
  code?: string
  detail?: string
  kind?: string
  model?: string
  assetUrl?: string
  portraitUrl?: string
  spriteSheetUrl?: string
}> {
  return api('/town/art/generate', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function generateNpcOnServer(payload: {
  prompt?: string
  themeId?: string
  language?: string
}): Promise<{ ok: boolean; mode?: string; npc?: TownCastDraft }> {
  return api('/town/npc/generate', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function generateCastEnsembleOnServer(payload: {
  seed?: string
  count?: number
  themeId?: string
  language?: string
}): Promise<{ ok: boolean; cast: TownCastDraft[] }> {
  return api('/town/cast/generate', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function postBulletinOnServer(
  townId: string,
  payload: { title: string; content: string; isAnonymous?: boolean; isRumor?: boolean; authorName?: string },
  shareCode = '',
): Promise<{ ok: boolean; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/bulletin${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function setStorytellerOnServer(
  townId: string,
  storyteller: TownStoryteller,
): Promise<{ ok: boolean; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/storyteller`, {
    method: 'POST',
    body: JSON.stringify({ storyteller }),
  })
}

export async function setScenarioKindOnServer(
  townId: string,
  scenarioKind: import('./types').TownScenarioKind,
): Promise<{ ok: boolean; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/scenario-kind`, {
    method: 'POST',
    body: JSON.stringify({ scenarioKind }),
  })
}

export async function confrontNpcOnServer(
  townId: string,
  payload: { npcId: string; clueId: string },
  shareCode = '',
): Promise<{ ok: boolean; code?: string; record?: import('./types').TownConfrontationRecord; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/confront${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function runCouncilActionOnServer(
  townId: string,
  payload: { action: 'lobby' | 'next_phase' | 'reset'; candidateId?: string; targetNpcId?: string },
  shareCode = '',
): Promise<{ ok: boolean; succeeded?: boolean; roll?: number; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/council${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function runRelicActionOnServer(
  townId: string,
  payload: { action: 'trade' | 'steal' | 'ally'; targetNpcId?: string },
  shareCode = '',
): Promise<{ ok: boolean; code?: string; succeeded?: boolean; roll?: number; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/relic${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function runWerewolfActionOnServer(
  townId: string,
  payload: { action: 'next_phase' | 'toggle_hide' | 'reset'; targetNpcId?: string; hideRoles?: boolean },
  shareCode = '',
): Promise<{ ok: boolean; code?: string; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/werewolf${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function runBattleRoyaleActionOnServer(
  townId: string,
  payload: { action: 'advance_ring' | 'reset' },
  shareCode = '',
): Promise<{ ok: boolean; code?: string; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/battle-royale${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateSocialLinkOnServer(
  townId: string,
  payload: {
    action: 'possess' | 'unpossess' | 'follow' | 'unfollow' | 'appoint' | 'cancel_appointment'
    npcId?: string
    locationId?: string
    targetMinutes?: number
  },
  shareCode = '',
): Promise<{ ok: boolean; code?: string; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/social${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function mutateDecorPropOnServer(
  townId: string,
  payload: {
    action: 'add' | 'move' | 'update' | 'rename' | 'remove' | 'clear_all'
    id?: string
    kind?: import('./types').TownPropKind
    label?: string
    imageUrl?: string
    x?: number
    y?: number
    scale?: number
    rotY?: number
  },
): Promise<{ ok: boolean; code?: string; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/decor-props`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function fetchMapTemplatesOnServer(): Promise<import('./types').TownMapTemplate[]> {
  const res = await api<{ ok: boolean; templates: import('./types').TownMapTemplate[] }>('/town/map-templates')
  return res.templates ?? []
}

export async function saveMapTemplateOnServer(payload: {
  id?: string
  name: string
  description?: string
  townId?: string
  themeId?: string
  topology?: string
  seed?: string
  props?: import('./types').TownMapTemplateProp[]
}): Promise<{
  ok: boolean
  code?: string
  template?: import('./types').TownMapTemplate
  templates?: import('./types').TownMapTemplate[]
}> {
  return api('/town/map-templates', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function deleteMapTemplateOnServer(templateId: string): Promise<{
  ok: boolean
  code?: string
  templates?: import('./types').TownMapTemplate[]
}> {
  return api(`/town/map-templates/${encodeURIComponent(templateId)}`, {
    method: 'DELETE',
  })
}

export async function applyMapTemplateOnServer(
  townId: string,
  payload: { templateId: string; replaceExisting?: boolean; applySeed?: boolean },
): Promise<{ ok: boolean; code?: string; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/apply-template`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function autoExtractWalkableOnServer(
  file: Blob,
): Promise<{
  ok: boolean
  gridWidth: number
  gridHeight: number
  walkableRatio: number
  walkGrid: number[]
  suggestedRegions: Array<{ id: string; name: string; indoor: boolean; gx: number; gy: number; gw: number; gh: number }>
}> {
  const imageBase64 = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error('Failed to read map image'))
    reader.readAsDataURL(file)
  })
  return api('/town/maps/auto-walkable', {
    method: 'POST',
    body: JSON.stringify({ imageBase64 }),
  })
}

export interface TownLibraryItem {
  id: string
  category: 'building' | 'prop' | 'terrain' | 'character'
  name: string
  propKind?: string
  indoor?: boolean
  isNightLight?: boolean
  styleTag?: string
  imageUrl: string
  createdAt: number
}

export interface TownAssetPackSummary {
  id: string
  name: string
  author: string
  counts: Record<string, number>
  importedAt: number
}

export async function previewProceduralMapOnServer(payload: {
  seed: string
  themeId: string
  assetPackId?: string
}): Promise<{ ok: boolean; waterStyle: string; buildingCount: number; previewDataUrl: string }> {
  return api('/town/maps/procedural-preview', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function fetchAssetLibraryOnServer(): Promise<{
  ok: boolean
  items: TownLibraryItem[]
  packs: TownAssetPackSummary[]
}> {
  return api('/town/library')
}

export async function addLibraryAssetOnServer(payload: {
  category: 'building' | 'prop' | 'terrain' | 'character'
  name: string
  file: Blob
  propKind?: string
  indoor?: boolean
  isNightLight?: boolean
}): Promise<{ ok: boolean; item?: TownLibraryItem }> {
  const imageBase64 = await blobToDataUrl(payload.file)
  return api('/town/library/items', {
    method: 'POST',
    body: JSON.stringify({
      category: payload.category,
      name: payload.name,
      imageBase64,
      propKind: payload.propKind,
      indoor: payload.indoor,
      isNightLight: payload.isNightLight,
    }),
  })
}

export async function deleteLibraryAssetOnServer(itemId: string): Promise<{ ok: boolean }> {
  return api(`/town/library/items/${encodeURIComponent(itemId)}`, { method: 'DELETE' })
}

export async function importAssetPackOnServer(file: File): Promise<{
  ok: boolean
  code?: string
  pack?: TownAssetPackSummary
}> {
  const zipBase64 = await blobToDataUrl(file)
  return api('/town/library/packs/import', {
    method: 'POST',
    body: JSON.stringify({ zipBase64 }),
  })
}

export async function inviteVisitorOnServer(
  townId: string,
  payload: { name: string; originTown?: string; note?: string },
  shareCode = '',
): Promise<{ ok: boolean; state?: TownSaveData }> {
  return api(`/town/saves/${encodeURIComponent(townId)}/visitors${shareQuery(shareCode)}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}
