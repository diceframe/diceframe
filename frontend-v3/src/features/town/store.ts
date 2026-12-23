import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { useAppLocale as useLocale } from '@/lib/i18n'
import { sendTownCommand } from './api'
import { getTownCopy } from './copy'
import type {
  BookTab,
  SandboxBrush,
  ToolId,
  TownNpc,
  TownPropKind,
  TownQuest,
  TownSaveData,
} from './types'
import { createAdminActions } from './store/adminActions'
import { createArtPackPortraits } from './store/artPackPortraits'
import { createAssetLibrary } from './store/assetLibrary'
import { createCamera } from './store/camera'
import { handleCommandFeedback } from './store/commandFeedback'
import { createCommandActions } from './store/commandActions'
import { createDialogue } from './store/dialogue'
import {
  resolveItemIconName,
  resolveItemLabel,
  resolveLandmarkLabel,
  resolveNpcPersonalityText,
  resolveNpcRoleLabel,
} from './store/labels'
import { createLobbySlice } from './store/lobby'
import {
  buildSceneVisualSig,
  createSaveMirror,
  loadPersistedSaves,
} from './store/persistence'
import { createReplay } from './store/replay'
import { createRoomSocket } from './store/roomSocket'
import { createScenarioActions } from './store/scenarioActions'
import { createSimulation } from './store/simulation'
import type { FloatingFeedback, MineReport, PendingContractOffer } from './store/storeTypes'
import { createUiControls } from './store/uiControls'
import { createWorldControls } from './store/worldControls'

export type { FloatingFeedback, PendingContractOffer } from './store/storeTypes'

export const useTownStore = defineStore('townPrototype', () => {
  const { locale } = useLocale()
  const copy = computed(() => getTownCopy(locale.value))

  const serverOnline = ref(true)
  const saves = ref<TownSaveData[]>(loadPersistedSaves())
  const endingModalOpen = ref(false)
  const worldForgeOpen = ref(false)
  const aiSetupOpen = ref(false)
  const activeTownId = ref<string>('')
  const activeShareCode = ref<string>('')
  const activeTownState = ref<TownSaveData | null>(null)
  const selectedTool = ref<ToolId>('hoe')
  const buildMode = ref(false)
  const activeBrush = ref<SandboxBrush>('grass')
  const soundEnabled = ref(true)
  const bookOpen = ref(false)
  const trpgFeedOpen = ref(false)
  const hd2dPlacementRequest = ref<TownPropKind | ''>('')
  const hd2dPlacementLabel = ref('')
  const activeBookTab = ref<BookTab>('bag')
  const fishingOpen = ref(false)
  const mineOpen = ref(false)
  const lastMineReport = ref<MineReport | null>(null)
  const activeNpcId = ref<string | null>(null)
  const pendingContract = ref<PendingContractOffer | null>(null)
  const toastMessage = ref('')
  const sceneVersion = ref(0)
  const floatingEvents = ref<FloatingFeedback[]>([])
  let feedbackSeq = 1
  let toastTimer: number | null = null
  const godDirectorOpen = ref(false)
  const worldIntroOpen = ref(false)
  const creditsOpen = ref(false)
  const hd2dMinimapUrl = ref('')
  const dfImportOpen = ref(false)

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

  function itemLabel(itemId: string): string {
    return resolveItemLabel(itemId, activeTown.value, copy.value)
  }

  function itemIconName(itemId: string): string {
    return resolveItemIconName(itemId)
  }

  function landmarkLabel(key: string): string {
    return resolveLandmarkLabel(key, activeTown.value, copy.value)
  }

  function npcRoleLabel(npc: TownNpc): string {
    return resolveNpcRoleLabel(npc, copy.value)
  }

  function npcPersonalityText(npc: TownNpc): string {
    return resolveNpcPersonalityText(npc, copy.value)
  }

  const camera = createCamera({ copy: () => copy.value, notify })
  const uiControls = createUiControls({
    activeTown: () => activeTown.value,
    inspectedNpcId: camera.inspectedNpcId,
  })

  const saveMirror = createSaveMirror({ saves, serverOnline })
  const artPackPortraits = createArtPackPortraits({ activeTownState })
  let lastSceneVisualSig = ''

  function applyServerState(next: TownSaveData | null | undefined) {
    if (!next) return
    artPackPortraits.applyCachedPortraits(next)
    activeTownState.value = next
    activeTownId.value = next.id
    const serverAvatarSheet = next.playerProfile?.spriteSheetUrl || ''
    if (serverAvatarSheet && camera.avatarSpriteUrl.value !== serverAvatarSheet) {
      camera.avatarSpriteUrl.value = serverAvatarSheet
    }
    saveMirror.persistLocalMirror(next, false)
    const nextVisualSig = buildSceneVisualSig(next)
    if (nextVisualSig !== lastSceneVisualSig) {
      lastSceneVisualSig = nextVisualSig
      sceneVersion.value += 1
    }
  }

  function persist() {
    if (activeTown.value) {
      activeTown.value.updatedAt = Date.now()
      saveMirror.persistLocalMirror(activeTown.value, true)
    }
  }

  function bumpScene() {
    sceneVersion.value += 1
    persist()
  }

  async function dispatchCommand(command: Record<string, unknown>, tx?: number, ty?: number): Promise<boolean> {
    const town = activeTown.value
    if (!town) return false
    if (serverOnline.value) {
      try {
        const res = await sendTownCommand(town.id, command, activeShareCode.value)
        if (res.state) applyServerState(res.state)
        handleCommandFeedback(res, tx, ty, {
          copy: () => copy.value,
          activeTown: () => activeTown.value,
          itemLabel,
          notify,
          pushFloating,
          lastMineReport,
        })
        return res.ok
      } catch {
        serverOnline.value = false
      }
    }
    return false
  }

  const roomSocket = createRoomSocket({ activeTownId, serverOnline, applyServerState })
  const { connectRoomWs, broadcastLocalMove, ...roomSocketPublic } = roomSocket

  const simulation = createSimulation({
    activeTown: () => activeTown.value,
    locale,
    activeShareCode,
    applyServerState,
    notify,
    copy: () => copy.value,
  })

  const dialogue = createDialogue({
    activeTown: () => activeTown.value,
    activeNpc: () => activeNpc.value,
    activeNpcId,
    bookOpen,
    serverOnline,
    activeShareCode,
    locale,
    copy: () => copy.value,
    itemLabel,
    dispatchCommand,
    applyServerState,
    persist,
    bumpScene,
    sceneVersion,
    avatarSpriteUrl: camera.avatarSpriteUrl,
    godDirectorOpen,
    pendingContract,
    notify,
  })

  const assetLibrary = createAssetLibrary({ copy: () => copy.value, notify })

  const lobby = createLobbySlice({
    copy: () => copy.value,
    serverOnline,
    saves,
    activeTownId,
    activeTownState,
    activeShareCode,
    activeNpcId,
    bookOpen,
    fishingOpen,
    mineOpen,
    pendingContract,
    applyServerState,
    hydrateArtPackPortraits: artPackPortraits.hydrateArtPackPortraits,
    connectRoomWs,
  })

  const scenarioActions = createScenarioActions({
    activeTown: () => activeTown.value,
    activeShareCode,
    copy: () => copy.value,
    notify,
    applyServerState,
    sceneVersion,
    avatarMode: camera.avatarMode,
    avatarSpriteUrl: camera.avatarSpriteUrl,
  })

  const adminActions = createAdminActions({
    activeTown: () => activeTown.value,
    activeShareCode,
    copy: () => copy.value,
    notify,
    applyServerState,
    persist,
    dispatchCommand,
    sceneVersion,
    endingModalOpen,
    diceCheckOpen: uiControls.diceCheckOpen,
  })

  const commandActions = createCommandActions({
    activeTown: () => activeTown.value,
    copy: () => copy.value,
    notify,
    dispatchCommand,
    applyServerState,
    fishingOpen,
  })

  const replay = createReplay({
    activeTown: () => activeTown.value,
    isRunning: simulation.isRunning,
    toggleSimulation: simulation.toggleSimulation,
    playSpotlightEvent: simulation.playSpotlightEvent,
    notify,
    copy: () => copy.value,
    refreshLobbyData: lobby.refreshLobbyData,
  })

  const worldControls = createWorldControls({
    activeTown: () => activeTown.value,
    activeNpcId,
    activeBrush,
    selectedTool,
    buildMode,
    soundEnabled,
    bookOpen,
    activeBookTab,
    fishingOpen,
    mineOpen,
    pendingContract,
    godDirectorOpen,
    worldIntroOpen,
    dfImportOpen,
    diceCheckOpen: uiControls.diceCheckOpen,
    worldForgeOpen,
    aiSetupOpen,
    endingModalOpen,
    hd2dPlacementRequest,
    hd2dPlacementLabel,
    dispatchCommand,
    openDialogue: dialogue.openDialogue,
    refreshDfBridges: lobby.refreshDfBridges,
    broadcastLocalMove,
    getTimeSpeed: () => simulation.timeSpeed.value,
    sleepToNextDay: commandActions.sleepToNextDay,
  })

  return {
    locale,
    serverOnline,
    saves,
    endingModalOpen,
    worldForgeOpen,
    aiSetupOpen,
    activeTownId,
    activeShareCode,
    activeTown,
    activeNpcId,
    activeNpc,
    currentQuest,
    selectedTool,
    buildMode,
    activeBrush,
    soundEnabled,
    bookOpen,
    activeBookTab,
    fishingOpen,
    mineOpen,
    lastMineReport,
    pendingContract,
    toastMessage,
    sceneVersion,
    floatingEvents,
    copy,
    godDirectorOpen,
    worldIntroOpen,
    creditsOpen,
    hd2dMinimapUrl,
    dfImportOpen,
    trpgFeedOpen,
    hd2dPlacementRequest,
    hd2dPlacementLabel,
    itemLabel,
    itemIconName,
    landmarkLabel,
    npcRoleLabel,
    npcPersonalityText,
    persist,
    notify,
    ...roomSocketPublic,
    ...uiControls,
    ...worldControls,
    ...simulation,
    ...camera,
    ...dialogue,
    ...assetLibrary,
    ...lobby,
    ...scenarioActions,
    ...adminActions,
    ...commandActions,
    ...replay,
  }
})
