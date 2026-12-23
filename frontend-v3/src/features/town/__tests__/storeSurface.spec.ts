import { createPinia, setActivePinia, storeToRefs } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import { useTownStore } from '../store'

const PUBLIC_KEYS = [
  'locale', 'serverOnline', 'themes', 'saveSummaries', 'saves', 'dfLorebooks',
  'dfCharacters', 'dfAdventures', 'aiStatus', 'uiTheme', 'setUiTheme',
  'onboardingDismissed', 'dismissOnboarding', 'diceCheckOpen', 'diceCheckTarget',
  'openDiceCheck', 'endingModalOpen', 'worldForgeOpen', 'aiSetupOpen',
  'updatePlayerProfile', 'nearbyInteractable', 'refreshAiStatus', 'refreshDfAdventures',
  'runSkillCheck', 'submitAccusation', 'saveTownCustomLore', 'upgradeBuildingPlot',
  'replacePlotImage', 'clearPlotImage', 'generateTownArt', 'saveCustomZoneMap',
  'switchTownZone', 'inviteTownVisitor', 'postTownBulletin', 'changeStoryteller',
  'changeScenarioKind', 'confrontNpc', 'runCouncilAction', 'runRelicAction',
  'runWerewolfAction', 'runBattleRoyaleAction', 'setSocialLink', 'placeWorldProp',
  'renameWorldProp', 'removeWorldProp', 'clearAllWorldProps', 'mapTemplates',
  'refreshMapTemplates', 'saveCurrentAsMapTemplate', 'applyTownMapTemplate',
  'deleteTownMapTemplate', 'activeTownId', 'activeShareCode', 'activeTown', 'selfPeerId',
  'onlinePeers', 'activeNpcId', 'activeNpc', 'currentQuest', 'selectedTool', 'buildMode',
  'activeBrush', 'timeSpeed', 'soundEnabled', 'bookOpen', 'activeBookTab', 'fishingOpen',
  'mineOpen', 'lastMineReport', 'dialogueSending', 'dialogueHistory', 'pendingContract',
  'toastMessage', 'sceneVersion', 'floatingEvents', 'copy', 'isRunning', 'tickInFlight',
  'avatarMode', 'followedNpcId', 'inspectedNpcId', 'godDirectorOpen', 'worldIntroOpen',
  'creditsOpen', 'sandboxNpcId', 'sandboxDisguise', 'sandboxSending', 'sandboxMessages',
  'activeStageTurn', 'activeBubbleMap', 'overlayAnchors', 'minimapDots', 'hd2dMinimapUrl',
  'cameraViewportNorm', 'cameraCommand', 'wardrobe', 'assetLibraryItems', 'assetPacks',
  'refreshAssetLibrary', 'uploadLibraryAsset', 'removeLibraryAsset', 'importAssetPackFile',
  'dfImportOpen', 'replayMode', 'replayIndex', 'avatarSpriteUrl', 'sidePanelCollapsed',
  'trpgFeedOpen', 'hd2dPlacementRequest', 'hd2dPlacementLabel', 'updateHd2dWorldSettings',
  'startHd2dPlacement', 'uiScale', 'setUiScale', 'panCameraToNorm', 'refreshWardrobe',
  'enterReplayMode', 'exitReplayMode', 'scrubReplay', 'forkCurrentTimeline',
  'uploadCustomSpriteFile', 'uploadCustomPortraitFile', 'startSimulationLoop',
  'stopSimulationLoop', 'toggleSimulation', 'setSimulationSpeed', 'triggerTickNow',
  'playSpotlightEvent', 'toggleAvatarMode', 'inspectNpc', 'toggleFollowNpc', 'requestCamera',
  'updateProjectionFrame', 'sendWhisper', 'updateNpcProfile', 'openSandboxChat',
  'sendSandboxMessage', 'itemLabel', 'itemIconName', 'landmarkLabel', 'npcRoleLabel',
  'npcPersonalityText', 'ensureStarterTown', 'refreshLobbyData', 'refreshDfBridges',
  'createTown', 'deleteTown', 'openTown', 'setSoundEnabled', 'openBook', 'closeOverlays',
  'selectTool', 'toggleBuildMode', 'getItemQty', 'isWalkable', 'setPlayerTile', 'canPlaceAt',
  'interactTile', 'advanceMinutes', 'toggleWeather', 'sleepToNextDay', 'tradeItem', 'craftAle',
  'craftRecipe', 'completeFishing', 'exploreMine', 'listOnShelf', 'removeFromShelf',
  'runShopTick', 'submitFestival', 'deepenBond', 'triggerGodEvent', 'speakNpcLine', 'eatBerry',
  'dismissWelcome', 'submitCaravanBid', 'contributeProject', 'upgradeTools', 'claimMail',
  'updateShareStatus', 'copyShareLink', 'exportNpcCard', 'disconnectRoomWs', 'openDialogue',
  'sendDialogue', 'giftActiveNpc', 'draftContractForActiveNpc', 'signPendingContract',
  'toggleLorebookBinding', 'inviteDfCharacter', 'toggleSandbox', 'persist', 'notify',
] as const

describe('town store public surface', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
  })

  it('exposes the exact public key set after the slice split', () => {
    const store = useTownStore()
    const keys = Object.keys(store).filter(key => !key.startsWith('$') && !key.startsWith('_'))
    expect(keys.sort()).toEqual([...PUBLIC_KEYS].sort())
  })

  it('keeps state refs compatible with storeToRefs and direct assignment', () => {
    const store = useTownStore()
    const refs = storeToRefs(store)
    expect(refs.activeTownId.value).toBe('')
    refs.activeTownId.value = 'town-1'
    expect(store.activeTownId).toBe('town-1')

    store.setUiScale(2)
    expect(store.uiScale).toBe(1.35)
    expect(refs.uiScale.value).toBe(1.35)

    store.uiTheme = 'parchment'
    expect(localStorage.getItem('diceframe_town_ui_theme_v1')).toBeNull()
    store.setUiTheme('parchment')
    expect(localStorage.getItem('diceframe_town_ui_theme_v1')).toBe('parchment')
    expect(refs.uiTheme.value).toBe('parchment')
  })

  it('keeps slice-owned refs reactive through the composed store', () => {
    const store = useTownStore()
    const refs = storeToRefs(store)
    store.setSimulationSpeed(2)
    expect(store.timeSpeed).toBe(2)
    expect(refs.timeSpeed.value).toBe(2)
    refs.tickInFlight.value = true
    expect(store.tickInFlight).toBe(true)

    store.inspectNpc('npc-1')
    expect(store.inspectedNpcId).toBe('npc-1')
    expect(store.followedNpcId).toBe('npc-1')
    expect(store.sidePanelCollapsed).toBe(false)
    expect(store.cameraCommand?.kind).toBe('focus_npc')
    expect(store.cameraCommand?.npcId).toBe('npc-1')

    store.openBook('market')
    expect(store.bookOpen).toBe(true)
    expect(store.activeBookTab).toBe('market')
    store.closeOverlays()
    expect(store.bookOpen).toBe(false)
    expect(store.activeNpcId).toBeNull()
  })

  it('keeps derived getters working through slices', () => {
    const store = useTownStore()
    expect(store.activeTown).toBeNull()
    expect(store.activeNpc).toBeNull()
    expect(store.currentQuest).toBeNull()
    expect(store.itemIconName('wheat')).toBe('wheat')
    expect(store.itemIconName('unknown')).toBe('bag')
    expect(store.copy).toBeTruthy()
  })
})
