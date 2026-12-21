import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import { ApiError, api } from '@/api/client'
import { useAppLocale as useLocale } from '@/lib/i18n'
import {
  addLibraryAssetOnServer,
  applyMapTemplateOnServer,
  clearPlotImageOnServer,
  confrontNpcOnServer,
  createTownOnServer,
  deleteLibraryAssetOnServer,
  deleteMapTemplateOnServer,
  deleteTownOnServer,
  exportNpcToDfCard,
  fetchAssetLibraryOnServer,
  fetchDfAdventures,
  fetchDfCharacters,
  fetchDfLorebooks,
  fetchMapTemplatesOnServer,
  fetchTownAiStatus,
  fetchTownById,
  fetchTownSaves,
  fetchTownThemes,
  fetchTownWardrobe,
  forkTownTimeline,
  generateTownArtOnServer,
  importAssetPackOnServer,
  importDfCharacterToTown,
  type TownAssetPackSummary,
  type TownLibraryItem,
  inviteVisitorOnServer,
  mutateDecorPropOnServer,
  performSkillCheckOnServer,
  postBulletinOnServer,
  resolveCaseOnServer,
  runBattleRoyaleActionOnServer,
  runCouncilActionOnServer,
  runRelicActionOnServer,
  runWerewolfActionOnServer,
  saveCustomLoreOnServer,
  saveMapTemplateOnServer,
  saveZoneMapOnServer,
  sendTownCommand,
  sendTownDialogue,
  sendTownSandboxChat,
  setScenarioKindOnServer,
  setStorytellerOnServer,
  stepTownTick,
  switchZoneOnServer,
  toggleTownShareCode,
  updateSocialLinkOnServer,
  updateTownLorebooks,
  upgradeBuildingPlotOnServer,
  uploadCustom21FrameSprite,
  uploadCustomPortrait,
  uploadPlotImageOnServer,
} from './api'
import { getTownCopy } from './copy'
import { townSound } from './sound'
import { generateTownFromSeed, randomSeedCode, tileIndex } from './worldSeed'
import type {
  BiomeType,
  BookTab,
  CameraViewportNorm,
  DfAdventurePreview,
  DfCharacterCardPreview,
  DfLorebookPreview,
  DialogueMessage,
  MinimapEntityDot,
  NearbyInteractable,
  OverlayAnchor,
  PlayStyle,
  SandboxBrush,
  ToolId,
  TownAiStatus,
  TownAvatarStats,
  TownCastDraft,
  TownCommandResult,
  TownContract,
  TownCustomLoreEntry,
  TownLiveEvent,
  TownNpc,
  TownOnlinePeer,
  TownPlayerProfile,
  TownPlayMode,
  TownQuest,
  TownRuleSystem,
  TownSaveData,
  TownSaveSummary,
  TownSkillName,
  TownStoryteller,
  TownThemeSummary,
  TownUiTheme,
  TownWardrobeItem,
} from './types'

const STORAGE_KEY = 'diceframe_town_saves_v1'
const UI_SCALE_KEY = 'diceframe_town_ui_scale_v1'
const UI_THEME_KEY = 'diceframe_town_ui_theme_v1'
const ONBOARDING_KEY = 'diceframe_town_onboarding_dismissed_v1'

function loadUiTheme(): TownUiTheme {
  try {
    const raw = localStorage.getItem(UI_THEME_KEY)
    if (raw === 'parchment' || raw === 'obsidian') return raw
  } catch {
    // Ignore storage errors
  }
  return 'obsidian'
}

function loadOnboardingDismissed(): boolean {
  try {
    return localStorage.getItem(ONBOARDING_KEY) === '1'
  } catch {
    return false
  }
}

function loadUiScale(): number {
  try {
    const raw = Number(localStorage.getItem(UI_SCALE_KEY))
    if (Number.isFinite(raw) && raw >= 0.75 && raw <= 1.35) return Math.round(raw * 100) / 100
  } catch {
    // Ignore storage errors
  }
  return 1
}

export interface FloatingFeedback {
  id: number
  tx: number
  ty: number
  text: string
  color: string
}

export interface PendingContractOffer {
  npcId: string
  npcName: string
  title: string
  terms: string
  dailyPayoutGold: number
  supplyItemId: string
  supplyQtyPerDay: number
  days: number
}

function loadPersistedSaves(): TownSaveData[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function writePersistedSaves(saves: TownSaveData[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(saves))
  } catch {
    // Ignore localStorage quota failures
  }
}

export const useTownStore = defineStore('townPrototype', () => {
  const { locale } = useLocale()
  const copy = computed(() => getTownCopy(locale.value))

  const serverOnline = ref(true)
  const themes = ref<TownThemeSummary[]>([])
  const saveSummaries = ref<TownSaveSummary[]>([])
  const saves = ref<TownSaveData[]>(loadPersistedSaves())
  const dfLorebooks = ref<DfLorebookPreview[]>([])
  const dfCharacters = ref<DfCharacterCardPreview[]>([])
  const dfAdventures = ref<DfAdventurePreview[]>([])
  const aiStatus = ref<TownAiStatus | null>(null)
  const uiTheme = ref<TownUiTheme>(loadUiTheme())
  const onboardingDismissed = ref<boolean>(loadOnboardingDismissed())
  const diceCheckOpen = ref(false)
  const diceCheckTarget = ref<{ targetType: 'npc' | 'object' | 'scene'; targetId: string; name: string }>({
    targetType: 'scene',
    targetId: 'town_square',
    name: '',
  })
  const endingModalOpen = ref(false)
  const worldForgeOpen = ref(false)
  const aiSetupOpen = ref(false)
  const nearbyInteractable = shallowRef<NearbyInteractable | null>(null)

  function setUiTheme(next: TownUiTheme) {
    uiTheme.value = next
    try {
      localStorage.setItem(UI_THEME_KEY, next)
    } catch {
      // Ignore storage errors
    }
  }

  function dismissOnboarding() {
    onboardingDismissed.value = true
    try {
      localStorage.setItem(ONBOARDING_KEY, '1')
    } catch {
      // Ignore storage errors
    }
  }

  function openDiceCheck(target?: { targetType: 'npc' | 'object' | 'scene'; targetId: string; name: string }) {
    if (target) {
      diceCheckTarget.value = target
    } else if (nearbyInteractable.value) {
      diceCheckTarget.value = {
        targetType: nearbyInteractable.value.targetType,
        targetId: nearbyInteractable.value.targetId,
        name: nearbyInteractable.value.name,
      }
    } else if (inspectedNpcId.value && activeTown.value) {
      const npc = activeTown.value.npcs.find((n) => n.id === inspectedNpcId.value)
      diceCheckTarget.value = {
        targetType: 'npc',
        targetId: inspectedNpcId.value,
        name: npc?.name || inspectedNpcId.value,
      }
    } else {
      diceCheckTarget.value = {
        targetType: 'scene',
        targetId: 'town_square',
        name: activeTown.value?.name || '',
      }
    }
    diceCheckOpen.value = true
  }

  const activeTownId = ref<string>('')
  const activeShareCode = ref<string>('')
  const activeTownState = ref<TownSaveData | null>(null)
  const selfPeerId = ref<string>('')
  const onlinePeers = ref<TownOnlinePeer[]>([])
  let roomWs: WebSocket | null = null
  let lastWsMoveSent = 0
  const selectedTool = ref<ToolId>('hoe')
  const buildMode = ref(false)
  const activeBrush = ref<SandboxBrush>('grass')
  const timeSpeed = ref<0 | 0.5 | 1 | 2>(1)
  const soundEnabled = ref(true)
  const bookOpen = ref(false)
  const trpgFeedOpen = ref(false)
  const hd2dPlacementRequest = ref<import('./types').TownPropKind | ''>('')
  const hd2dPlacementLabel = ref('')
  const mapTemplates = ref<import('./types').TownMapTemplate[]>([])
  const activeBookTab = ref<BookTab>('bag')
  const fishingOpen = ref(false)
  const mineOpen = ref(false)
  const lastMineReport = ref<{
    floor: number
    loot: Record<string, number>
    eventCode: string
    bonusGold: number
  } | null>(null)
  const activeNpcId = ref<string | null>(null)
  const portraitPackCache = new Map<string, Record<string, string>>()
  const dialogueSending = ref(false)
  const dialogueHistory = ref<Record<string, DialogueMessage[]>>({})
  const pendingContract = ref<PendingContractOffer | null>(null)
  const toastMessage = ref('')
  const sceneVersion = ref(0)
  const floatingEvents = ref<FloatingFeedback[]>([])
  let feedbackSeq = 1
  let toastTimer: number | null = null

  // --- v2 Living World Theater, Camera, Inspector & God Director state ---
  const isRunning = ref(true)
  const tickInFlight = ref(false)
  const avatarMode = ref(false)
  const followedNpcId = ref<string | null>(null)
  const inspectedNpcId = ref<string | null>(null)
  const godDirectorOpen = ref(false)
  const worldIntroOpen = ref(false)
  const creditsOpen = ref(false)
  const sandboxNpcId = ref<string | null>(null)
  const sandboxDisguise = ref('')
  const sandboxSending = ref(false)
  const sandboxMessages = ref<Array<{ id: string; role: 'user' | 'assistant'; text: string; innerThought?: string }>>([])
  const activeStageTurn = ref<{
    eventId: string
    speakerId: string
    speakerName: string
    roleTitle: string
    listenerId?: string
    listenerName?: string
    action?: string
    locationId: string
    speech: string
    innerThought: string
    timeText: string
    day: number
  } | null>(null)
  const activeBubbleMap = ref<Record<string, { speech: string; innerThought: string; isPrimary: boolean; expiresAt: number }>>({})
  const overlayAnchors = shallowRef<OverlayAnchor[]>([])
  const minimapDots = shallowRef<MinimapEntityDot[]>([])
  const hd2dMinimapUrl = ref('')
  const cameraViewportNorm = shallowRef<CameraViewportNorm>({ x: 0, y: 0, w: 1, h: 1, zoom: 1 })
  const cameraCommand = ref<{
    seq: number
    kind: 'zoom_in' | 'zoom_out' | 'reset' | 'focus_npc' | 'pan_norm'
    npcId?: string
    nx?: number
    ny?: number
  } | null>(null)
  const wardrobe = ref<TownWardrobeItem[]>([])
  const assetLibraryItems = ref<TownLibraryItem[]>([])
  const assetPacks = ref<TownAssetPackSummary[]>([])

  async function refreshAssetLibrary() {
    try {
      const res = await fetchAssetLibraryOnServer()
      if (res.ok) {
        assetLibraryItems.value = res.items || []
        assetPacks.value = res.packs || []
      }
    } catch {
      // Ignore offline
    }
  }

  async function uploadLibraryAsset(payload: {
    category: 'building' | 'prop' | 'terrain' | 'character'
    name: string
    file: Blob
    propKind?: string
  }) {
    try {
      const res = await addLibraryAssetOnServer(payload)
      if (res.ok) {
        await refreshAssetLibrary()
        townSound.sealContract()
        notify(copy.value.v4.libraryAddedToast)
      } else {
        notify(copy.value.v4.uploadFailedToast)
      }
      return res
    } catch {
      notify(copy.value.v4.uploadFailedToast)
      return { ok: false }
    }
  }

  async function removeLibraryAsset(itemId: string) {
    const res = await deleteLibraryAssetOnServer(itemId)
    if (res.ok) {
      await refreshAssetLibrary()
      townSound.click()
    }
    return res
  }

  async function importAssetPackFile(file: File) {
    try {
      const res = await importAssetPackOnServer(file)
      if (res.ok) {
        await refreshAssetLibrary()
        townSound.sealContract()
        notify(copy.value.v4.packImportedToast(res.pack?.name || file.name))
      } else {
        notify(copy.value.v4.packImportFailedToast)
      }
      return res
    } catch {
      notify(copy.value.v4.packImportFailedToast)
      return { ok: false }
    }
  }
  const dfImportOpen = ref(false)
  const replayMode = ref(false)
  const replayIndex = ref(0)
  const avatarSpriteUrl = ref('')
  const sidePanelCollapsed = ref(true)
  const uiScale = ref<number>(loadUiScale())

  function setUiScale(next: number) {
    const clamped = Math.round(Math.max(0.75, Math.min(1.35, next)) * 100) / 100
    uiScale.value = clamped
    try {
      localStorage.setItem(UI_SCALE_KEY, String(clamped))
    } catch {
      // Ignore storage errors
    }
  }
  let cameraCmdSeq = 0
  let simLoopTimer: number | null = null
  const bubbleTimers: number[] = []

  const activeTown = computed<TownSaveData | null>(() => {
    if (activeTownState.value) return activeTownState.value
    return saves.value.find(s => s.id === activeTownId.value) ?? null
  })

  const activeNpc = computed<TownNpc | null>(() => {
    if (!activeTown.value || !activeNpcId.value) return null
    return activeTown.value.npcs.find(n => n.id === activeNpcId.value) ?? null
  })

  const currentQuest = computed<TownQuest | null>(() => {
    const quests = activeTown.value?.quests ?? []
    return quests.find(q => !q.completed) ?? null
  })

  function itemLabel(itemId: string): string {
    const fromTheme = activeTown.value?.themeLabels?.items?.[itemId]
    if (fromTheme) return fromTheme
    return copy.value.items[itemId] ?? itemId
  }

  function itemIconName(itemId: string): string {
    const map: Record<string, string> = {
      seed_wheat: 'seed',
      seed_berry: 'seed',
      wheat: 'wheat',
      berry: 'berry',
      bread: 'bread',
      ale: 'ale',
      grilled_fish: 'dish',
      carp_feast: 'dish',
      wood: 'wood',
      iron_ore: 'ore',
      silver_ore: 'ore',
      crystal: 'crystal',
      steel_ingot: 'ingot',
      river_fish: 'fish',
      golden_carp: 'fish',
      fence: 'fence',
      brew_barrel: 'barrel',
      lamp: 'lamp',
      flower_pot: 'pot',
      shop_stall: 'stall',
    }
    return map[itemId] ?? 'bag'
  }

  function landmarkLabel(key: string): string {
    const fromTheme = activeTown.value?.themeLabels?.landmarks?.[key]
    if (fromTheme) return fromTheme
    return copy.value.structures[key] ?? key
  }

  function npcRoleLabel(npc: TownNpc): string {
    return npc.roleTitle || copy.value.roles[npc.roleKey] || npc.roleKey
  }

  function npcPersonalityText(npc: TownNpc): string {
    return npc.personality || copy.value.personalities[npc.personalityKey] || ''
  }

  function notify(msg: string) {
    toastMessage.value = msg
    if (toastTimer !== null) window.clearTimeout(toastTimer)
    toastTimer = window.setTimeout(() => {
      toastMessage.value = ''
    }, 3600)
  }

  function pushFloating(tx: number, ty: number, text: string, color = '#fff7d6') {
    floatingEvents.value.push({ id: feedbackSeq++, tx, ty, text, color })
    if (floatingEvents.value.length > 24) floatingEvents.value.shift()
  }

  let persistTimer: number | null = null
  let lastSceneVisualSig = ''

  function buildSceneVisualSig(town: TownSaveData): string {
    const npcSig = (town.npcs ?? [])
      .map((n) => `${n.id}:${n.spriteSheetUrl || ''}`)
      .join(',')
    const propSig = (town.decorProps ?? [])
      .map((p) => `${p.id}:${p.kind || ''}:${Math.round(p.x)}:${Math.round(p.y)}:${p.rotY || 0}:${p.zoneId || ''}`)
      .join(',')
    return [
      town.id,
      town.themeId || '',
      town.seed || '',
      town.hd2dTopology || '',
      town.activeZoneId || 'main',
      town.scenarioKind || '',
      town.battleRoyale?.tideRing ?? '',
      town.werewolfGame?.round ?? '',
      town.werewolfGame?.phase ?? '',
      npcSig,
      propSig,
    ].join('|')
  }

  function schedulePersistSaves(immediate = false) {
    if (persistTimer !== null) {
      window.clearTimeout(persistTimer)
      persistTimer = null
    }
    const flush = () => {
      // Only mirror recent 3 saves locally to avoid multi-megabyte JSON.stringify stutter on every dialogue tick
      const compact = saves.value.slice(0, 3)
      writePersistedSaves(compact)
    }
    if (immediate) {
      flush()
      return
    }
    persistTimer = window.setTimeout(() => {
      persistTimer = null
      const ric = (window as unknown as { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => void }).requestIdleCallback
      if (typeof ric === 'function') {
        ric(flush, { timeout: 2000 })
      } else {
        flush()
      }
    }, 3000)
  }

  function persistLocalMirror(town: TownSaveData | null, immediate = false) {
    if (!town) return
    const idx = saves.value.findIndex(s => s.id === town.id)
    if (idx >= 0) saves.value[idx] = town
    else saves.value.unshift(town)
    // When server is online, defer localStorage mirror to idle background so dialogue ticks never block main thread
    if (!serverOnline.value || immediate) {
      schedulePersistSaves(immediate)
    } else {
      schedulePersistSaves(false)
    }
  }

  function applyCachedPortraits(town: TownSaveData | null) {
    if (!town) return
    const map = portraitPackCache.get(town.themeId || 'mistbrook')
    if (!map) return
    for (const npc of town.npcs) {
      const url = map[npc.id]
      if (url && !npc.avatarUrl) npc.avatarUrl = url
    }
  }

  async function hydrateArtPackPortraits(themeId: string) {
    // Original hd21 world packs embed exact bust portraits directly in world state
    if (
      themeId === 'qingyun'
      || themeId === 'mistbrook'
      || themeId === 'snow_village'
      || themeId === 'tropical_island'
    ) {
      return
    }
    if (portraitPackCache.has(themeId)) {
      applyCachedPortraits(activeTownState.value)
      return
    }
    try {
      const resp = await fetch(`/v2-assets/town-assets/${encodeURIComponent(themeId)}/manifest.json`)
      if (!resp.ok) return
      const manifest = (await resp.json()) as { slots?: Record<string, string> }
      const map: Record<string, string> = {}
      for (const [slotKey, url] of Object.entries(manifest.slots ?? {})) {
        if (slotKey.startsWith('portrait:')) {
          map[slotKey.slice('portrait:'.length)] = url
        }
      }
      portraitPackCache.set(themeId, map)
      applyCachedPortraits(activeTownState.value)
    } catch {
      // Optional pack not present
    }
  }

  function applyServerState(next: TownSaveData | null | undefined) {
    if (!next) return
    applyCachedPortraits(next)
    activeTownState.value = next
    activeTownId.value = next.id
    const serverAvatarSheet = next.playerProfile?.spriteSheetUrl || ''
    if (serverAvatarSheet && avatarSpriteUrl.value !== serverAvatarSheet) {
      avatarSpriteUrl.value = serverAvatarSheet
    }
    persistLocalMirror(next, false)
    const nextVisualSig = buildSceneVisualSig(next)
    if (nextVisualSig !== lastSceneVisualSig) {
      lastSceneVisualSig = nextVisualSig
      sceneVersion.value += 1
    }
  }

  function persist() {
    if (activeTown.value) {
      activeTown.value.updatedAt = Date.now()
      persistLocalMirror(activeTown.value, true)
    }
  }

  function bumpScene() {
    sceneVersion.value += 1
    persist()
  }

  function ensureStarterTown() {
    if (saves.value.length > 0) return
    const starter = generateTownFromSeed({
      id: 'town-mistbrook-official',
      name: copy.value.lobbyTownNameDefault,
      seed: 'MIST-2026',
      biome: 'valley',
      initialGazette: copy.value.initialGazette,
    })
    saves.value.push(starter)
    writePersistedSaves(saves.value)
  }

  async function refreshLobbyData() {
    try {
      const [themeList, serverSaves, books, cards] = await Promise.all([
        fetchTownThemes(),
        fetchTownSaves(),
        fetchDfLorebooks().catch(() => []),
        fetchDfCharacters().catch(() => []),
      ])
      serverOnline.value = true
      themes.value = themeList
      saveSummaries.value = serverSaves
      dfLorebooks.value = books
      dfCharacters.value = cards
    } catch {
      serverOnline.value = false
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
      saveSummaries.value = saves.value.map(s => ({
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
      initialProps?: Array<{ kind: import('./types').TownPropKind; label: string; imageUrl?: string; x: number; y: number }>
      mapMode?: 'preset' | 'procedural'
      assetPackId?: string
      storyteller?: TownStoryteller
      scenarioKind?: import('./types').TownScenarioKind
      hd2dTopology?: string
      mapTemplateId?: string
    },
  ): Promise<TownSaveData> {
    const cleanSeed = seed.trim() || randomSeedCode()
    const cleanName = name.trim() || copy.value.lobbyTownNameDefault
    if (serverOnline.value) {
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
        applyServerState(created)
        void hydrateArtPackPortraits(created.themeId || themeId)
        await refreshLobbyData()
        return created
      } catch {
        serverOnline.value = false
      }
    }
    const localTown = generateTownFromSeed({
      id: `town-${Date.now().toString(36)}`,
      name: cleanName,
      seed: cleanSeed,
      biome,
      initialGazette: copy.value.initialGazette,
    })
    localTown.themeId = themeId
    localTown.lorebookWorldIds = lorebookWorldIds
    if (options?.playerProfile) localTown.playerProfile = options.playerProfile
    if (options?.playStyle) {
      localTown.playStyle = options.playStyle
      localTown.sandboxEnabled = options.playStyle === 'sandbox'
    }
    applyServerState(localTown)
    void hydrateArtPackPortraits(themeId)
    return localTown
  }

  async function deleteTown(id: string) {
    if (serverOnline.value) {
      try {
        await deleteTownOnServer(id)
      } catch {
        // Fallback to local removal
      }
    }
    saves.value = saves.value.filter(s => s.id !== id)
    saveSummaries.value = saveSummaries.value.filter(s => s.id !== id)
    if (activeTownId.value === id) {
      activeTownId.value = ''
      activeTownState.value = null
    }
    writePersistedSaves(saves.value)
  }

  async function openTown(id: string, shareCode = ''): Promise<boolean> {
    activeShareCode.value = shareCode
    if (serverOnline.value || shareCode) {
      try {
        const remote = await fetchTownById(id, shareCode)
        serverOnline.value = true
        applyServerState(remote)
        void hydrateArtPackPortraits(remote.themeId || 'mistbrook')
        activeNpcId.value = null
        bookOpen.value = false
        fishingOpen.value = false
        mineOpen.value = false
        pendingContract.value = null
        connectRoomWs(remote.id, shareCode)
        return true
      } catch {
        if (shareCode) return false
      }
    }
    ensureStarterTown()
    const found = saves.value.find(s => s.id === id)
    if (!found) return false
    activeTownId.value = found.id
    activeTownState.value = found
    activeNpcId.value = null
    bookOpen.value = false
    pendingContract.value = null
    return true
  }

  function disconnectRoomWs() {
    if (roomWs) {
      roomWs.close()
      roomWs = null
    }
    onlinePeers.value = []
    selfPeerId.value = ''
  }

  function connectRoomWs(townId: string, shareCode = '') {
    disconnectRoomWs()
    if (typeof window === 'undefined' || !serverOnline.value) return
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const openSocket = (query: string) => {
      if (activeTownId.value && activeTownId.value !== townId) return
      const url = `${proto}//${window.location.host}/ws/town/${encodeURIComponent(townId)}${query}`
      try {
        const ws = new WebSocket(url)
        roomWs = ws
        ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(String(ev.data)) as Record<string, unknown>
            if (msg.type === 'welcome') {
              selfPeerId.value = String(msg.peerId || '')
              onlinePeers.value = Array.isArray(msg.peers) ? (msg.peers as TownOnlinePeer[]) : []
            } else if (msg.type === 'peers_updated') {
              onlinePeers.value = Array.isArray(msg.peers) ? (msg.peers as TownOnlinePeer[]) : []
            } else if (msg.type === 'peer_moved') {
              const pid = String(msg.peerId || '')
              const peer = onlinePeers.value.find(p => p.peerId === pid)
              if (peer) {
                peer.tx = Number(msg.tx ?? peer.tx)
                peer.ty = Number(msg.ty ?? peer.ty)
              }
            } else if (msg.type === 'state_sync' && msg.state && typeof msg.state === 'object') {
              applyServerState(msg.state as TownSaveData)
            }
          } catch {
            // Ignore malformed ws messages
          }
        }
      } catch {
        roomWs = null
      }
    }
    if (shareCode) {
      openSocket(`?share=${encodeURIComponent(shareCode)}`)
      return
    }
    void api<{ ok?: boolean; ticket?: string }>(`/town/saves/${encodeURIComponent(townId)}/ws-ticket`, { method: 'POST', body: '{}' })
      .then((res) => { openSocket(res?.ticket ? `?ticket=${encodeURIComponent(res.ticket)}` : '') })
      .catch(() => { openSocket('') })
  }

  function broadcastLocalMove(tx: number, ty: number) {
    if (!roomWs || roomWs.readyState !== WebSocket.OPEN) return
    const now = Date.now()
    if (now - lastWsMoveSent < 140) return
    lastWsMoveSent = now
    roomWs.send(JSON.stringify({ type: 'move', tx, ty }))
  }

  function handleCommandFeedback(res: TownCommandResult, tx?: number, ty?: number) {
    const p = res.params ?? {}
    if (res.questsCompleted && res.questsCompleted.length > 0) {
      const q = res.questsCompleted[0]
      townSound.sealContract()
      notify(copy.value.questCompletedToast(q.title, q.rewardGold))
      return
    }
    if (!res.ok) {
      if (res.code === 'trust_too_low') {
        notify(copy.value.bondTrustLowToast(Number(p.required || 55)))
        return
      }
      const errMap: Record<string, string> = {
        no_stamina: copy.value.toasts.noStamina,
        need_seed: copy.value.toasts.needSeed,
        need_soil: copy.value.toasts.needSoil,
        cannot_plant_here: copy.value.toasts.cannotPlantHere,
        blocked_tile: copy.value.toasts.blockedTile,
        not_enough_gold: copy.value.toasts.notEnoughGold,
        not_enough_items: copy.value.toasts.notEnoughItems,
      }
      if (errMap[res.code]) notify(errMap[res.code])
      return
    }

    const ptX = Number(p.tx ?? tx ?? activeTown.value?.playerTx ?? 7)
    const ptY = Number(p.ty ?? ty ?? activeTown.value?.playerTy ?? 11)

    switch (res.code) {
      case 'harvested': {
        const label = itemLabel(String(p.itemId || 'wheat'))
        const qty = Number(p.qty || 2)
        townSound.harvest()
        notify(copy.value.toasts.harvested(label, qty))
        pushFloating(ptX, ptY, `+${qty} ${label}`, '#a7f3d0')
        break
      }
      case 'tilled':
        townSound.till()
        notify(copy.value.toasts.tilled)
        pushFloating(ptX, ptY, '-4', '#f3d19c')
        break
      case 'watered':
        townSound.water()
        notify(copy.value.toasts.watered)
        pushFloating(ptX, ptY, '+H2O', '#93c5fd')
        break
      case 'planted':
        townSound.place()
        pushFloating(ptX, ptY, '+1', '#bbf7d0')
        break
      case 'placed': {
        const label = itemLabel(String(p.itemId || ''))
        townSound.place()
        notify(copy.value.toasts.placed(label))
        pushFloating(ptX, ptY, `+ ${label}`, '#ffe08a')
        break
      }
      case 'sold':
        townSound.coin()
        notify(copy.value.toasts.sold(itemLabel(String(p.itemId || '')), Number(p.gold || 0)))
        break
      case 'bought':
        townSound.coin()
        notify(copy.value.toasts.bought(itemLabel(String(p.itemId || '')), Number(p.gold || 0)))
        break
      case 'crafted':
        townSound.harvest()
        notify(copy.value.toasts.crafted(itemLabel(String(p.itemId || 'ale'))))
        break
      case 'ate_food': {
        townSound.harvest()
        const base = copy.value.toasts.recoveredStamina(Number(p.amount || 20))
        notify(p.diminished ? `${base}${copy.value.foodDiminishedHint}` : base)
        break
      }
      case 'gifted':
        townSound.harvest()
        notify(copy.value.toasts.gifted(String(p.npcName || '')))
        pushFloating(ptX, ptY, '+10', '#fda4af')
        break
      case 'caravan_won':
        townSound.sealContract()
        notify(copy.value.caravanWonToast(Number(p.earned || 0), Number(p.playerBid || 0), Number(p.rivalBid || 0)))
        break
      case 'caravan_lost':
        townSound.click()
        notify(copy.value.caravanLostToast(Number(p.playerBid || 0), Number(p.rivalBid || 0)))
        break
      case 'project_finished':
        townSound.sealContract()
        notify(copy.value.projectCompletedBadge(String(p.customName || '')))
        break
      case 'project_contributed':
        townSound.place()
        break
      case 'fished': {
        const label = itemLabel(String(p.itemId || 'river_fish'))
        const qty = Number(p.qty || 1)
        townSound.water()
        if (p.perfect) {
          notify(copy.value.fishingPerfectToast(label, qty))
          pushFloating(ptX, ptY, `+${qty} ${label}`, '#fde047')
        } else {
          notify(copy.value.fishedToast(label))
          pushFloating(ptX, ptY, `+1 ${label}`, '#93c5fd')
        }
        break
      }
      case 'mined': {
        const label = itemLabel(String(p.itemId || 'iron_ore'))
        const qty = Number(p.qty || 1)
        townSound.till()
        notify(copy.value.minedToast(label, qty))
        pushFloating(ptX, ptY, `+${qty} ${label}`, '#fcd34d')
        break
      }
      case 'mine_explored': {
        const floor = Number(p.floor || 1)
        const loot = (p.loot ?? {}) as Record<string, number>
        const eventCode = String(p.eventCode || 'vein_normal')
        const bonusGold = Number(p.bonusGold || 0)
        lastMineReport.value = { floor, loot, eventCode, bonusGold }
        const lootText = Object.entries(loot)
          .map(([k, v]) => `${itemLabel(k)}×${v}`)
          .join(' · ')
        if (bonusGold > 0) townSound.coin()
        else townSound.till()
        notify(copy.value.mineReportToast(floor, lootText, bonusGold))
        break
      }
      case 'shelf_listed': {
        const label = itemLabel(String(p.itemId || ''))
        townSound.place()
        notify(copy.value.shopListedToast(label, Number(p.qty || 1), Number(p.price || 0)))
        break
      }
      case 'shelf_removed':
        townSound.click()
        break
      case 'shop_settled': {
        const soldCount = Number(p.soldCount || 0)
        const earned = Number(p.earned || 0)
        const repDelta = Number(p.repDelta || 0)
        if (soldCount > 0) {
          townSound.coin()
          notify(copy.value.shopSettledToast(soldCount, earned, repDelta))
        } else {
          townSound.click()
          notify(copy.value.shopSettledEmptyToast)
        }
        break
      }
      case 'festival_judged': {
        const won = Boolean(p.won)
        const prize = Number(p.prize || 0)
        const pScore = Number(p.playerScore || 0)
        const rScore = Number(p.rivalScore || 0)
        townSound.sealContract()
        notify(
          won
            ? copy.value.festivalWonToast(prize, pScore, rScore)
            : copy.value.festivalLostToast(prize, pScore, rScore),
        )
        break
      }
      case 'bond_upgraded': {
        const bondKey = String(p.bond || 'best_friend')
        const bondLabel = copy.value.bondLabels[bondKey] ?? bondKey
        townSound.sealContract()
        notify(copy.value.bondUpgradedToast(String(p.npcName || ''), bondLabel))
        break
      }
      case 'god_event_applied': {
        const rawKind = String(p.eventKind || '')
        const cardTitle = copy.value.v2.godEventCards.find((c) => c.kind === rawKind)?.title
        const legacyLabel = copy.value.godEvents[rawKind as keyof typeof copy.value.godEvents]
        const label = cardTitle || legacyLabel || rawKind
        townSound.sealContract()
        notify(copy.value.godEventToast(label))
        break
      }
      case 'tool_upgraded':
        townSound.sealContract()
        notify(copy.value.toolUpgradedToast(Number(p.level || 2)))
        break
      case 'mail_claimed':
        townSound.coin()
        notify(copy.value.mailboxClaimedToast(Number(p.gold || 0)))
        break
      case 'contract_signed':
        townSound.sealContract()
        notify(copy.value.contractSignedNotice(String(p.npcName || '')))
        break
      case 'new_day':
        if (Number(p.payout || 0) > 0) townSound.coin()
        else townSound.harvest()
        notify(copy.value.toasts.newDay(Number(p.day || 1), Number(p.payout || 0)))
        break
      case 'weather_changed':
      case 'sandbox_painted':
      case 'sandbox_placed':
      case 'sandbox_cleared':
        townSound.place()
        break
    }
  }

  async function dispatchCommand(command: Record<string, unknown>, tx?: number, ty?: number): Promise<boolean> {
    const town = activeTown.value
    if (!town) return false
    if (serverOnline.value) {
      try {
        const res = await sendTownCommand(town.id, command, activeShareCode.value)
        if (res.state) applyServerState(res.state)
        handleCommandFeedback(res, tx, ty)
        return res.ok
      } catch {
        serverOnline.value = false
      }
    }
    return false
  }

  function setSoundEnabled(next: boolean) {
    soundEnabled.value = next
    townSound.enabled = next
  }

  function openBook(tab: BookTab) {
    townSound.pageFlip()
    activeNpcId.value = null
    activeBookTab.value = tab
    bookOpen.value = true
    if (tab === 'residents' || tab === 'system') {
      void refreshDfBridges()
    }
  }

  function closeOverlays() {
    bookOpen.value = false
    fishingOpen.value = false
    mineOpen.value = false
    activeNpcId.value = null
    pendingContract.value = null
    godDirectorOpen.value = false
    worldIntroOpen.value = false
    dfImportOpen.value = false
    diceCheckOpen.value = false
    worldForgeOpen.value = false
    aiSetupOpen.value = false
    endingModalOpen.value = false
  }

  function selectTool(tool: ToolId) {
    townSound.click()
    selectedTool.value = tool
    buildMode.value = tool.startsWith('build_')
  }

  function toggleBuildMode() {
    townSound.click()
    buildMode.value = !buildMode.value
    if (buildMode.value && !selectedTool.value.startsWith('build_')) {
      selectedTool.value = 'build_fence'
    } else if (!buildMode.value && selectedTool.value.startsWith('build_')) {
      selectedTool.value = 'hoe'
    }
  }

  function getItemQty(itemId: string): number {
    return activeTown.value?.inventory.find(i => i.id === itemId)?.quantity ?? 0
  }

  function isTileBlockedByStructure(town: TownSaveData, tx: number, ty: number): boolean {
    return town.structures.some(
      s => tx >= s.tx && tx < s.tx + s.width && ty >= s.ty && ty < s.ty + s.height,
    )
  }

  function isWalkable(tx: number, ty: number): boolean {
    const town = activeTown.value
    if (!town) return false
    if (tx < 0 || ty < 0 || tx >= town.width || ty >= town.height) return false
    const kind = town.tiles[tileIndex(tx, ty, town.width)]
    if (kind === 'water') return false
    if (isTileBlockedByStructure(town, tx, ty)) return false
    return true
  }

  function setPlayerTile(tx: number, ty: number) {
    if (!activeTown.value) return
    if (activeTown.value.playerTx !== tx || activeTown.value.playerTy !== ty) {
      activeTown.value.playerTx = tx
      activeTown.value.playerTy = ty
      broadcastLocalMove(tx, ty)
    }
  }

  function canPlaceAt(tx: number, ty: number): boolean {
    const town = activeTown.value
    if (!town) return false
    if (tx < 1 || ty < 1 || tx >= town.width - 1 || ty >= town.height - 1) return false
    if (tx === town.playerTx && ty === town.playerTy) return false
    const tile = town.tiles[tileIndex(tx, ty, town.width)]
    if (tile === 'water' || tile === 'bridge') return false
    if (isTileBlockedByStructure(town, tx, ty)) return false
    if (town.crops[`${tx},${ty}`]) return false
    return true
  }

  function interactTile(tx: number, ty: number) {
    const town = activeTown.value
    if (!town) return
    if (town.sandboxEnabled) {
      void dispatchCommand({ type: 'sandbox_brush', tx, ty, brush: activeBrush.value }, tx, ty)
      return
    }
    const npc = town.npcs.find(n => n.tx === tx && n.ty === ty)
    if (npc) {
      openDialogue(npc.id)
      return
    }
    const board = town.structures.find(s => s.kind === 'notice_board' && s.tx === tx && s.ty === ty)
    if (board) {
      openBook('market')
      return
    }
    const mine = town.structures.find(
      s => s.kind === 'mine_entrance' && tx >= s.tx && tx < s.tx + s.width && ty >= s.ty && ty < s.ty + s.height,
    )
    if (mine) {
      townSound.pageFlip()
      mineOpen.value = true
      return
    }
    const tile = town.tiles[tileIndex(tx, ty, town.width)]
    if (tile === 'water' && !selectedTool.value.startsWith('build_')) {
      townSound.water()
      fishingOpen.value = true
      return
    }
    void dispatchCommand({ type: 'interact_tile', tx, ty, tool: selectedTool.value }, tx, ty)
  }

  function advanceMinutes(deltaMinutes: number) {
    const town = activeTown.value
    if (!town || timeSpeed.value === 0) return
    town.minutesOfDay += deltaMinutes * timeSpeed.value
    if (town.minutesOfDay >= 1440) {
      void sleepToNextDay()
    }
  }

  function toggleWeather() {
    void dispatchCommand({ type: 'toggle_weather' })
  }

  async function sleepToNextDay() {
    await dispatchCommand({ type: 'sleep' })
  }

  function tradeItem(itemId: string, mode: 'buy' | 'sell') {
    void dispatchCommand({ type: 'trade', itemId, mode })
  }

  function craftAle() {
    void dispatchCommand({ type: 'craft' })
  }

  function craftRecipe(recipeId: string) {
    void dispatchCommand({ type: 'craft', recipeId })
  }

  async function completeFishing(perfect: boolean) {
    fishingOpen.value = false
    await dispatchCommand({ type: 'fish_complete', perfect })
  }

  async function exploreMine(floor: number) {
    await dispatchCommand({ type: 'mine_explore', floor })
  }

  function listOnShelf(itemId: string, qty: number, price: number) {
    void dispatchCommand({ type: 'shelf_list', itemId, qty, price })
  }

  function removeFromShelf(slotId: string) {
    void dispatchCommand({ type: 'shelf_remove', slotId })
  }

  function runShopTick() {
    void dispatchCommand({ type: 'shop_tick' })
  }

  function submitFestival(itemId: string) {
    void dispatchCommand({ type: 'festival_submit', itemId })
  }

  function deepenBond(npcId: string) {
    void dispatchCommand({ type: 'deepen_bond', npcId })
  }

  function triggerGodEvent(
    eventKind: 'festival_now' | 'caravan_now' | 'gold_rush' | 'blessing_rain' | 'anonymous_letter' | 'secret_rumor',
    customText = '',
  ) {
    void dispatchCommand({ type: 'god_event', eventKind, customText })
  }

  function clearBubbleTimers() {
    while (bubbleTimers.length > 0) {
      const id = bubbleTimers.pop()
      if (id !== undefined) window.clearTimeout(id)
    }
  }

  function stopSimulationLoop() {
    if (simLoopTimer !== null) {
      window.clearTimeout(simLoopTimer)
      simLoopTimer = null
    }
    clearBubbleTimers()
  }

  function playSpotlightEvent(ev: TownLiveEvent) {
    clearBubbleTimers()
    const turns = ev.turns ?? []
    if (turns.length === 0) return

    const showTurn = (idx: number) => {
      const t = turns[idx] as typeof turns[number] & { listenerId?: string; listenerName?: string; action?: string }
      if (!t) return
      const fallbackPartnerId = t.speakerId === ev.speakerAId ? ev.speakerBId : ev.speakerAId
      const resolvedListenerId = t.listenerId || fallbackPartnerId || ''
      const resolvedListenerName =
        t.listenerName || activeTown.value?.npcs.find((n) => n.id === resolvedListenerId)?.name || ''
      activeStageTurn.value = {
        eventId: ev.id,
        speakerId: t.speakerId,
        speakerName: t.speakerName,
        roleTitle: t.roleTitle || '',
        listenerId: resolvedListenerId,
        listenerName: resolvedListenerName,
        action: t.action || '',
        locationId: ev.locationId,
        speech: t.speech,
        innerThought: t.innerThought || '',
        timeText: ev.timeText,
        day: ev.day,
      }
      // Keep ONLY ONE active primary bark in world-space; listener gets compact reaction indicator (zero overlap!)
      const nextMap: Record<string, { speech: string; innerThought: string; isPrimary: boolean; expiresAt: number }> = {
        [t.speakerId]: {
          speech: t.speech,
          innerThought: t.innerThought || '',
          isPrimary: true,
          expiresAt: Date.now() + 8500,
        },
      }
      if (resolvedListenerId && resolvedListenerId !== t.speakerId) {
        nextMap[resolvedListenerId] = {
          speech: '',
          innerThought: '',
          isPrimary: false,
          expiresAt: Date.now() + 8500,
        }
      }
      activeBubbleMap.value = nextMap
    }

    // Clear stale bubbles from previous cast, show Turn 1 immediately, then step cleanly through every turn
    const turnIntervalMs = timeSpeed.value === 2 ? 2000 : timeSpeed.value === 0.5 ? 6400 : 3200
    activeBubbleMap.value = {}
    showTurn(0)
    for (let ti = 1; ti < turns.length; ti++) {
      bubbleTimers.push(window.setTimeout(() => showTurn(ti), turnIntervalMs * ti))
    }
  }

  function currentTickDelayMs(): number {
    if (timeSpeed.value === 2) return 4600
    if (timeSpeed.value === 0.5) return 18400
    return 9200
  }

  function scheduleNextTick(delayMs?: number) {
    if (simLoopTimer !== null) window.clearTimeout(simLoopTimer)
    if (!isRunning.value || !activeTown.value) return
    const waitMs = delayMs ?? currentTickDelayMs()
    simLoopTimer = window.setTimeout(() => {
      void triggerTickNow()
    }, waitMs)
  }

  function setSimulationSpeed(speed: 0.5 | 1 | 2) {
    timeSpeed.value = speed
    if (!isRunning.value) {
      isRunning.value = true
    }
    if (!tickInFlight.value) {
      scheduleNextTick(currentTickDelayMs())
    }
  }

  async function triggerTickNow() {
    const town = activeTown.value
    if (!town || tickInFlight.value) return
    tickInFlight.value = true
    try {
      const res = await stepTownTick(town.id, locale.value, activeShareCode.value)
      if (res.state) {
        applyServerState(res.state)
      }
      if (res.ok && res.event) {
        playSpotlightEvent(res.event)
        if (res.event.clueTitle) {
          notify(copy.value.v2.clueUnlockedToast(res.event.clueTitle))
        } else if (res.event.scenarioBeat) {
          const beatTxt = copy.value.v4.formatScenarioBeat(res.event.scenarioBeat)
          if (beatTxt) notify(beatTxt)
        }
      }
    } catch {
      // Offline or transient failure: pause gently without crashing UI
    } finally {
      tickInFlight.value = false
      if (isRunning.value) scheduleNextTick()
    }
  }

  function startSimulationLoop(initialDelayMs = 1400) {
    isRunning.value = true
    scheduleNextTick(initialDelayMs)
  }

  function toggleSimulation() {
    isRunning.value = !isRunning.value
    if (isRunning.value) {
      townSound.click()
      scheduleNextTick(1000)
    } else {
      if (simLoopTimer !== null) {
        window.clearTimeout(simLoopTimer)
        simLoopTimer = null
      }
    }
  }

  function toggleAvatarMode(force?: boolean) {
    const next = typeof force === 'boolean' ? force : !avatarMode.value
    avatarMode.value = next
    if (next) {
      followedNpcId.value = null
      notify(copy.value.v2.avatarModeToastOn)
    } else {
      notify(copy.value.v2.avatarModeToastOff)
    }
    townSound.click()
  }

  function inspectNpc(npcId: string | null, follow = true) {
    inspectedNpcId.value = npcId
    if (npcId) {
      sidePanelCollapsed.value = false
    }
    if (npcId && follow) {
      followedNpcId.value = npcId
      cameraCommand.value = { seq: ++cameraCmdSeq, kind: 'focus_npc', npcId }
    } else if (!npcId) {
      followedNpcId.value = null
    }
  }

  function toggleFollowNpc(npcId: string) {
    if (followedNpcId.value === npcId) {
      followedNpcId.value = null
    } else {
      followedNpcId.value = npcId
      cameraCommand.value = { seq: ++cameraCmdSeq, kind: 'focus_npc', npcId }
    }
  }

  function requestCamera(kind: 'zoom_in' | 'zoom_out' | 'reset') {
    if (kind === 'reset') followedNpcId.value = null
    cameraCommand.value = { seq: ++cameraCmdSeq, kind }
  }

  function panCameraToNorm(nx: number, ny: number) {
    followedNpcId.value = null
    cameraCommand.value = {
      seq: ++cameraCmdSeq,
      kind: 'pan_norm',
      nx: Math.max(0, Math.min(1, nx)),
      ny: Math.max(0, Math.min(1, ny)),
    }
  }

  async function refreshWardrobe() {
    try {
      wardrobe.value = await fetchTownWardrobe()
    } catch {
      // Ignore offline
    }
  }

  function enterReplayMode() {
    const hist = activeTown.value?.timelineHistory ?? []
    if (hist.length === 0) {
      notify(copy.value.v2.replayEmpty)
      return
    }
    if (isRunning.value) toggleSimulation()
    replayMode.value = true
    replayIndex.value = hist.length - 1
    scrubReplay(replayIndex.value)
  }

  function exitReplayMode() {
    replayMode.value = false
  }

  function scrubReplay(idx: number) {
    const hist = activeTown.value?.timelineHistory ?? []
    if (hist.length === 0) return
    const clamped = Math.max(0, Math.min(hist.length - 1, idx))
    replayIndex.value = clamped
    const frame = hist[clamped]
    if (frame?.event) {
      playSpotlightEvent(frame.event)
    }
  }

  async function forkCurrentTimeline(newName = ''): Promise<string | null> {
    const town = activeTown.value
    if (!town) return null
    try {
      const res = await forkTownTimeline(town.id, newName)
      if (res.ok && res.town) {
        await refreshLobbyData()
        townSound.sealContract()
        notify(copy.value.v2.forkedToast(res.town.name))
        return res.town.id
      }
    } catch {
      // Ignore offline
    }
    return null
  }

  async function uploadCustomSpriteFile(file: File) {
    return uploadCustom21FrameSprite(file)
  }

  function updateProjectionFrame(
    anchors: OverlayAnchor[],
    dots: MinimapEntityDot[],
    viewport: CameraViewportNorm,
  ) {
    overlayAnchors.value = anchors
    minimapDots.value = dots
    cameraViewportNorm.value = viewport
  }

  async function sendWhisper(npcId: string, text: string) {
    const clean = text.trim()
    if (!clean) return false
    const ok = await dispatchCommand({ type: 'whisper', npcId, text: clean })
    if (ok) {
      const npc = activeTown.value?.npcs.find((n) => n.id === npcId)
      townSound.sealContract()
      notify(copy.value.v2.whisperSentToast(npc?.name || npcId))
      return true
    }
    return false
  }

  async function updateNpcProfile(
    npcId: string,
    patch: {
      name?: string
      roleTitle?: string
      personality?: string
      greeting?: string
      avatarUrl?: string
      spriteSheetUrl?: string
    },
  ) {
    const ok = await dispatchCommand({ type: 'update_npc_profile', npcId, ...patch })
    if (ok) {
      const npc = activeTown.value?.npcs.find((n) => n.id === npcId)
      townSound.click()
      sceneVersion.value += 1
      notify(copy.value.v2.profileSavedToast(npc?.name || npcId))
      return true
    }
    return false
  }

  async function updatePlayerProfile(patch: {
    name?: string
    avatarUrl?: string
    spriteSheetUrl?: string
  }) {
    if (patch.spriteSheetUrl !== undefined) {
      avatarSpriteUrl.value = patch.spriteSheetUrl
    }
    if (activeTown.value?.playerProfile) {
      if (patch.name) activeTown.value.playerProfile.name = patch.name
      if (patch.avatarUrl) activeTown.value.playerProfile.avatarUrl = patch.avatarUrl
      if (patch.spriteSheetUrl) activeTown.value.playerProfile.spriteSheetUrl = patch.spriteSheetUrl
    }
    const ok = await dispatchCommand({ type: 'update_player_profile', ...patch })
    if (ok) {
      townSound.sealContract()
      sceneVersion.value += 1
      return true
    }
    persist()
    sceneVersion.value += 1
    return false
  }

  async function uploadCustomPortraitFile(file: File): Promise<string | null> {
    try {
      const res = await uploadCustomPortrait(file)
      return res.ok ? res.portraitUrl : null
    } catch {
      return null
    }
  }

  function openSandboxChat(npcId: string) {
    sandboxNpcId.value = npcId
    if (!sandboxDisguise.value) {
      sandboxDisguise.value = copy.value.v2.sandboxDisguises[0] || 'Traveler'
    }
    sandboxMessages.value = []
    godDirectorOpen.value = true
    townSound.pageFlip()
  }

  async function sendSandboxMessage(text: string) {
    const town = activeTown.value
    const npcId = sandboxNpcId.value
    const clean = text.trim()
    if (!town || !npcId || !clean || sandboxSending.value) return
    sandboxSending.value = true
    const history = sandboxMessages.value.map((m) => ({ role: m.role, content: m.text }))
    sandboxMessages.value.push({ id: `sb-u-${Date.now()}`, role: 'user', text: clean })
    try {
      const res = await sendTownSandboxChat(
        town.id,
        {
          npcId,
          disguise: sandboxDisguise.value || copy.value.v2.sandboxDisguises[0] || 'Traveler',
          message: clean,
          history,
          language: locale.value,
        },
        activeShareCode.value,
      )
      if (res.ok) {
        sandboxMessages.value.push({
          id: `sb-a-${Date.now()}`,
          role: 'assistant',
          text: res.reply,
          innerThought: res.innerThought || undefined,
        })
      }
    } finally {
      sandboxSending.value = false
    }
  }

  function speakNpcLine(text: string) {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return
    try {
      window.speechSynthesis.cancel()
      const utter = new SpeechSynthesisUtterance(text.replace(/["“”]/g, ''))
      utter.lang = locale.value === 'zh-CN' ? 'zh-CN' : 'en-US'
      utter.rate = 1.02
      window.speechSynthesis.speak(utter)
    } catch {
      // Ignore unsupported speech synthesis environments
    }
  }

  function eatBerry(itemId = 'berry') {
    void dispatchCommand({ type: 'eat', itemId })
  }

  function dismissWelcome() {
    if (activeTown.value?.welcomeBanner) {
      activeTown.value.welcomeBanner.dismissed = true
    }
    void dispatchCommand({ type: 'dismiss_welcome' })
  }

  function submitCaravanBid(unitPrice: number) {
    void dispatchCommand({ type: 'caravan_bid', unitPrice })
  }

  function contributeProject(customName: string) {
    void dispatchCommand({ type: 'project_contribute', wood: 4, gold: 40, customName })
  }

  function upgradeTools() {
    void dispatchCommand({ type: 'upgrade_tool' })
  }

  function claimMail(mailId: string) {
    void dispatchCommand({ type: 'claim_mail', mailId })
  }

  async function updateShareStatus(disable = false) {
    const town = activeTown.value
    if (!town) return
    try {
      const res = await toggleTownShareCode(town.id, disable)
      if (res.state) applyServerState(res.state)
      townSound.click()
    } catch {
      // Ignore if offline
    }
  }

  async function copyShareLink() {
    const town = activeTown.value
    if (!town?.shareCode || typeof window === 'undefined') return
    const url = `${window.location.origin}${window.location.pathname}#/town/play/${encodeURIComponent(town.id)}?share=${encodeURIComponent(town.shareCode)}`
    try {
      await navigator.clipboard.writeText(url)
      townSound.coin()
      notify(copy.value.shareCopiedToast)
    } catch {
      notify(url)
    }
  }

  async function exportNpcCard(npcId: string) {
    const town = activeTown.value
    if (!town) return
    try {
      const res = await exportNpcToDfCard(town.id, npcId)
      const blob = new Blob([JSON.stringify(res.card, null, 2)], { type: 'application/json' })
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `${String(res.card.character_name || npcId)}.df-character.json`
      a.click()
      URL.revokeObjectURL(a.href)
      townSound.sealContract()
      notify(copy.value.exportNpcToast(String(res.card.character_name || npcId)))
    } catch {
      // Ignore offline
    }
  }

  function openDialogue(npcId: string) {
    const town = activeTown.value
    if (!town) return
    const npc = town.npcs.find(n => n.id === npcId)
    if (!npc) return
    townSound.pageFlip()
    bookOpen.value = false
    activeNpcId.value = npcId
    if (!dialogueHistory.value[npcId] || dialogueHistory.value[npcId].length === 0) {
      dialogueHistory.value[npcId] = [
        {
          id: `greet-${Date.now()}`,
          sender: 'npc',
          text: npc.greeting || copy.value.greetings[npc.greetingKey] || '',
          expression: npc.mood,
        },
      ]
    }
  }

  async function sendDialogue(text: string) {
    const town = activeTown.value
    const npc = activeNpc.value
    const clean = text.trim()
    if (!town || !npc || !clean || dialogueSending.value) return
    const list = dialogueHistory.value[npc.id] ?? []
    list.push({ id: `p-${Date.now()}`, sender: 'player', text: clean })
    dialogueHistory.value[npc.id] = [...list]
    dialogueSending.value = true

    try {
      if (serverOnline.value) {
        const res = await sendTownDialogue(
          town.id,
          {
            npcId: npc.id,
            message: clean,
            language: locale.value,
          },
          activeShareCode.value,
        )
        if (res.state) applyServerState(res.state)
        if (res.providerMode === 'llm' && res.reply) {
          dialogueHistory.value[npc.id] = [
            ...dialogueHistory.value[npc.id],
            {
              id: `n-${Date.now()}`,
              sender: 'npc',
              text: res.reply,
              expression: res.expression,
              badge: copy.value.dialogueAiBadgeLlm(res.model || 'LLM', res.loreHitCount),
            },
          ]
          townSound.click()
          if (res.proposeContract) draftContractForActiveNpc()
          return
        }
      }
    } catch {
      // Graceful fallback below
    } finally {
      dialogueSending.value = false
    }

    // Fallback structured local reply when no DF LLM provider is configured
    const lower = clean.toLowerCase()
    const wantName = itemLabel(npc.wantsItemId)
    const marketPrice = town.market.find(m => m.itemId === npc.wantsItemId)?.price ?? 35
    let reply = ''
    if (lower.includes('合作') || lower.includes('合同') || lower.includes('契约') || lower.includes('deal') || lower.includes('contract')) {
      reply = copy.value.npcReplies.contractPrompt(wantName, Math.round(marketPrice * 1.45))
    } else if (lower.includes('价') || lower.includes('卖') || lower.includes('钱') || lower.includes('price')) {
      reply = copy.value.npcReplies.priceInquiry(wantName, marketPrice)
    } else if (town.weather === 'rainy') {
      reply = copy.value.npcReplies.rainComment
    } else {
      const other = town.npcs.find(n => n.id !== npc.id)?.name ?? npc.name
      reply = copy.value.npcReplies.friendlyChat(other)
    }
    dialogueHistory.value[npc.id] = [
      ...dialogueHistory.value[npc.id],
      {
        id: `n-${Date.now() + 1}`,
        sender: 'npc',
        text: reply,
        expression: npc.mood,
        badge: copy.value.dialogueAiBadgeFallback,
      },
    ]
    townSound.click()
  }

  function giftActiveNpc() {
    const npc = activeNpc.value
    if (!npc) return
    void dispatchCommand({ type: 'gift', npcId: npc.id }, npc.tx, npc.ty)
  }

  function draftContractForActiveNpc() {
    const town = activeTown.value
    const npc = activeNpc.value
    if (!town || !npc) return
    townSound.pageFlip()
    const itemName = itemLabel(npc.wantsItemId)
    const marketPrice = town.market.find(m => m.itemId === npc.wantsItemId)?.price ?? 35
    const payout = Math.round(marketPrice * 1.45)
    pendingContract.value = {
      npcId: npc.id,
      npcName: npc.name,
      title: `${npc.name} · ${itemName}`,
      terms: `${npc.name} · ${itemName} (+${payout}G / day)`,
      dailyPayoutGold: payout,
      supplyItemId: npc.wantsItemId,
      supplyQtyPerDay: 1,
      days: 5,
    }
  }

  async function signPendingContract() {
    const offer = pendingContract.value
    if (!offer) return
    pendingContract.value = null
    const ok = await dispatchCommand({
      type: 'sign_contract',
      npcId: offer.npcId,
      title: offer.title,
      terms: offer.terms,
      dailyPayoutGold: offer.dailyPayoutGold,
      supplyItemId: offer.supplyItemId,
      days: offer.days,
    })
    if (!ok && activeTown.value) {
      const contract: TownContract = {
        id: `ct-${Date.now().toString(36)}`,
        npcId: offer.npcId,
        npcName: offer.npcName,
        title: offer.title,
        terms: offer.terms,
        dailyPayoutGold: offer.dailyPayoutGold,
        supplyItemId: offer.supplyItemId,
        supplyQtyPerDay: 1,
        daysRemaining: offer.days,
        signedDay: activeTown.value.day,
        status: 'active',
      }
      activeTown.value.contracts.unshift(contract)
      townSound.sealContract()
      bumpScene()
    }
  }

  async function toggleLorebookBinding(worldId: string) {
    const town = activeTown.value
    if (!town) return
    const cur = new Set(town.lorebookWorldIds ?? [])
    if (cur.has(worldId)) cur.delete(worldId)
    else cur.add(worldId)
    const nextIds = [...cur]
    try {
      const updated = await updateTownLorebooks(town.id, nextIds)
      applyServerState(updated)
      notify(copy.value.dfLorebooksSaved)
    } catch {
      town.lorebookWorldIds = nextIds
      persist()
    }
  }

  async function inviteDfCharacter(
    cardId: string,
    options?: { spriteSheetUrl?: string; customPortraitUrl?: string },
  ) {
    const town = activeTown.value
    if (!town) return false
    try {
      const res = await importDfCharacterToTown(town.id, cardId, options)
      if (res.state) applyServerState(res.state)
      if (res.ok && res.npc) {
        townSound.sealContract()
        notify(copy.value.dfImportCharacterDone(res.npc.name))
        return true
      }
    } catch {
      // Ignore if already imported
    }
    return false
  }

  function toggleSandbox() {
    void dispatchCommand({ type: 'toggle_sandbox' })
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

  async function runSkillCheck(payload: {
    targetType: 'npc' | 'object' | 'scene'
    targetId: string
    skill: TownSkillName
    approach?: string
  }) {
    if (!activeTown.value) return null
    const res = await performSkillCheckOnServer(activeTown.value.id, payload, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ending) endingModalOpen.value = true
    return res
  }

  async function submitAccusation(accusedNpcId: string, motiveNote = '') {
    if (!activeTown.value) return null
    const res = await resolveCaseOnServer(
      activeTown.value.id,
      { accusedNpcId, motiveNote },
      activeShareCode.value,
    )
    if (res.state) applyServerState(res.state)
    if (res.ok && res.ending) {
      diceCheckOpen.value = false
      endingModalOpen.value = true
      townSound.sealContract()
    }
    return res
  }

  async function saveTownCustomLore(entries: TownCustomLoreEntry[]) {
    if (!activeTown.value) return false
    const res = await saveCustomLoreOnServer(activeTown.value.id, entries)
    if (res.state) applyServerState(res.state)
    return Boolean(res.ok)
  }

  async function upgradeBuildingPlot(plotId: string) {
    if (!activeTown.value) return null
    const res = await upgradeBuildingPlotOnServer(activeTown.value.id, plotId)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      sceneVersion.value += 1
    } else if (res.code === 'not_enough_gold') {
      notify(copy.value.toasts.notEnoughGold)
    } else if (res.code === 'not_enough_wood') {
      notify(copy.value.toasts.notEnoughItems)
    }
    return res
  }

  async function replacePlotImage(plotId: string, file: Blob) {
    if (!activeTown.value) return null
    try {
      const res = await uploadPlotImageOnServer(activeTown.value.id, plotId, file)
      if (res.state) applyServerState(res.state)
      if (res.ok) {
        townSound.sealContract()
        sceneVersion.value += 1
        notify(copy.value.v4.plotImageUpdatedToast)
      } else {
        notify(copy.value.v4.uploadFailedToast)
      }
      return res
    } catch {
      notify(copy.value.v4.uploadFailedToast)
      return null
    }
  }

  async function clearPlotImage(plotId: string) {
    if (!activeTown.value) return null
    const res = await clearPlotImageOnServer(activeTown.value.id, plotId)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      sceneVersion.value += 1
      notify(copy.value.v4.plotImageClearedToast)
    }
    return res
  }

  async function generateTownArt(payload: {
    kind: 'portrait' | 'sprite21' | 'prop' | 'building' | 'map'
    prompt?: string
    styleHint?: string
    propKind?: import('./types').TownPropKind
    extraInstructions?: string
  }) {
    notify(copy.value.v4.artGenWorkingToast)
    try {
      const res = await generateTownArtOnServer(payload)
      if (!res.ok) {
        if (
          res.code === 'imagegen_not_configured'
          || res.code === 'imagegen_provider_missing'
          || res.code === 'imagegen_disabled'
        ) {
          notify(copy.value.v4.artGenNeedConfigToast)
        } else {
          notify(res.detail || copy.value.v4.artGenFailedToast)
        }
      } else {
        townSound.sealContract()
        notify(copy.value.v4.artGenSuccessToast)
      }
      return res
    } catch (err) {
      const code = err instanceof ApiError ? err.code : undefined
      if (
        code === 'imagegen_not_configured'
        || code === 'imagegen_provider_missing'
        || code === 'imagegen_disabled'
      ) {
        notify(copy.value.v4.artGenNeedConfigToast)
      } else {
        notify(err instanceof Error ? err.message : copy.value.v4.artGenFailedToast)
      }
      return { ok: false, code }
    }
  }

  async function saveCustomZoneMap(payload: {
    zoneId: string
    zoneName: string
    kind: 'overworld' | 'interior'
    imageBase64?: string
    tmj: Record<string, unknown>
    worldWidth: number
    worldHeight: number
  }) {
    if (!activeTown.value) return null
    const res = await saveZoneMapOnServer(activeTown.value.id, payload)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      sceneVersion.value += 1
      notify(copy.value.v4.forgeMapSavedToast)
    }
    return res
  }

  async function switchTownZone(zoneId: string) {
    if (!activeTown.value) return null
    const res = await switchZoneOnServer(activeTown.value.id, zoneId, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      sceneVersion.value += 1
    }
    return res
  }

  async function inviteTownVisitor(payload: { name: string; originTown?: string; note?: string }) {
    if (!activeTown.value) return null
    const res = await inviteVisitorOnServer(activeTown.value.id, payload, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ok) townSound.sealContract()
    return res
  }

  async function postTownBulletin(payload: { title: string; content: string; isAnonymous?: boolean; isRumor?: boolean }) {
    if (!activeTown.value) return null
    const res = await postBulletinOnServer(activeTown.value.id, payload, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      notify(copy.value.v4.bulletinPostedToast)
    }
    return res
  }

  async function changeStoryteller(storyteller: TownStoryteller) {
    if (!activeTown.value) return null
    const res = await setStorytellerOnServer(activeTown.value.id, storyteller)
    if (res.state) applyServerState(res.state)
    if (res.ok) townSound.click()
    return res
  }

  async function changeScenarioKind(scenarioKind: import('./types').TownScenarioKind) {
    if (!activeTown.value) return null
    const res = await setScenarioKindOnServer(activeTown.value.id, scenarioKind)
    if (res.state) applyServerState(res.state)
    if (res.ok) townSound.click()
    return res
  }

  async function confrontNpc(npcId: string, clueId: string) {
    if (!activeTown.value) return null
    const res = await confrontNpcOnServer(activeTown.value.id, { npcId, clueId }, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ok && res.record) {
      townSound.sealContract()
      const msg = copy.value.v4.confrontOutcomeLabels[res.record.outcome] || res.record.outcome
      notify(`${res.record.npcName}: ${msg}`)
    }
    return res
  }

  async function runCouncilAction(payload: { action: 'lobby' | 'next_phase' | 'reset'; candidateId?: string; targetNpcId?: string }) {
    if (!activeTown.value) return null
    const res = await runCouncilActionOnServer(activeTown.value.id, payload, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      if (payload.action === 'lobby') {
        notify(res.succeeded ? copy.value.v4.councilLobbySuccess : copy.value.v4.councilLobbyFail)
      }
    }
    return res
  }

  async function runRelicAction(payload: { action: 'trade' | 'steal' | 'ally'; targetNpcId?: string }) {
    if (!activeTown.value) return null
    const res = await runRelicActionOnServer(activeTown.value.id, payload, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      notify(res.succeeded ? copy.value.v4.relicActionSuccess : copy.value.v4.relicActionFail)
    } else if (res.code === 'not_enough_gold') {
      notify(copy.value.v4.relicNotEnoughGold)
    }
    return res
  }

  async function runWerewolfAction(payload: { action: 'next_phase' | 'toggle_hide' | 'reset'; targetNpcId?: string; hideRoles?: boolean }) {
    if (!activeTown.value) return null
    const res = await runWerewolfActionOnServer(activeTown.value.id, payload, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      sceneVersion.value += 1
    }
    return res
  }

  async function runBattleRoyaleAction(payload: { action: 'advance_ring' | 'reset' }) {
    if (!activeTown.value) return null
    const res = await runBattleRoyaleActionOnServer(activeTown.value.id, payload, activeShareCode.value)
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      sceneVersion.value += 1
    }
    return res
  }

  async function setSocialLink(payload: {
    action: 'possess' | 'unpossess' | 'follow' | 'unfollow' | 'appoint' | 'cancel_appointment'
    npcId?: string
    locationId?: string
    targetMinutes?: number
  }) {
    if (!activeTown.value) return null
    const res = await updateSocialLinkOnServer(activeTown.value.id, payload, activeShareCode.value)
    if (res.state) {
      applyServerState(res.state)
      if (payload.action === 'possess' && payload.npcId) {
        const target = res.state.npcs.find((n) => n.id === payload.npcId)
        if (target?.spriteSheetUrl) avatarSpriteUrl.value = target.spriteSheetUrl
        avatarMode.value = true
        notify(copy.value.v4.socialPossessedToast(target?.name || payload.npcId))
      } else if (payload.action === 'unpossess') {
        const homeSheet = res.state.playerProfile?.spriteSheetUrl
        if (homeSheet) avatarSpriteUrl.value = homeSheet
        notify(copy.value.v4.socialUnpossessedToast)
      } else if (payload.action === 'follow' && payload.npcId) {
        const target = res.state.npcs.find((n) => n.id === payload.npcId)
        avatarMode.value = true
        notify(copy.value.v4.socialFollowToast(target?.name || payload.npcId))
      } else if (payload.action === 'appoint') {
        notify(copy.value.v4.socialAppointToast)
      }
      sceneVersion.value += 1
    }
    return res
  }

  async function placeWorldProp(payload: {
    kind: import('./types').TownPropKind
    label: string
    imageUrl?: string
    x: number
    y: number
    rotY?: number
    scale?: number
  }) {
    if (!activeTown.value) return null
    const res = await mutateDecorPropOnServer(activeTown.value.id, { action: 'add', ...payload })
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      sceneVersion.value += 1
      notify(copy.value.v4.propPlacedToast)
    } else if (res.code === 'prop_too_close') {
      notify(copy.value.v4.propTooCloseToast)
    }
    return res
  }

  async function renameWorldProp(propId: string, label: string) {
    if (!activeTown.value || !label.trim()) return null
    const res = await mutateDecorPropOnServer(activeTown.value.id, {
      action: 'rename',
      id: propId,
      label: label.trim(),
    })
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      sceneVersion.value += 1
      notify(copy.value.v4.hd2dPropRenamedToast)
    }
    return res
  }

  async function removeWorldProp(propId: string) {
    if (!activeTown.value) return null
    const res = await mutateDecorPropOnServer(activeTown.value.id, { action: 'remove', id: propId })
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      sceneVersion.value += 1
    }
    return res
  }

  async function clearAllWorldProps() {
    if (!activeTown.value) return null
    const res = await mutateDecorPropOnServer(activeTown.value.id, { action: 'clear_all' })
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      sceneVersion.value += 1
      notify(copy.value.v4.hd2dTemplateClearedToast)
    }
    return res
  }

  async function refreshMapTemplates() {
    try {
      mapTemplates.value = await fetchMapTemplatesOnServer()
    } catch {
      // Offline fallback
    }
  }

  async function saveCurrentAsMapTemplate(name: string, description = '') {
    if (!activeTown.value || !name.trim()) return null
    const res = await saveMapTemplateOnServer({
      name: name.trim(),
      description: description.trim(),
      townId: activeTown.value.id,
    })
    if (res.ok) {
      if (res.templates) mapTemplates.value = res.templates
      townSound.sealContract()
      notify(copy.value.v4.hd2dTemplateSavedToast)
    }
    return res
  }

  async function applyTownMapTemplate(templateId: string, replaceExisting = true, applySeed = false) {
    if (!activeTown.value) return null
    const res = await applyMapTemplateOnServer(activeTown.value.id, {
      templateId,
      replaceExisting,
      applySeed,
    })
    if (res.state) applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      sceneVersion.value += 1
      notify(copy.value.v4.hd2dTemplateAppliedToast)
    }
    return res
  }

  async function deleteTownMapTemplate(templateId: string) {
    const res = await deleteMapTemplateOnServer(templateId)
    if (res.ok) {
      if (res.templates) mapTemplates.value = res.templates
      townSound.click()
      notify(copy.value.v4.hd2dTemplateDeletedToast)
    }
    return res
  }

  async function updateHd2dWorldSettings(payload: {
    hd2dTopology?: string
    seed?: string
    weather?: 'sunny' | 'rainy'
    minutesOfDay?: number
  }): Promise<boolean> {
    if (!activeTown.value) return false
    const ok = await dispatchCommand({ type: 'update_hd2d_world', ...payload })
    if (ok) {
      townSound.sealContract()
      sceneVersion.value += 1
    }
    return ok
  }

  function startHd2dPlacement(kind: import('./types').TownPropKind, customLabel = '') {
    worldForgeOpen.value = false
    hd2dPlacementLabel.value = customLabel.trim()
    hd2dPlacementRequest.value = kind
  }

  return {
    locale,
    serverOnline,
    themes,
    saveSummaries,
    saves,
    dfLorebooks,
    dfCharacters,
    dfAdventures,
    aiStatus,
    uiTheme,
    setUiTheme,
    onboardingDismissed,
    dismissOnboarding,
    diceCheckOpen,
    diceCheckTarget,
    openDiceCheck,
    endingModalOpen,
    worldForgeOpen,
    aiSetupOpen,
    updatePlayerProfile,
    nearbyInteractable,
    refreshAiStatus,
    refreshDfAdventures,
    runSkillCheck,
    submitAccusation,
    saveTownCustomLore,
    upgradeBuildingPlot,
    replacePlotImage,
    clearPlotImage,
    generateTownArt,
    saveCustomZoneMap,
    switchTownZone,
    inviteTownVisitor,
    postTownBulletin,
    changeStoryteller,
    changeScenarioKind,
    confrontNpc,
    runCouncilAction,
    runRelicAction,
    runWerewolfAction,
    runBattleRoyaleAction,
    setSocialLink,
    placeWorldProp,
    renameWorldProp,
    removeWorldProp,
    clearAllWorldProps,
    mapTemplates,
    refreshMapTemplates,
    saveCurrentAsMapTemplate,
    applyTownMapTemplate,
    deleteTownMapTemplate,
    activeTownId,
    activeShareCode,
    activeTown,
    selfPeerId,
    onlinePeers,
    activeNpcId,
    activeNpc,
    currentQuest,
    selectedTool,
    buildMode,
    activeBrush,
    timeSpeed,
    soundEnabled,
    bookOpen,
    activeBookTab,
    fishingOpen,
    mineOpen,
    lastMineReport,
    dialogueSending,
    dialogueHistory,
    pendingContract,
    toastMessage,
    sceneVersion,
    floatingEvents,
    copy,
    // v2 living theater & director exports
    isRunning,
    tickInFlight,
    avatarMode,
    followedNpcId,
    inspectedNpcId,
    godDirectorOpen,
    worldIntroOpen,
    creditsOpen,
    sandboxNpcId,
    sandboxDisguise,
    sandboxSending,
    sandboxMessages,
    activeStageTurn,
    activeBubbleMap,
    overlayAnchors,
    minimapDots,
    hd2dMinimapUrl,
    cameraViewportNorm,
    cameraCommand,
    wardrobe,
    assetLibraryItems,
    assetPacks,
    refreshAssetLibrary,
    uploadLibraryAsset,
    removeLibraryAsset,
    importAssetPackFile,
    dfImportOpen,
    replayMode,
    replayIndex,
    avatarSpriteUrl,
    sidePanelCollapsed,
    trpgFeedOpen,
    hd2dPlacementRequest,
    hd2dPlacementLabel,
    updateHd2dWorldSettings,
    startHd2dPlacement,
    uiScale,
    setUiScale,
    panCameraToNorm,
    refreshWardrobe,
    enterReplayMode,
    exitReplayMode,
    scrubReplay,
    forkCurrentTimeline,
    uploadCustomSpriteFile,
    uploadCustomPortraitFile,
    startSimulationLoop,
    stopSimulationLoop,
    toggleSimulation,
    setSimulationSpeed,
    triggerTickNow,
    playSpotlightEvent,
    toggleAvatarMode,
    inspectNpc,
    toggleFollowNpc,
    requestCamera,
    updateProjectionFrame,
    sendWhisper,
    updateNpcProfile,
    openSandboxChat,
    sendSandboxMessage,
    itemLabel,
    itemIconName,
    landmarkLabel,
    npcRoleLabel,
    npcPersonalityText,
    ensureStarterTown,
    refreshLobbyData,
    refreshDfBridges,
    createTown,
    deleteTown,
    openTown,
    setSoundEnabled,
    openBook,
    closeOverlays,
    selectTool,
    toggleBuildMode,
    getItemQty,
    isWalkable,
    setPlayerTile,
    canPlaceAt,
    interactTile,
    advanceMinutes,
    toggleWeather,
    sleepToNextDay,
    tradeItem,
    craftAle,
    craftRecipe,
    completeFishing,
    exploreMine,
    listOnShelf,
    removeFromShelf,
    runShopTick,
    submitFestival,
    deepenBond,
    triggerGodEvent,
    speakNpcLine,
    eatBerry,
    dismissWelcome,
    submitCaravanBid,
    contributeProject,
    upgradeTools,
    claimMail,
    updateShareStatus,
    copyShareLink,
    exportNpcCard,
    disconnectRoomWs,
    openDialogue,
    sendDialogue,
    giftActiveNpc,
    draftContractForActiveNpc,
    signPendingContract,
    toggleLorebookBinding,
    inviteDfCharacter,
    toggleSandbox,
    persist,
    notify,
  }
})
