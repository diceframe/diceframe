import { ref } from 'vue'
import {
  createTownOnServer,
  deleteTownOnServer,
  fetchDfAdventures,
  fetchDfCharacters,
  fetchDfLorebooks,
  fetchTownAiStatus,
  fetchTownById,
  fetchTownSaves,
  fetchTownThemes,
} from '../api'
import type { TownCopy } from '../copy'
import type {
  BiomeType,
  DfAdventurePreview,
  DfCharacterCardPreview,
  DfLorebookPreview,
  PlayStyle,
  TownAiStatus,
  TownAvatarStats,
  TownCastDraft,
  TownCustomLoreEntry,
  TownPlayerProfile,
  TownPlayMode,
  TownPropKind,
  TownRuleSystem,
  TownSaveData,
  TownSaveSummary,
  TownScenarioKind,
  TownStoryteller,
  TownThemeSummary,
} from '../types'
import { generateTownFromSeed, randomSeedCode } from '../worldSeed'
import { writePersistedSaves } from './persistence'
import type { PendingContractOffer } from './storeTypes'

export interface LobbyDeps {
  copy: () => TownCopy
  serverOnline: { value: boolean }
  saves: { value: TownSaveData[] }
  activeTownId: { value: string }
  activeTownState: { value: TownSaveData | null }
  activeShareCode: { value: string }
  activeNpcId: { value: string | null }
  bookOpen: { value: boolean }
  fishingOpen: { value: boolean }
  mineOpen: { value: boolean }
  pendingContract: { value: PendingContractOffer | null }
  applyServerState: (next: TownSaveData | null | undefined) => void
  hydrateArtPackPortraits: (themeId: string) => void | Promise<void>
  connectRoomWs: (townId: string, shareCode?: string) => void
}

export function createLobbySlice(deps: LobbyDeps) {
  const themes = ref<TownThemeSummary[]>([])
  const saveSummaries = ref<TownSaveSummary[]>([])
  const dfLorebooks = ref<DfLorebookPreview[]>([])
  const dfCharacters = ref<DfCharacterCardPreview[]>([])
  const dfAdventures = ref<DfAdventurePreview[]>([])
  const aiStatus = ref<TownAiStatus | null>(null)

  function ensureStarterTown() {
    if (deps.saves.value.length > 0) return
    const starter = generateTownFromSeed({
      id: 'town-mistbrook-official',
      name: deps.copy().lobbyTownNameDefault,
      seed: 'MIST-2026',
      biome: 'valley',
      initialGazette: deps.copy().initialGazette,
    })
    deps.saves.value.push(starter)
    writePersistedSaves(deps.saves.value)
  }

  async function refreshLobbyData() {
    try {
      const [themeList, serverSaves, books, cards] = await Promise.all([
        fetchTownThemes(),
        fetchTownSaves(),
        fetchDfLorebooks().catch(() => []),
        fetchDfCharacters().catch(() => []),
      ])
      deps.serverOnline.value = true
      themes.value = themeList
      saveSummaries.value = serverSaves
      dfLorebooks.value = books
      dfCharacters.value = cards
    } catch {
      deps.serverOnline.value = false
      ensureStarterTown()
      if (themes.value.length === 0) {
        themes.value = [
          {
            id: 'mistbrook',
            name: '晨雾镇',
            name_en: 'Mistbrook',
            subtitle: '奇幻边境田园小镇',
            subtitle_en: 'Frontier Fantasy Homestead',
            default_biome: 'valley',
            default_seed: 'MIST-2026',
          },
          {
            id: 'qingyun',
            name: '青云镇',
            name_en: 'Qingyun Wuxia Village',
            subtitle: '国风武侠田园',
            subtitle_en: 'Wuxia Jianghu Village',
            default_biome: 'forest',
            default_seed: 'QINGYUN-888',
          },
        ]
      }
      saveSummaries.value = deps.saves.value.map(s => ({
        id: s.id,
        name: s.name,
        themeId: s.themeId ?? 'mistbrook',
        seed: s.seed,
        biome: s.biome,
        day: s.day,
        season: s.season,
        gold: s.gold,
        npcCount: s.npcs.length,
        updatedAt: s.updatedAt,
      }))
    }
  }

  async function refreshDfBridges() {
    try {
      const [books, cards] = await Promise.all([fetchDfLorebooks(), fetchDfCharacters()])
      dfLorebooks.value = books
      dfCharacters.value = cards
    } catch {
      // Offline prototype mode
    }
  }

  async function createTown(
    name: string,
    seed: string,
    biome: BiomeType,
    themeId = 'mistbrook',
    lorebookWorldIds: string[] = [],
    options?: {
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
      initialProps?: Array<{ kind: TownPropKind; label: string; imageUrl?: string; x: number; y: number }>
      mapMode?: 'preset' | 'procedural'
      assetPackId?: string
      storyteller?: TownStoryteller
      scenarioKind?: TownScenarioKind
      hd2dTopology?: string
      mapTemplateId?: string
    },
  ): Promise<TownSaveData> {
    const cleanSeed = seed.trim() || randomSeedCode()
    const cleanName = name.trim() || deps.copy().lobbyTownNameDefault
    if (deps.serverOnline.value) {
      try {
        const created = await createTownOnServer({
          name: cleanName,
          seed: cleanSeed,
          biome,
          themeId,
          lorebookWorldIds,
          playerProfile: options?.playerProfile,
          playStyle: options?.playStyle,
          importCardIds: options?.importCardIds,
          playMode: options?.playMode,
          ruleSystem: options?.ruleSystem,
          doomTicks: options?.doomTicks,
          avatarStats: options?.avatarStats,
          artStyle: options?.artStyle,
          customScenario: options?.customScenario,
          adventureId: options?.adventureId,
          customLoreEntries: options?.customLoreEntries,
          customNpcs: options?.customNpcs,
          initialNpcs: options?.initialNpcs,
          startWeather: options?.startWeather,
          startMinutes: options?.startMinutes,
          customMapImageBase64: options?.customMapImageBase64,
          customMapAssetUrl: options?.customMapAssetUrl,
          customTmj: options?.customTmj,
          initialProps: options?.initialProps,
          mapMode: options?.mapMode,
          assetPackId: options?.assetPackId,
          storyteller: options?.storyteller,
          scenarioKind: options?.scenarioKind,
          hd2dTopology: options?.hd2dTopology,
          mapTemplateId: options?.mapTemplateId,
        })
        deps.applyServerState(created)
        void deps.hydrateArtPackPortraits(created.themeId || themeId)
        await refreshLobbyData()
        return created
      } catch {
        deps.serverOnline.value = false
      }
    }
    const localTown = generateTownFromSeed({
      id: `town-${Date.now().toString(36)}`,
      name: cleanName,
      seed: cleanSeed,
      biome,
      initialGazette: deps.copy().initialGazette,
    })
    localTown.themeId = themeId
    localTown.lorebookWorldIds = lorebookWorldIds
    if (options?.playerProfile) localTown.playerProfile = options.playerProfile
    if (options?.playStyle) {
      localTown.playStyle = options.playStyle
      localTown.sandboxEnabled = options.playStyle === 'sandbox'
    }
    deps.applyServerState(localTown)
    void deps.hydrateArtPackPortraits(themeId)
    return localTown
  }

  async function deleteTown(id: string) {
    if (deps.serverOnline.value) {
      try {
        await deleteTownOnServer(id)
      } catch {
        // Fallback to local removal
      }
    }
    deps.saves.value = deps.saves.value.filter(s => s.id !== id)
    saveSummaries.value = saveSummaries.value.filter(s => s.id !== id)
    if (deps.activeTownId.value === id) {
      deps.activeTownId.value = ''
      deps.activeTownState.value = null
    }
    writePersistedSaves(deps.saves.value)
  }

  async function openTown(id: string, shareCode = ''): Promise<boolean> {
    deps.activeShareCode.value = shareCode
    if (deps.serverOnline.value || shareCode) {
      try {
        const remote = await fetchTownById(id, shareCode)
        deps.serverOnline.value = true
        deps.applyServerState(remote)
        void deps.hydrateArtPackPortraits(remote.themeId || 'mistbrook')
        deps.activeNpcId.value = null
        deps.bookOpen.value = false
        deps.fishingOpen.value = false
        deps.mineOpen.value = false
        deps.pendingContract.value = null
        deps.connectRoomWs(remote.id, shareCode)
        return true
      } catch {
        if (shareCode) return false
      }
    }
    ensureStarterTown()
    const found = deps.saves.value.find(s => s.id === id)
    if (!found) return false
    deps.activeTownId.value = found.id
    deps.activeTownState.value = found
    deps.activeNpcId.value = null
    deps.bookOpen.value = false
    deps.pendingContract.value = null
    return true
  }

  async function refreshAiStatus() {
    try {
      aiStatus.value = await fetchTownAiStatus()
    } catch {
      // Offline or unauthenticated
    }
  }

  async function refreshDfAdventures() {
    try {
      dfAdventures.value = await fetchDfAdventures()
    } catch {
      dfAdventures.value = []
    }
  }

  return {
    themes,
    saveSummaries,
    dfLorebooks,
    dfCharacters,
    dfAdventures,
    aiStatus,
    ensureStarterTown,
    refreshLobbyData,
    refreshDfBridges,
    createTown,
    deleteTown,
    openTown,
    refreshAiStatus,
    refreshDfAdventures,
  }
}
