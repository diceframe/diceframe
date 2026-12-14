import type { AppLocale as Locale } from '@/lib/i18n'
import type { BiomeType, SandboxBrush, SeasonType, ToolId, TownPropKind, WeatherType } from './types'

export interface TownCopy {
  brandTitle: string
  brandSubtitle: string
  backToDiceframe: string
  lobbyContinue: string
  lobbyNewTown: string
  lobbyJoinFriend: string
  lobbySettings: string
  lobbySavesTitle: string
  lobbyEmptyHint: string
  lobbyDeleteConfirm: string
  lobbyDelete: string
  lobbyEnter: string
  lobbyOfficialBadge: string
  lobbySeedLabel: string
  lobbySeedPlaceholder: string
  lobbyRandomSeed: string
  lobbyTownNameLabel: string
  lobbyTownNameDefault: string
  lobbyThemeLabel: string
  lobbyBiomeLabel: string
  lobbyLorebooksOptional: string
  lobbyCreateConfirm: string
  questTrackerTitle: string
  questAllDone: string
  questCompletedToast: (title: string, gold: number) => string
  welcomeGotIt: string
  caravanBannerArrived: (name: string) => string
  caravanCountdown: (name: string, days: number) => string
  caravanBidTitle: string
  caravanBidLabel: string
  caravanBidSubmit: string
  caravanWonToast: (earned: number, playerBid: number, rivalBid: number) => string
  caravanLostToast: (playerBid: number, rivalBid: number) => string
  projectHeader: string
  projectProgress: (wood: number, reqWood: number, gold: number, reqGold: number) => string
  projectNamePlaceholder: string
  projectContributeBtn: string
  projectCompletedBadge: (name: string) => string
  dfBridgeTitle: string
  dfImportCharacterTitle: string
  dfImportCharacterEmpty: string
  dfImportCharacterBtn: string
  dfImportCharacterDone: (name: string) => string
  dfLorebooksTitle: string
  dfLorebooksEmpty: string
  dfLorebooksSaved: string
  foodDiminishedHint: string
  dialogueAiBadgeLlm: (model: string, loreHits: number) => string
  dialogueAiBadgeFallback: string
  dialogueSending: string
  toolUpgradeTitle: string
  toolUpgradeBtn: (nextLevel: number, gold: number, ore: number) => string
  toolUpgradeMax: string
  toolUpgradedToast: (level: number) => string
  fishedToast: (item: string) => string
  minedToast: (item: string, qty: number) => string
  mailboxTitle: string
  mailboxEmpty: string
  mailboxClaimBtn: string
  mailboxClaimedToast: (gold: number) => string
  mailNotes: Record<string, string>
  shareTitle: string
  shareDesc: string
  shareEnableBtn: string
  shareCopyBtn: string
  shareDisableBtn: string
  shareCopiedToast: string
  onlinePeersBadge: (count: number) => string
  exportNpcBtn: string
  exportNpcToast: (name: string) => string
  fishHintTag: string
  // New Game Wizard
  wizardTitle: string
  wizardPlayerSection: string
  wizardPlayerNameLabel: string
  wizardPlayerNameDefault: string
  wizardHairColor: string
  wizardOutfitColor: string
  wizardOriginLabel: string
  wizardOrigins: Record<'farmer' | 'merchant' | 'miner', { title: string; perk: string }>
  wizardPlayStyleLabel: string
  wizardPlayStyles: Record<'cozy' | 'rival' | 'sandbox', { title: string; desc: string }>
  wizardPreviewTitle: string
  wizardPreviewLegend: string
  wizardDfCardsOptional: string
  // Fishing mini-game
  fishingTitle: string
  fishingHint: string
  fishingHoldBtn: string
  fishingProgress: string
  fishingCancel: string
  fishingPerfectToast: (item: string, qty: number) => string
  // Mine exploration
  mineTitle: string
  mineDepthBadge: (depth: number) => string
  mineFloorLabel: (floor: number) => string
  mineStaminaCost: (cost: number) => string
  mineLootHint: (floor: number) => string
  mineDescendBtn: string
  mineEvents: Record<string, string>
  mineReportToast: (floor: number, lootText: string, bonusGold: number) => string
  // Self-operated shop shelf
  shopTitle: string
  shopStatsBadge: (decor: number, rep: number) => string
  shopItemLabel: string
  shopQtyLabel: string
  shopPriceLabel: string
  shopListBtn: string
  shopOpenStallBtn: string
  shopRemoveBtn: string
  shopEmpty: string
  shopListedToast: (item: string, qty: number, price: number) => string
  shopSettledToast: (soldCount: number, earned: number, repDelta: number) => string
  shopSettledEmptyToast: string
  // Festival
  festivalTitle: string
  festivalActiveBanner: (name: string) => string
  festivalCountdown: (name: string, days: number) => string
  festivalTrophies: (count: number) => string
  festivalSubmitLabel: string
  festivalSubmitBtn: string
  festivalWonToast: (prize: number, score: number, rival: number) => string
  festivalLostToast: (prize: number, score: number, rival: number) => string
  // Bonds & TTS
  bondLabels: Record<string, string>
  deepenBondBtn: string
  bondUpgradedToast: (name: string, bondLabel: string) => string
  bondTrustLowToast: (required: number) => string
  ttsSpeakBtn: string
  // Host God Events
  godEventTitle: string
  godEventDesc: string
  godEvents: Record<'festival_now' | 'caravan_now' | 'gold_rush' | 'blessing_rain', string>
  godEventToast: (label: string) => string
  // HUD extra
  hudDecor: string
  hudReputation: string
  hudMineQuick: string
  lobbyCancel: string
  lobbyJoinHint: string
  lobbyShareCodeLabel: string
  lobbyShareCodePlaceholder: string
  lobbyJoinAction: string
  lobbyComingSoonTag: string
  lobbyArtPackNote: string
  biomes: Record<BiomeType, string>
  seasons: Record<SeasonType, string>
  weather: Record<WeatherType, string>
  dayFormat: (year: number, season: string, day: number) => string
  hudMenu: string
  hudPause: string
  hudPlay: string
  hudFast: string
  hudToggleWeather: string
  hudSleep: string
  hudBuildMode: string
  hudSandboxBadge: string
  hudControlsHint: string
  hudGold: string
  hudStamina: string
  hudGazetteTitle: string
  hudExpand: string
  hudCollapse: string
  tools: Record<ToolId, { label: string; hint: string }>
  tabs: {
    bag: string
    residents: string
    market: string
    system: string
  }
  bagTitle: string
  bagEmpty: string
  bagCraftTitle: string
  bagCraftAle: string
  bagCraftAleDesc: string
  bagCraftAction: string
  bagEatAction: string
  residentsTitle: string
  residentsTrust: string
  residentsGold: string
  residentsTierDeep: string
  residentsTierRoutine: string
  residentsMemories: string
  residentsNoMemory: string
  residentsContractsTitle: string
  residentsNoContracts: string
  residentsTalk: string
  marketTitle: string
  marketPrice: string
  marketStock: string
  marketSellOne: string
  marketBuyOne: string
  marketGazetteHeader: string
  systemTitle: string
  systemSaveNow: string
  systemSavedToast: string
  systemSandboxToggle: string
  systemSandboxDesc: string
  systemSoundToggle: string
  systemReturnLobby: string
  systemReturnDf: string
  systemBrushLabel: string
  brushes: Record<SandboxBrush, string>
  dialoguePlaceholder: string
  dialogueSend: string
  dialogueTrade: string
  dialogueGift: string
  dialogueContract: string
  dialogueClose: string
  contractHeader: string
  contractSeal: string
  contractTermsLabel: string
  contractPayoutLabel: string
  contractDurationLabel: string
  contractSign: string
  contractDecline: string
  contractSignedNotice: (name: string) => string
  items: Record<string, string>
  roles: Record<string, string>
  personalities: Record<string, string>
  greetings: Record<string, string>
  structures: Record<string, string>
  toasts: {
    noStamina: string
    needSeed: string
    needSoil: string
    cannotPlantHere: string
    harvested: (item: string, qty: number) => string
    watered: string
    tilled: string
    placed: (item: string) => string
    blockedTile: string
    sold: (item: string, gold: number) => string
    bought: (item: string, gold: number) => string
    notEnoughGold: string
    notEnoughItems: string
    crafted: (item: string) => string
    gifted: (npc: string) => string
    newDay: (day: number, payout: number) => string
    recoveredStamina: (amount: number) => string
  }
  npcReplies: {
    priceInquiry: (item: string, price: number) => string
    contractPrompt: (item: string, payout: number) => string
    friendlyChat: (name: string) => string
    rainComment: string
    nightComment: string
  }
  initialGazette: string[]
  v2: {
    playSim: string
    pauseSim: string
    nextBeat: string
    paceHint: (speed: number) => string
    runningBadge: string
    pausedBadge: string
    worldIntroBtn: string
    worldIntroTitle: string
    godDirectorBtn: string
    enterAvatarBtn: string
    exitAvatarBtn: string
    marketDockBtn: string
    menuDockBtn: string
    mindBadge: string
    followCamBtn: string
    followingBadge: string
    unfollowCamBtn: string
    liveFeedTitle: string
    liveFeedEmpty: string
    liveFeedToggle: string
    inspectorTabs: {
      live: string
      relations: string
      director: string
      avatar: string
    }
    whisperLabel: string
    whisperPlaceholder: string
    whisperSendBtn: string
    whisperSentToast: (name: string) => string
    editProfileTitle: string
    editRoleLabel: string
    editPersonalityLabel: string
    saveProfileBtn: string
    profileSavedToast: (name: string) => string
    sandboxOpenBtn: string
    sandboxTitle: string
    sandboxSubtitle: string
    sandboxDisguiseLabel: string
    sandboxDisguises: string[]
    sandboxInputPlaceholder: string
    sandboxSendBtn: string
    sandboxResetBtn: string
    godEventsTitle: string
    godEventsSubtitle: string
    godEventCards: Array<{ kind: string; title: string; desc: string; tone: string }>
    customEventPlaceholder: string
    noRelationsYet: string
    noSpeechYet: string
    noMemoriesYet: string
    regionNames: Record<string, string>
    stageListening: string
    avatarBarHint: string
    avatarModeToastOn: string
    avatarModeToastOff: string
    zoomReset: string
    liveModeBtn: string
    replayModeBtn: string
    replayScrubLabel: (idx: number, total: number) => string
    replayEmpty: string
    forkTimelineBtn: string
    forkedToast: (name: string) => string
    cluesTitle: string
    cluesLocked: string
    clueUnlockedToast: (title: string) => string
    needsLabels: { energy: string; social: string; curiosity: string; peace: string }
    dfInviteBtn: string
    dfImportModalTitle: string
    dfImportModalSub: string
    wardrobePickLabel: string
    customSpriteTitle: string
    customSpriteDesc: string
    customSpriteDownloadTpl: string
    customSpriteCopyPrompt: string
    customSpriteUploadBtn: string
    customSpriteReady: string
    customSpriteCopiedToast: string
    avatarSkinLabel: string
    lobbyFeaturedTitle: string
    lobbyFeaturedSub: string
    lobbyPlayWorldBtn: string
    lobbyResumeWorldBtn: string
    lobbyCustomizeWorldBtn: string
    lobbyContinueLatestLabel: string
    lobbyWorldsSectionLabel: string
    lobbySavedTimelinesTitle: string
    lobbySaveMeta: (day: number, npcCount: number, seed: string) => string
    lobbyEmptyCtaBtn: string
    lobbyAiOnline: string
    lobbyAiOffline: string
    lobbyBrandV3Title: string
    lobbyBrandV3Sub: string
    castCountBadge: (n: number) => string
    castListTitle: string
    backToLobbyBtn: string
    interactHint: (name: string) => string
    hoveredObjectToast: (name: string, desc: string) => string
    speakingBadge: string
    codexTabCast: string
    codexTabClues: string
    codexTabChronicle: string
    hotbarAvatar: string
    hotbarExitAvatar: string
    hotbarDirector: string
    hotbarCards: string
    hotbarClues: string
    uiScaleLabel: string
    uiScaleReset: string
    displaySettingsBtn: string
    talkingToLabel: (name: string) => string
    avatarWalkGuide: string
    minimizeStageBtn: string
    expandStageBtn: string
    spritePromptBuilder: (name: string, desc: string) => string
  }
  v4: {
    themeLabel: string
    themeObsidian: string
    themeParchment: string
    soundLabel: string
    soundOn: string
    soundOff: string
    aiSetupBtn: string
    aiSetupTitle: string
    aiSetupSubtitle: string
    aiLlmLabel: string
    aiImageGenLabel: string
    aiReadyBadge: string
    aiNotConfiguredBadge: string
    aiDisabledBadge: string
    aiTabRouting: string
    aiTabProviders: string
    aiOpenFullSettingsBtn: string
    aiSelectProviderLabel: string
    aiSelectProviderPlaceholder: string
    aiEnableImageGenLabel: string
    aiSaveRoutingBtn: string
    aiAddProviderBtn: string
    aiDeleteProviderBtn: string
    aiDeleteProviderConfirm: string
    aiKeySavedPlaceholder: string
    aiModelsListLabel: string
    aiNoProvidersHint: string
    aiProviderModelsCount: (n: number) => string
    aiKeyPresentBadge: string
    aiKeyMissingBadge: string
    aiSaveProviderBtn: string
    aiQuickAddTitle: string
    aiProviderNameLabel: string
    aiBaseUrlLabel: string
    aiApiKeyLabel: string
    aiApiFormatLabel: string
    aiLlmModelLabel: string
    aiImageModelLabel: string
    aiSaveApplyBtn: string
    aiTestBtn: string
    aiTestOk: string
    aiTestFail: string
    aiSavedToast: string
    aiOfflineFallbackHint: string
    aiImageFallbackTitle: string
    aiImageFallbackDesc: string
    doomClockLabel: string
    doomClockRemaining: (rem: number, total: number) => string
    aquariumBadge: string
    interactPromptKey: string
    interactTalkBtn: string
    interactCheckBtn: string
    onboardingTitle: string
    onboardingSteps: [string, string, string]
    onboardingDismissBtn: string
    hotbarDice: string
    hotbarForge: string
    diceModalTitle: string
    diceModalSubtitle: string
    diceTargetLabel: string
    diceSkillLabel: string
    diceApproachPlaceholder: string
    diceRollBtn: string
    diceRolling: string
    diceAccuseTab: string
    diceCheckTab: string
    diceAccuseTitle: string
    diceAccuseSelectLabel: string
    diceAccuseMotivePlaceholder: string
    diceAccuseSubmitBtn: string
    dicePeacePactOption: string
    diceLogTitle: string
    diceNoLogsYet: string
    skills: Record<'perception' | 'insight' | 'persuasion' | 'stealth', { label: string; desc: string }>
    outcomes: Record<'crit_success' | 'success' | 'failure' | 'crit_failure', string>
    clueKeys: Record<string, string>
    motiveKeys: Record<string, string>
    endingModalTitle: string
    endingTrueCulprit: { title: string; body: string }
    endingLuckyArrest: { title: string; body: string }
    endingWrongAccusation: { title: string; body: string }
    endingPeacefulPact: { title: string; body: string }
    endingCulpritEscaped: { title: string; body: string }
    endingTruthReveal: (culprit: string, motive: string) => string
    endingStatsLine: (clues: number, total: number, checks: number, day: number) => string
    endingForkBtn: string
    endingContinueBtn: string
    wizardStudioTitle: string
    wizardQuickStartBtn: string
    wizardRandomBtn: string
    wizardTabMode: string
    wizardTabStory: string
    wizardTabCast: string
    wizardTabRules: string
    wizardPlayModes: Record<'trpg' | 'aquarium' | 'sandbox', { title: string; desc: string }>
    wizardArtStyleLabel: string
    wizardArtStyles: Array<{ id: string; label: string; prompt: string }>
    wizardCustomStylePlaceholder: string
    wizardDoomPaceLabel: string
    wizardDoomPaces: Array<{ ticks: number; label: string }>
    wizardScenarioSourceLabel: string
    wizardScenarioBuiltin: string
    wizardScenarioCustom: string
    wizardScenarioDfAdv: string
    wizardScenarioPromptPlaceholder: string
    wizardScenarioGenBtn: string
    wizardScenarioTitleLabel: string
    wizardScenarioHookLabel: string
    wizardScenarioEditPresetBtn: string
    wizardScenarioPhasesLabel: string
    wizardNoDfAdventures: string
    wizardLoreTitle: string
    wizardLoreSub: string
    wizardLoreSummary: (entries: number, dfBooks: number) => string
    wizardLoreLinkedDfLabel: string
    wizardLoreManualBtn: string
    wizardLoreAiBtn: string
    wizardLoreImportBtn: string
    wizardLoreDfToggle: string
    wizardLoreEntryTitlePlaceholder: string
    wizardLoreEntryKwPlaceholder: string
    wizardLoreEntryBodyPlaceholder: string
    wizardLoreAiTopicPlaceholder: string
    wizardLoreAddEntryBtn: string
    wizardLoreEmpty: string
    wizardCustomNpcTitle: string
    wizardCustomNpcNamePlaceholder: string
    wizardCustomNpcRolePlaceholder: string
    wizardCustomNpcPersonaPlaceholder: string
    wizardCustomNpcAddBtn: string
    wizardAvatarStatsLabel: string
    wizardRuleSystemLabel: string
    wizardRuleSystems: Record<'d20' | 'd100' | 'narrative', { title: string; desc: string }>
    forgeTitle: string
    forgeSubtitle: string
    forgeTabPlots: string
    forgeTabMap: string
    forgeTabSprite: string
    forgeTabZones: string
    forgePlotLevel: (lv: number, max: number) => string
    forgePlotUpgradeBtn: string
    forgePlotReplaceImgBtn: string
    forgePlotCustomTag: string
    forgeMapUploadBtn: string
    forgeMapBrushWalkable: string
    forgeMapBrushErase: string
    forgeMapBrushSize: string
    forgeMapZoneNameLabel: string
    forgeMapSaveBtn: string
    forgeMapHint: string
    forgeMapSavedToast: string
    forgeSpritePreviewTitle: string
    forgeSpritePlayDir: Record<'left' | 'right' | 'down' | 'up', string>
    forgeSpriteUploadBtn: string
    forgeSpriteApplyAvatarBtn: string
    forgeZonesTitle: string
    forgeZoneActiveBadge: string
    forgeZoneSwitchBtn: string
    forgeZoneNames: Record<string, string>
    forgeVisitorTitle: string
    forgeVisitorNamePlaceholder: string
    forgeVisitorOriginPlaceholder: string
    forgeVisitorNotePlaceholder: string
    forgeVisitorInviteBtn: string
    forgeVisitorEmpty: string
    forgeVisitorDaysLeft: (days: number) => string
    customUploadPortraitBtn: string
    customUploadSpriteBtn: string
    downloadTemplate21Btn: string
    customOpeningMapBtn: string
    customOpeningMapClearBtn: string
    customOpeningMapBadge: string
    openingAtmosphereLabel: string
    openingAtmospheres: Array<{ id: string; label: string; weather: 'sunny' | 'rainy'; minutes: number }>
    castRosterTitle: (n: number) => string
    castAddBlankBtn: string
    castAiGenBtn: string
    castImportDfBtn: string
    castDfPickerTitle: string
    castDfSearchPlaceholder: string
    castDfAddBtn: string
    castDfAddedBadge: string
    castDfEmptyHint: string
    castDfNoMatch: string
    castDfImportedToast: (name: string) => string
    castPickTemplateBtn: string
    castTplTabBuiltin: string
    castTplTabDf: string
    castTplAllWorlds: string
    castTplSearchPlaceholder: string
    castTplAppliedToast: (name: string) => string
    castClearAllBtn: string
    castRestoreDefaultBtn: string
    castEmptyHint: string
    castEditTitle: string
    castNameLabel: string
    castRoleLabel: string
    castPersonaLabel: string
    castGreetingLabel: string
    castAvatarLabel: string
    castSpriteLabel: string
    castDeleteBtn: string
    fateSeedExplainTitle: string
    fateSeedExplainBody: string
    worldSummaryMapLabel: string
    worldSummaryCastLabel: string
    worldSummaryLoreLabel: string
    worldSummaryAtmosLabel: string
    inspectorCustomizeBtn: string
    inspectorSaveBtn: string
    storytellerLabel: string
    storytellers: Record<'peaceful' | 'dramatic' | 'randy', { title: string; desc: string }>
    castForgeEnsembleBtn: string
    bulletinTabTitle: string
    bulletinTitlePlaceholder: string
    bulletinContentPlaceholder: string
    bulletinAnonLabel: string
    bulletinPostBtn: string
    bulletinPostedToast: string
    bulletinEmpty: string
    bulletinReadCount: (n: number) => string
    traitLabels: Record<string, string>
    goalLabels: Record<string, string>
    coreBeliefsTitle: string
    // Phase 2: Multi-Scenario State Machines & Deep Social Links
    scenarioKindLabel: string
    scenarioKinds: Record<'mystery' | 'council_vote' | 'relic_hunt' | 'werewolf' | 'battle_royale' | 'slice_of_life', { title: string; desc: string }>
    scenarioConsoleTabTitle: string
    confrontTitle: string
    confrontNoClues: string
    confrontSelectClue: string
    confrontBtn: string
    confrontClearedBadge: string
    confrontBonusBadge: (n: number) => string
    confrontOutcomeLabels: Record<string, string>
    councilTitle: string
    councilTopics: Record<string, string>
    councilPhases: Record<string, string>
    councilNextPhaseBtn: string
    councilResetBtn: string
    councilLobbyBtn: string
    councilLobbySuccess: string
    councilLobbyFail: string
    councilReasonLabels: Record<string, string>
    councilWinnerBanner: (name: string) => string
    relicTitle: string
    relicNames: Record<string, string>
    relicHolderLabel: string
    relicTradeBtn: string
    relicStealBtn: string
    relicAllyBtn: string
    relicOwnedBadge: string
    relicActionSuccess: string
    relicActionFail: string
    relicNotEnoughGold: string
    socialActionsTitle: string
    socialPossessBtn: string
    socialUnpossessBtn: string
    socialFollowBtn: string
    socialUnfollowBtn: string
    socialAppointTitle: string
    socialAppointBtn: string
    socialCancelAppointBtn: string
    socialPossessedToast: (name: string) => string
    socialUnpossessedToast: string
    socialFollowToast: (name: string) => string
    socialAppointToast: string
    // Phase 3: Smart Auto-Walkable, Drag-Box Rooms & World Props
    forgeAutoRoadBtn: string
    forgeAutoRoadToast: (pct: number, rooms: number) => string
    forgeBrushBoxLabel: string
    forgeRoomNamePlaceholder: string
    forgeRoomIndoorLabel: string
    forgeRoomCount: (n: number) => string
    forgeTabProps: string
    forgePropsHint: string
    forgePropKinds: Record<TownPropKind, { label: string; desc: string }>
    forgePropPlacedList: string
    forgePropRemoveBtn: string
    propPlacedToast: string
    propTooCloseToast: string
    // ArtGen (Seedream 5.5 transparent PNG), Token Sprite Mode & Optional Step 5 Forge
    plotImageUpdatedToast: string
    plotImageClearedToast: string
    plotClearImgBtn: string
    uploadFailedToast: string
    artGenNeedConfigToast: string
    artGenWorkingToast: string
    artGenFailedToast: string
    artGenSuccessToast: string
    aiGenPortraitBtn: string
    aiGenSprite21Btn: string
    artExtraPromptLabel: string
    artExtraPromptPlaceholder: string
    aiGenMapBtn: string
    aiGenPropBtn: string
    aiGenBuildingBtn: string
    tokenModeLabel: string
    tokenModeHint: string
    advancedSpriteToggle: string
    copySpritePromptBtn: string
    copySpritePromptToast: string
    wizardTabForgeOptional: string
    wizardForgeOptionalBanner: string
    forgeTabStudioZones: string
    // v6 Stage B & C: Seed-Driven Procedural Map + Cross-Save Asset Library & .zip Packs
    mapModeLabel: string
    mapModePreset: string
    mapModeProcedural: string
    mapModeProceduralDesc: string
    proceduralRerollBtn: string
    proceduralWaterLabels: Record<string, string>
    librarySectionTitle: string
    libraryUploadBuildingBtn: string
    libraryUploadPropBtn: string
    libraryImportPackBtn: string
    libraryExportPackBtn: string
    libraryEmptyHint: string
    libraryAddedToast: string
    packImportedToast: (name: string) => string
    packImportFailedToast: string
    assetPackSelectLabel: string
    assetPackDefaultOption: string
    hd2dPitchLabel: string
    hd2dStreetBtn: string
    hd2dOverlookBtn: string
    hd2dRenderModeHd2d: string
    hd2dRenderModeClassic2d: string
    hd2dRoofPeekHint: string
    hd2dPlacePropBtn: string
    hd2dPlaceCancelBtn: string
    hd2dPlaceHintOk: string
    hd2dPlaceHintBlocked: string
    trpgFeedBtn: string
    trpgFeedTitle: string
    trpgFeedTabAll: string
    trpgFeedTabDrama: string
    trpgFeedTabChecks: string
    trpgFeedEmpty: string
    feedDayDivider: (day: number) => string
    autoPaceRunning: (speed: number) => string
    autoPacePaused: string
    triggerCauseLabels: Record<string, string>
    formatWorldEffect: (effect: {
      type: string
      actorName?: string
      targetName?: string
      locationName?: string
      detail?: string
    }) => string
    formatScenarioBeat: (beat: {
      kind: string
      phase?: string
      eventKey?: string
      actorName?: string
      targetName?: string
      detail?: string
      winner?: string
      round?: number
    }) => string
    scenarioHud: Record<
      string,
      {
        onboardingSteps: [string, string, string]
        feedBtn: string
        feedTitle: string
        tabAll: string
        tabDrama: string
        tabChecks: string
        emptyHint: string
        chronicleLabel: string
        cozyStatusLabel?: string
        cozyResidentsCount?: (count: number) => string
      }
    >
    hd2dTopologyLabel: string
    hd2dTopologies: Record<string, { label: string; desc: string }>
    hd2dBuildHouseBtn: string
    hd2dBuildHintOk: string
    hd2dBuildHintBlocked: string
    hd2dHouseBuiltToast: string
    werewolfTitle: string
    werewolfPhases: Record<string, string>
    werewolfRoles: Record<string, string>
    werewolfNextPhaseBtn: string
    werewolfToggleHideBtn: (hidden: boolean) => string
    werewolfResetBtn: string
    werewolfWinnerBanner: (winner: string) => string
    werewolfAliveCount: (alive: number, total: number) => string
    werewolfExiledTag: string
    werewolfFallenTag: string
    werewolfLogLabels: Record<string, string>
    battleRoyaleTitle: string
    battleRoyaleTideLabel: (ring: number, max: number) => string
    battleRoyaleAdvanceBtn: string
    battleRoyaleResetBtn: string
    battleRoyaleAliveCount: (alive: number, total: number) => string
    battleRoyaleWinnerBanner: (name: string) => string
    battleRoyaleLogLabels: Record<string, string>
    // HD-2D Native World Forge Studio
    hd2dForgeTitle: string
    hd2dForgeSub: string
    hd2dForgeTabTerrain: string
    hd2dForgeTabTemplates: string
    hd2dForgeTabBuildings: string
    hd2dForgeTabProps: string
    hd2dForgeTabVault: string
    hd2dForgeApplyWorldBtn: string
    hd2dForgeWorldAppliedToast: string
    hd2dForgeTimeLabel: string
    hd2dForgeWeatherLabel: string
    hd2dForgeWeatherSunny: string
    hd2dForgeWeatherRainy: string
    hd2dForgeBuildHint: string
    hd2dForgeBuiltListTitle: string
    hd2dForgeBuiltEmpty: string
    hd2dForgePlaceNowBtn: string
    hd2dForgePropHint: string
    hd2dForgeOpenLiveConsoleBtn: string
    hd2dMapTemplates: Record<string, { label: string; desc: string }>
    hd2dTemplateHint: string
    hd2dTemplateSaveTitle: string
    hd2dTemplateNamePlaceholder: string
    hd2dTemplateDescPlaceholder: string
    hd2dTemplateSaveBtn: string
    hd2dTemplateApplyBtn: string
    hd2dTemplateAppliedToast: string
    hd2dTemplateSavedToast: string
    hd2dTemplateDeletedToast: string
    hd2dTemplateClearBtn: string
    hd2dTemplateClearedToast: string
    hd2dTemplateBuiltinTag: string
    hd2dTemplateCustomTag: string
    hd2dTemplateCounts: (buildings: number, props: number) => string
    hd2dBuildCustomNamePlaceholder: string
    hd2dRotateHint: (deg: number) => string
    hd2dPropRenameBtn: string
    hd2dPropRenamedToast: string
    wizardMapTemplateLabel: string
    wizardMapTemplateNone: string
    wizardTemplateUniversalTab: string
    browseAllSkinsBtn: (count: number) => string
    skinGalleryTitle: string
    skinGallerySub: string
    skinGalleryActiveTag: string
    hd2dForgePropCatAll: string
    hd2dForgePropCatLights: string
    hd2dForgePropCatCivic: string
    hd2dForgePropCatCamp: string
    hd2dForgePropCatCraft: string
  }
}

const zhCN: TownCopy = {
  brandTitle: '世界志 · 晨雾镇',
  brandSubtitle: 'DiceFrame 生态 AI 模拟小镇样板间',
  backToDiceframe: '返回 DiceFrame',
  lobbyContinue: '继续小镇生活',
  lobbyNewTown: '创建 / 种子造镇',
  lobbyJoinFriend: '加入好友小镇',
  lobbySettings: '美术与模型说明',
  lobbySavesTitle: '我的小镇存档',
  lobbyEmptyHint: '还没有创建小镇，点击上方按钮开启第一块领地。',
  lobbyDeleteConfirm: '确定删除这座小镇存档吗？',
  lobbyDelete: '删除',
  lobbyEnter: '进入小镇',
  lobbyOfficialBadge: '官方示范',
  lobbySeedLabel: '地图种子码',
  lobbySeedPlaceholder: '留空或输入任意字符，如 MIST-2026',
  lobbyRandomSeed: '随机种子',
  lobbyTownNameLabel: '小镇名称',
  lobbyTownNameDefault: '晨雾镇',
  lobbyThemeLabel: '世界题材与风貌模板',
  lobbyBiomeLabel: '地形风貌',
  lobbyLorebooksOptional: '绑定 DiceFrame 世界书（可选，对话自动注入设定）',
  lobbyCreateConfirm: '生成并入住',
  questTrackerTitle: '当前目标',
  questAllDone: '新手目标全部达成！自由扩建与竞标称霸全镇吧。',
  questCompletedToast: (title, gold) => `目标达成「${title}」！奖励 +${gold}G`,
  welcomeGotIt: '明白，开始打理领地！',
  caravanBannerArrived: (name) => `${name} 已进镇！按 [M] 参与密封竞价抢大单`,
  caravanCountdown: (name, days) => `${name} 还有 ${days} 天进镇收购`,
  caravanBidTitle: '商队密封逆向竞标（报价比竞争对手更低即中标）',
  caravanBidLabel: '你的单价报价（G）',
  caravanBidSubmit: '提交密封报价',
  caravanWonToast: (earned, playerBid, rivalBid) => `竞标大胜！你报价 ${playerBid}G 击败对手 ${rivalBid}G，入账 +${earned}G！`,
  caravanLostToast: (playerBid, rivalBid) => `竞争对手以 ${rivalBid}G 抢走了大单（你的报价 ${playerBid}G），下次更狠一点！`,
  projectHeader: '全镇复兴冠名工程',
  projectProgress: (wood, reqWood, gold, reqGold) => `建材 ${wood}/${reqWood} · 资金 ${gold}/${reqGold}G`,
  projectNamePlaceholder: '输入建成后的永久冠名…',
  projectContributeBtn: '捐助 4 原木 + 40G',
  projectCompletedBadge: (name) => `已竣工并永久冠名「${name}」`,
  dfBridgeTitle: 'DiceFrame 生态联动（只读无污染）',
  dfImportCharacterTitle: '从 DF 角色卡库邀请居民入住',
  dfImportCharacterEmpty: '当前 DF 角色卡库暂无卡片，去 DF「角色」页导入 ST 卡或新建角色卡即可邀请！',
  dfImportCharacterBtn: '邀请入住',
  dfImportCharacterDone: (name) => `${name} 已从 DiceFrame 角色卡搬入小镇！`,
  dfLorebooksTitle: '绑定 DF 世界书作为小镇背景百科',
  dfLorebooksEmpty: '当前 DF 尚无世界书，前往 DF「世界资料」创建后即可勾选绑定。',
  dfLorebooksSaved: '小镇世界书绑定已更新！',
  foodDiminishedHint: '（近期吃腻了同类食物，体力回复减半）',
  dialogueAiBadgeLlm: (model, loreHits) => (loreHits > 0 ? `DF AI · ${model} · 世界书×${loreHits}` : `DF AI · ${model}`),
  dialogueAiBadgeFallback: '本地规则响应（在 DF 设置配好模型即自动切换真 AI）',
  dialogueSending: '对方正在思考…',
  toolUpgradeTitle: '铁匠工坊 · 农具升级',
  toolUpgradeBtn: (lvl, gold, ore) => `升级至 Lv.${lvl}（消耗 ${gold}G + ${ore} 铁矿）`,
  toolUpgradeMax: '已锻造至最高级大师农具（劳作体力消耗减半 + 采矿翻倍）',
  toolUpgradedToast: (lvl) => `农具已升级至 Lv.${lvl}！劳作更省力、挖矿产量提升！`,
  fishedToast: (item) => `钓到了一尾新鲜的 ${item}！`,
  minedToast: (item, qty) => `敲下矿石：${item} ×${qty}！`,
  mailboxTitle: '居民来信与馈赠',
  mailboxEmpty: '信箱里暂无未读来信，过几天邻居们会给你写信或送物资。',
  mailboxClaimBtn: '查收赠礼',
  mailboxClaimedToast: (gold) => `已查收居民来信与物资（+${gold}G）！`,
  mailNotes: {
    tip_rival: '听说对手商人在暗中炒高热门商品，顺手送你点物资备战！',
    rain_gift: '雨天路滑不用浇地，送你几份储备材料，晚上客栈/酒馆见！',
  },
  shareTitle: '好友联机（复用 DF 单端口 9876 / 隧道）',
  shareDesc: '开启后复制分享链接发给好友（局域网或开启 DF 隧道穿透即可），好友免登录直接全屏进镇实时同步。',
  shareEnableBtn: '开启联机分享',
  shareCopyBtn: '复制邀请链接',
  shareDisableBtn: '关闭联机',
  shareCopiedToast: '好友联机链接已复制到剪贴板！',
  onlinePeersBadge: (count) => `在线 ${count} 人`,
  exportNpcBtn: '导出 DF 角色卡',
  exportNpcToast: (name) => `已将 ${name} 导出为 DiceFrame 角色卡 JSON！`,
  fishHintTag: '点击水边可钓鱼 · 点击矿洞/矿石可挖矿',
  wizardTitle: '新建小镇与角色定制',
  wizardPlayerSection: '领主形象与出身天赋',
  wizardPlayerNameLabel: '你的称呼',
  wizardPlayerNameDefault: '镇长',
  wizardHairColor: '发色',
  wizardOutfitColor: '服饰',
  wizardOriginLabel: '出身背景（影响开局资源）',
  wizardOrigins: {
    farmer: { title: '世家农人', perk: '上限体力 120 · 开局额外种子' },
    merchant: { title: '行商传人', perk: '开局资金 600G · 初始商誉 60' },
    miner: { title: '山野矿匠', perk: '初始 Lv.2 精良工具 · 额外铁矿' },
  },
  wizardPlayStyleLabel: '游玩风格',
  wizardPlayStyles: {
    cozy: { title: '佛系田园', desc: '均衡节奏，耕种、垂钓与交友并重' },
    rival: { title: '商战竞标', desc: '聚焦行商逆向竞价、自营货架与高价抢单' },
    sandbox: { title: '沙盒造镇', desc: '开局默认解锁造物笔刷，自由规划河道建筑' },
  },
  wizardPreviewTitle: '实时种子地形预览',
  wizardPreviewLegend: '草地 · 溪湖 · 道路 · 广场 · 领地',
  wizardDfCardsOptional: '开局邀请 DF 角色卡居民入住（可选）',
  fishingTitle: '清溪垂钓',
  fishingHint: '按住「拉线」或空格键让绿色浮标紧贴游动的鱼儿，蓄满进度条即可起竿！',
  fishingHoldBtn: '按住拉线 [Space]',
  fishingProgress: '上钩进度',
  fishingCancel: '收竿离开',
  fishingPerfectToast: (item, qty) => `完美起竿！钓获 ${item} ×${qty}！`,
  mineTitle: '黑岩矿脉探险（1–10 层）',
  mineDepthBadge: (depth) => `已解锁至第 ${depth} 层`,
  mineFloorLabel: (floor) => `第 ${floor} 层`,
  mineStaminaCost: (cost) => `消耗 ${cost} 体力`,
  mineLootHint: (floor) =>
    floor >= 5
      ? '产出：粗铁矿 + 秘银矿 + 灵晶石'
      : floor >= 3
        ? '产出：粗铁矿 + 秘银矿'
        : '产出：粗铁矿',
  mineDescendBtn: '下矿开采',
  mineEvents: {
    vein_normal: '顺利凿开了一处富矿脉。',
    treasure_chest: '在岩缝中发现遗落宝箱，获得额外金币！',
    rockfall_dodge: '遭遇轻微落石，灵巧闪避（额外消耗 5 体力）。',
  },
  mineReportToast: (floor, lootText, bonusGold) =>
    bonusGold > 0
      ? `第 ${floor} 层开采收获：${lootText}，宝箱 +${bonusGold}G！`
      : `第 ${floor} 层开采收获：${lootText}`,
  shopTitle: '自营店铺货架（AI 镇民自主进店选购）',
  shopStatsBadge: (decor, rep) => `装潢美学 ${decor} · 商誉 ${rep}（越高越能卖出高溢价）`,
  shopItemLabel: '上架商品',
  shopQtyLabel: '数量',
  shopPriceLabel: '单价 (G)',
  shopListBtn: '摆上货架',
  shopOpenStallBtn: '立即开张迎客',
  shopRemoveBtn: '下架',
  shopEmpty: '货架空空如也。上架精酿、菜肴或矿石，AI 邻居会在开张或次日进店买走！',
  shopListedToast: (item, qty, price) => `已将 ${item} ×${qty} 以 ${price}G/份摆上货架`,
  shopSettledToast: (soldCount, earned, repDelta) =>
    `店铺成交 ${soldCount} 笔，入账 +${earned}G（商誉 ${repDelta >= 0 ? `+${repDelta}` : repDelta}）`,
  shopSettledEmptyToast: '路过居民看了一圈觉得定价偏高，暂未成交，试试降价或提升装潢分！',
  festivalTitle: '小镇季度庆典评比',
  festivalActiveBanner: (name) => `今日盛事「${name}」开启！按 [M] 提交得意之作争夺冠军奖杯`,
  festivalCountdown: (name, days) => `${name} 还有 ${days} 天开幕`,
  festivalTrophies: (count) => `冠军奖杯 ×${count}`,
  festivalSubmitLabel: '挑选一件镇店之宝参评（市价 + 装潢分 + 商誉综合计分）',
  festivalSubmitBtn: '提交参评',
  festivalWonToast: (prize, score, rival) => `夺得庆典冠军！你的评分 ${score} 击败对手 ${rival}，奖金 +${prize}G！`,
  festivalLostToast: (prize, score, rival) => `获得庆典优胜奖（${score} vs ${rival}），参与奖 +${prize}G！`,
  bondLabels: {
    stranger: '初识',
    acquaintance: '熟稔',
    best_friend: '挚友',
    partner: '羁绊伴侣',
  },
  deepenBondBtn: '深化羁绊',
  bondUpgradedToast: (name, bondLabel) => `你与 ${name} 的关系晋升为「${bondLabel}」！`,
  bondTrustLowToast: (required) => `好感信任度尚未达到 ${required}，多聊聊天或送点礼物吧！`,
  ttsSpeakBtn: '朗读',
  godEventTitle: '房主世界事件广播（随时触发突发大事件）',
  godEventDesc: '作为领地房主，你可以随时向全镇广播奇遇或集市热潮，驱动 AI 居民产生连锁反应。',
  godEvents: {
    festival_now: '提前召开小镇庆典',
    caravan_now: '召唤北方商队进镇',
    gold_rush: '爆发矿石灵晶行情暴涨',
    blessing_rain: '降下丰收甘霖（全农田催熟）',
  },
  godEventToast: (label) => `世界事件已生效：${label}`,
  hudDecor: '装潢',
  hudReputation: '商誉',
  hudMineQuick: '矿洞',
  lobbyCancel: '取消',
  lobbyJoinHint: '多人联机复用 DiceFrame 现有单端口（9876）与隧道穿透，Phase 3 接入实时同步后即可粘贴好友分享码直连。',
  lobbyShareCodeLabel: '好友邀请码 / 链接',
  lobbyShareCodePlaceholder: '粘贴完整分享链接，或格式：小镇ID:分享码',
  lobbyJoinAction: '前往连接',
  lobbyComingSoonTag: 'Phase 3 联机同步即将接入',
  lobbyArtPackNote: '当前样板间使用零生图门槛的程序化标准槽位渲染；Phase 1.6 起可直接替换为离线 AI 精绘美术包（.artpack），普通玩家全程无需生图 API Key。',
  biomes: { valley: '河谷田园', lakeside: '湖畔商埠', forest: '林间秘境' },
  seasons: { spring: '春', summer: '夏', autumn: '秋', winter: '冬' },
  weather: { sunny: '晴朗', rainy: '细雨' },
  dayFormat: (year, season, day) => `第 ${year} 年 · ${season}季 第 ${day} 日`,
  hudMenu: '菜单',
  hudPause: '暂停',
  hudPlay: '正常',
  hudFast: '2× 加速',
  hudToggleWeather: '切换晴雨',
  hudSleep: '入睡结算',
  hudBuildMode: '建造 [B]',
  hudSandboxBadge: '沙盒造物中',
  hudControlsHint: 'WASD / 点击移动 · 左键劳作或交谈 · 1-8 切工具 · E 背包 · R 居民 · M 行情',
  hudGold: '金币',
  hudStamina: '体力',
  hudGazetteTitle: '小镇动态',
  hudExpand: '展开',
  hudCollapse: '收起',
  tools: {
    hoe: { label: '铁锄', hint: '开垦草地为农田' },
    watercan: { label: '水壶', hint: '浇湿农田促进生长' },
    seed_wheat: { label: '麦种', hint: '在耕地上种下黄金小麦' },
    seed_berry: { label: '浆果种', hint: '在耕地上种下晨露浆果' },
    harvest: { label: '镰刀', hint: '收获成熟作物' },
    build_fence: { label: '木栅栏', hint: '在空地摆放木栅栏' },
    build_barrel: { label: '酿酒桶', hint: '摆放精酿作坊' },
    build_lamp: { label: '暖光路灯', hint: '摆放夜晚自动亮起的路灯' },
    build_pot: { label: '装饰花盆', hint: '摆放花盆提升领地装潢美学分' },
    build_stall: { label: '自营货摊', hint: '摆放自营摊位大幅提升店铺客流与装潢分' },
  },
  tabs: {
    bag: '背包与制作 [E]',
    residents: '居民与合同 [R]',
    market: '行情与早报 [M]',
    system: '系统与沙盒 [ESC]',
  },
  bagTitle: '随身行囊',
  bagEmpty: '行囊空空如也，去耕种或集市看看吧。',
  bagCraftTitle: '手工与作坊酿造',
  bagCraftAle: '精酿麦酒',
  bagCraftAleDesc: '消耗 2 份黄金小麦，售价高且深受酒馆欢迎',
  bagCraftAction: '酿造 1 桶',
  bagEatAction: '食用 (+25体力)',
  residentsTitle: '镇上居民',
  residentsTrust: '信任度',
  residentsGold: '身家',
  residentsTierDeep: '核心 AI 角色',
  residentsTierRoutine: '日常居民',
  residentsMemories: '近期记忆',
  residentsNoMemory: '暂未留下特别印象。',
  residentsContractsTitle: '生效中的权威契约',
  residentsNoContracts: '尚未签订任何长期合作契约，去和镇民聊聊生意吧。',
  residentsTalk: '前往交谈',
  marketTitle: '晨雾集市行情',
  marketPrice: '市价',
  marketStock: '库存',
  marketSellOne: '卖 1 份',
  marketBuyOne: '买 1 份',
  marketGazetteHeader: '小镇公告板早报',
  systemTitle: '小镇管理与设置',
  systemSaveNow: '立即保存进度',
  systemSavedToast: '小镇进度已安全保存',
  systemSandboxToggle: '开启房主沙盒造物笔刷',
  systemSandboxDesc: '开启后可直接用笔刷在地图上绘制地表、河流、树木与路灯。',
  systemSoundToggle: '游戏交互音效',
  systemReturnLobby: '返回世界志大厅',
  systemReturnDf: '返回 DiceFrame 主界面',
  systemBrushLabel: '当前造物笔刷',
  brushes: {
    grass: '草地',
    dirt_path: '泥土路',
    stone_path: '石板路',
    water: '溪水',
    tree: '树木',
    lamp: '暖光路灯',
    clear: '清除物件',
  },
  dialoguePlaceholder: '输入想说的话，比如询问行情、闲聊或谈供货合作…',
  dialogueSend: '发送',
  dialogueTrade: '打开集市',
  dialogueGift: '赠礼 (+好感)',
  dialogueContract: '拟定合作契约',
  dialogueClose: '告辞 [ESC]',
  contractHeader: '晨雾镇正式合作契约',
  contractSeal: '权威账本见证',
  contractTermsLabel: '约定条款',
  contractPayoutLabel: '每日固定分红 / 货款',
  contractDurationLabel: '履约期限',
  contractSign: '签字生效',
  contractDecline: '再考虑一下',
  contractSignedNotice: (name) => `已与 ${name} 签订合作契约并写入小镇账本！`,
  items: {
    seed_wheat: '黄金麦种',
    seed_berry: '晨露浆果种',
    wheat: '黄金小麦',
    berry: '晨露浆果',
    bread: '窑炉麦包',
    ale: '精酿麦酒',
    grilled_fish: '炭烤溪鱼',
    carp_feast: '锦鲤盛宴',
    iron_ore: '粗铁矿石',
    silver_ore: '秘银矿石',
    crystal: '星辉水晶',
    steel_ingot: '精炼钢锭',
    river_fish: '清溪河鱼',
    golden_carp: '金鳞锦鲤',
    wood: '原木',
    fence: '木栅栏',
    brew_barrel: '橡木酿酒桶',
    lamp: '铸铁暖光路灯',
    flower_pot: '陶土花盆',
    shop_stall: '自营木货摊',
  },
  roles: {
    smith: '铁匠铺主理人',
    innkeeper: '晨雾酒馆老板娘',
    merchant: '野心竞争商人',
    apprentice: '怀揣创业梦的学徒',
  },
  personalities: {
    smith: '手艺精湛、直爽重信诺，长期缺优质矿石与农具订单。',
    innkeeper: '消息灵通、精明热心，每晚酒馆都是全镇八卦与商机中心。',
    merchant: '嗅觉敏锐的对手商人，会紧盯高利润品类并随时准备抢单。',
    apprentice: '勤奋肯干但兜里没钱，愿意签长期帮工合同攒创业本金。',
  },
  greetings: {
    smith: '“叮当——正好歇口气！你这把锄头还顺手吗？最近铁矿涨得厉害，有好货源记得先找我。”',
    innkeeper: '“欢迎光临晨雾酒馆！听说北方商队这几天高价收精酿麦酒，手里有麦子可别贱卖了。”',
    merchant: '“呵，新来的农场主？晨雾镇的生意可没那么好做，咱们市场见真章。”',
    apprentice: '“早安！如果你地里忙不过来，或者缺人跑腿供货，给我开份合理工钱我就干！”',
  },
  structures: {
    farmhouse: '你的农舍',
    smithy: '艾琳铁匠铺',
    tavern: '晨雾酒馆',
    general_store: '杂货与集市',
    mine_entrance: '黑岩矿洞',
    notice_board: '小镇公告板',
  },
  toasts: {
    noStamina: '体力见底了！吃点浆果或点击右上角「入睡结算」迎接明天。',
    needSeed: '行囊里没有这种种子了，去集市 [M] 买一些吧。',
    needSoil: '需要先用「铁锄 [1]」把草地开垦成农田才能播种。',
    cannotPlantHere: '这块地已经被占用或无法耕种。',
    harvested: (item, qty) => `收获了 ${item} ×${qty}！`,
    watered: '农田已浇透水，明天作物会茁壮成长。',
    tilled: '开垦了一块松软的耕地。',
    placed: (item) => `已在领地摆放：${item}`,
    blockedTile: '这里有障碍物或水面，无法摆放。',
    sold: (item, gold) => `卖出 ${item}，收入 +${gold}G`,
    bought: (item, gold) => `购入 ${item}，花费 -${gold}G`,
    notEnoughGold: '金币不足！',
    notEnoughItems: '所需材料不足！',
    crafted: (item) => `制作成功：${item} ×1`,
    gifted: (npc) => `${npc} 开心收下了你的礼物，信任度提升了！`,
    newDay: (day, payout) =>
      payout > 0
        ? `新的一天（第 ${day} 日）到来！农田已结算，契约分红到账 +${payout}G。`
        : `清晨降临（第 ${day} 日），体力已完全恢复！`,
    recoveredStamina: (amount) => `品尝了美味浆果，恢复体力 +${amount}`,
  },
  npcReplies: {
    priceInquiry: (item, price) => `“按今天集市行情，${item} 大约能卖到 ${price}G 一份。要是赶上商队进镇还能再涨一截！”`,
    contractPrompt: (item, payout) => `“行啊，信得过你！如果你愿意长期合作，我可以按日结给你 ${payout}G（重点围绕 ${item} 业务）。点下方「拟定合作契约」咱们正式签字！”`,
    friendlyChat: (name) => `“今天镇上风挺舒服的。对了，${name} 最近一直在盘算怎么扩大生意，咱们回头酒馆接着聊！”`,
    rainComment: '“这场雨下得正是时候，今天省得自己一桶桶浇地了，快进屋暖暖吧。”',
    nightComment: '“天色不早了，路灯都亮起来啦。晚上来酒馆转转，大家都在那儿聊白天的买卖呢。”',
  },
  initialGazette: [
    '欢迎入住晨雾镇！先用铁锄 [1] 开垦农舍旁的草地，播下麦种并浇水吧。',
    '北方商队预告：近期精酿麦酒与晨露浆果收购需求旺盛。',
    '艾琳铁匠铺与晨雾酒馆已开门迎客，走近居民点击即可对话或拟定长期契约。',
  ],
  v2: {
    playSim: '演绎',
    pauseSim: '暂停',
    nextBeat: '下一幕',
    paceHint: (speed) => `对话与世界节奏 ${speed}x · 点击切换 0.5x / 1x / 2x`,
    runningBadge: '演化中',
    pausedBadge: '已暂停',
    worldIntroBtn: '世界观',
    worldIntroTitle: '当前世界剧本与剧目脉络',
    godDirectorBtn: '上帝导演',
    enterAvatarBtn: '进入化身',
    exitAvatarBtn: '回到上帝视角',
    marketDockBtn: '集市经营',
    menuDockBtn: '手账菜单',
    mindBadge: '心里',
    followCamBtn: '跟随镜头',
    followingBadge: '跟随中',
    unfollowCamBtn: '取消跟随',
    liveFeedTitle: '全镇动态',
    liveFeedEmpty: '点击上方「演绎」或「下一幕」，观察镇民自主相遇、飙戏与八卦扩散。',
    liveFeedToggle: '动态',
    inspectorTabs: {
      live: '实况对白',
      relations: '关系记忆',
      director: '导演干预',
      avatar: '化身互动',
    },
    whisperLabel: '私密耳语 / 托梦（下一幕立即触发）',
    whisperPlaceholder: '例如：你忽然怀疑柜台后的账本少了一页，立刻找人对质…',
    whisperSendBtn: '送出耳语',
    whisperSentToast: (name) => `已向 ${name} 托梦耳语！下一幕将优先上演 TA 的反应。`,
    editProfileTitle: '实时热改角色人设',
    editRoleLabel: '身份头衔',
    editPersonalityLabel: '性格与隐藏动机',
    saveProfileBtn: '保存人设',
    profileSavedToast: (name) => `${name} 的人设与动机已实时生效！`,
    sandboxOpenBtn: '架空对话（不污染主线）',
    sandboxTitle: '架空沙盒对话',
    sandboxSubtitle: '携带该角色此刻全部实时记忆与内心戏，伪装任意身份单独试探，绝不改变主线存档。',
    sandboxDisguiseLabel: '伪装身份',
    sandboxDisguises: ['陌生旅人', '旧日故人', '暗访密探', '竞争宿敌', '神秘送信人'],
    sandboxInputPlaceholder: '以伪装身份向 TA 发问或试探…',
    sandboxSendBtn: '试探',
    sandboxResetBtn: '清空会话',
    godEventsTitle: '上帝导演台 · 世界事件卡',
    godEventsSubtitle: '一键空投突发变故，全镇居民记忆同步刷新并在下一幕立刻发酵。',
    godEventCards: [
      { kind: 'anonymous_letter', title: '神秘匿名信', desc: '有人在广场布告栏钉下一封没有落款的密信，全镇议论纷纷', tone: 'indigo' },
      { kind: 'secret_rumor', title: '午夜惊天秘闻', desc: '酒馆传出劲爆流言，宿敌与旧情人各自心虚试探', tone: 'rose' },
      { kind: 'blessing_rain', title: '骤雨封桥', desc: '大雨倾盆浇透农田，镇民聚在檐下与酒馆低声密谈', tone: 'sky' },
      { kind: 'caravan_now', title: '商队提前入镇', desc: '大商队突然抵达集市，立刻开启密封逆向竞价', tone: 'amber' },
      { kind: 'festival_now', title: '提前开启庆典', desc: '张灯结彩举办斗酒/丰收庆典，提交珍品争夺金奖', tone: 'emerald' },
      { kind: 'gold_rush', title: '矿脉暴涨潮', desc: '铁矿与晶石行情一夜飙升，商会与铁匠铺争相抢货', tone: 'violet' },
    ],
    customEventPlaceholder: '（可选）自定义匿名信或秘闻内容，留空则使用默认剧本…',
    noRelationsYet: '尚未建立显著关系网，继续演绎将自然演化出盟友与宿敌。',
    noSpeechYet: '该居民暂未在本场留下台词记录。',
    noMemoriesYet: '暂无记忆条目。',
    regionNames: {
      farmhouse: '小院农舍',
      farm: '溪畔田园',
      bridge: '拱桥渡口',
      river_bank: '清溪河岸',
      tavern: '酒馆茶楼',
      smithy: '锻造工坊',
      plaza: '中央广场',
      store: '市集商铺',
      mine: '山谷矿洞',
    },
    stageListening: '点击任意居民头像跟随观察，或点「下一幕」立刻推进剧情',
    avatarBarHint: '化身模式：WASD/点击地图移动 · 点击河岸钓鱼 · 点击矿洞下矿 · 点击农田耕作',
    avatarModeToastOn: '已切入「化身模式」！用 WASD 或点击地面以 4 方向动画自由走动、进屋与角色面对面交谈。',
    avatarModeToastOff: '已回到「上帝观剧视角」，可自由拖拽缩放俯瞰全镇众生相。',
    zoomReset: '适应全图',
    liveModeBtn: '运行模式',
    replayModeBtn: '回放模式',
    replayScrubLabel: (idx, total) => `历史回放 · 第 ${idx} / ${total} 幕`,
    replayEmpty: '先运行几幕剧情即可随时拖动时间轴回放精彩瞬间。',
    forkTimelineBtn: '分叉新时间线',
    forkedToast: (name) => `已创建平行时间线「${name}」！可尝试不同的上帝干预走向。`,
    cluesTitle: '本场核心线索与秘密',
    cluesLocked: '尚未揭晓 · 继续演进或试探角色解锁',
    clueUnlockedToast: (title) => `解锁关键线索：「${title}」！`,
    needsLabels: { energy: '精力', social: '社交', curiosity: '好奇', peace: '安宁' },
    dfInviteBtn: '邀请 DF 角色卡',
    dfImportModalTitle: 'DiceFrame 角色卡入驻 · 21 帧 4 向形象工坊',
    dfImportModalSub: '将你收藏的 OC / 酒馆卡只读导入当前活世界，立绘 100% 沿用原卡，地图小人支持内置 21 帧素体或上传自定义 21 帧绿幕图自动抠图。',
    wardrobePickLabel: '选择 21 帧 4 方向走路素体（零费用即选即用）',
    customSpriteTitle: '进阶：上传专属 21 帧绿幕走路表（自动绿幕抠图）',
    customSpriteDesc: '下载 21 帧标准姿势骨架图 + 复制提示词，用网页 Gemini 或任意图生图模型 1 次生成，拖入下方即自动抠绿幕裁切生效！',
    customSpriteDownloadTpl: '下载 21 帧骨架参考图',
    customSpriteCopyPrompt: '复制 21 帧生成提示词',
    customSpriteUploadBtn: '上传 21 帧绿幕 PNG',
    customSpriteReady: '专属 21 帧精灵已抠图就绪！',
    customSpriteCopiedToast: '已复制 21 帧精灵图生成提示词！',
    avatarSkinLabel: '切换化身 21 帧外观',
    lobbyFeaturedTitle: '走进一座活着的世界',
    lobbyFeaturedSub: '挑选示范世界即刻启程，或自由定制地形、居民群像与世界书。',
    lobbyPlayWorldBtn: '快速开局',
    lobbyResumeWorldBtn: '继续此世界',
    lobbyCustomizeWorldBtn: '自定义创建',
    lobbyContinueLatestLabel: '继续上次旅程',
    lobbyWorldsSectionLabel: '精选示范世界',
    lobbySavedTimelinesTitle: '我的时间线存档',
    lobbySaveMeta: (day, npcCount, seed) => `第 ${day} 天 · ${npcCount} 位居民 · #${seed}`,
    lobbyEmptyCtaBtn: '创建你的第一座小镇',
    lobbyAiOnline: 'AI 已就绪',
    lobbyAiOffline: '配置 AI',
    lobbyBrandV3Title: '世界志',
    lobbyBrandV3Sub: 'DiceFrame Worlds',
    castCountBadge: (n) => `${n} 位居民`,
    castListTitle: '角色列表',
    backToLobbyBtn: '切换世界',
    interactHint: (name) => `点击前往交互：${name}`,
    hoveredObjectToast: (name, desc) => `【${name}】${desc}`,
    speakingBadge: '对话中',
    codexTabCast: '居民名录',
    codexTabClues: '卷宗线索',
    codexTabChronicle: '世界手记',
    hotbarAvatar: '化身入世',
    hotbarExitAvatar: '退出化身',
    hotbarDirector: '神谕导演',
    hotbarCards: '角色卡',
    hotbarClues: '卷宗',
    uiScaleLabel: '界面缩放',
    uiScaleReset: '重置',
    displaySettingsBtn: '显示设置',
    talkingToLabel: (name) => `对话对象：${name}`,
    avatarWalkGuide: 'WASD / 方向键移动 · 点击地面寻路 · 点击场景互动',
    minimizeStageBtn: '收起台词',
    expandStageBtn: '展开对白',
    spritePromptBuilder: (name, desc) =>
      [
        '参考示例图片（reference-21frame.png），绘制一张清晰的游戏角色精灵图（spritesheet）。',
        `角色名称：${name}`,
        `角色外观与设定：${desc}`,
        '要求：采用 Q 版风格，严格按照 6列×5行 网格排列在纯绿色背景（#00B000）上，无文字、无网格线。',
        '第1行向左走6帧；第2行向下走6帧；第3行向上走6帧；第4行前3列为正/背/左站立待机图；第5行空白。宽高比 1:1。',
      ].join('\n'),
  },
  v4: {
    themeLabel: '界面配色',
    themeObsidian: '深墨鎏金',
    themeParchment: '暖羊皮白昼',
    soundLabel: '音效开关',
    soundOn: '开启',
    soundOff: '静音',
    aiSetupBtn: 'AI 与生图配置',
    aiSetupTitle: '世界志 · AI 服务商与生图引导',
    aiSetupSubtitle: '直接复用 DiceFrame 统一服务商目录（ai_providers），无需跳出小镇即可完成配置与连通测试。',
    aiLlmLabel: '文本对话 / 剧本大模型 (LLM)',
    aiImageGenLabel: '美术素材生图接口 (ImageGen)',
    aiReadyBadge: '已就绪',
    aiNotConfiguredBadge: '未配置',
    aiDisabledBadge: '已停用',
    aiTabRouting: '模型分配',
    aiTabProviders: '服务商目录',
    aiOpenFullSettingsBtn: 'DiceFrame 完整设置',
    aiSelectProviderLabel: '绑定服务商',
    aiSelectProviderPlaceholder: '请选择服务商…',
    aiEnableImageGenLabel: '启用 AI 生图（立绘 / 21 帧行走图 / 道具）',
    aiSaveRoutingBtn: '保存模型分配',
    aiAddProviderBtn: '新增服务商',
    aiDeleteProviderBtn: '删除服务商',
    aiDeleteProviderConfirm: '确定删除该服务商？与其绑定的模型引用和密钥将同步清理。',
    aiKeySavedPlaceholder: '已保存密钥（留空保持不变）',
    aiModelsListLabel: '常用模型列表（逗号分隔，供下拉速选）',
    aiNoProvidersHint: '尚未登记服务商，请先在「服务商目录」添加对话或生图服务商。',
    aiProviderModelsCount: (n) => `${n} 个模型`,
    aiKeyPresentBadge: '已配密钥',
    aiKeyMissingBadge: '无密钥',
    aiSaveProviderBtn: '保存服务商',
    aiQuickAddTitle: '服务商连接与凭据（共享 ai_providers 目录）',
    aiProviderNameLabel: '服务商名称',
    aiBaseUrlLabel: '接口地址 (Base URL)',
    aiApiKeyLabel: 'API 密钥（本地模型可留空）',
    aiApiFormatLabel: '协议格式',
    aiLlmModelLabel: '主文本模型名',
    aiImageModelLabel: '生图模型名（可选）',
    aiSaveApplyBtn: '保存并启用',
    aiTestBtn: '测试连通',
    aiTestOk: '连通正常！',
    aiTestFail: '无法连接，请检查地址与密钥',
    aiSavedToast: 'AI 服务商配置已保存并生效',
    aiOfflineFallbackHint: '未配置 LLM 时仍可正常游玩离线剧本、掷骰检定、种田建造与造镇工坊。',
    aiImageFallbackTitle: '尚未配置生图 API？完全不影响造镇',
    aiImageFallbackDesc: '你可以随时在「造镇工坊」中下载 21 帧姿势参考图，用网页生图工具出图后直接拖拽上传，后端将自动完成绿幕抠图与脚底对齐。',
    doomClockLabel: '危机倒计时',
    doomClockRemaining: (rem, total) => `剩余 ${rem}/${total} 刻`,
    aquariumBadge: '自由漫游模式',
    interactPromptKey: 'E',
    interactTalkBtn: '交谈',
    interactCheckBtn: '检定',
    onboardingTitle: '欢迎来到 DiceFrame 世界志',
    onboardingSteps: [
      '1. 点击下方「化身」进入城镇，用 WASD 漫步并按 [E] 与附近居民交谈或发起检定',
      '2. 在「掷骰检定」中用侦查/洞悉/话术/潜行挖出命运种子隐藏线索，并正式指认真凶',
      '3. 打开「造镇工坊」可实时切换 HD-2D 地形拓扑与昼夜气候，或在 3D 场景空地直接建房与摆放灯火摆件',
    ],
    onboardingDismissBtn: '知道了',
    hotbarDice: '掷骰检定',
    hotbarForge: '造镇工坊',
    diceModalTitle: 'TRPG 行动检定与对质台',
    diceModalSubtitle: '每次检定都会真实改写角色信任、线索揭示与危机倒计时。',
    diceTargetLabel: '检定目标',
    diceSkillLabel: '选择技能',
    diceApproachPlaceholder: '（可选）简述你的行动手法，如：借倒茶之机观察袖口墨迹...',
    diceRollBtn: '掷骰检定',
    diceRolling: '骰子滚动中...',
    diceAccuseTab: '正式指认对质',
    diceCheckTab: '技能调查检定',
    diceAccuseTitle: '揭晓命运种子真相 · 发起终局对质',
    diceAccuseSelectLabel: '指认幕后之人（或选择达成和平契约）',
    diceAccuseMotivePlaceholder: '写下你的推理结论或动机陈述...',
    diceAccuseSubmitBtn: '敲定终局裁决',
    dicePeacePactOption: '不指认任何人 · 促成小镇和平契约',
    diceLogTitle: '近期检定记录',
    diceNoLogsYet: '尚未进行任何检定。靠近角色按 [E] 或直接在此发起调查！',
    skills: {
      perception: { label: '侦查', desc: '搜寻环境物证、足迹与暗格' },
      insight: { label: '洞悉', desc: '看穿谎言、微表情与隐藏心声' },
      persuasion: { label: '话术', desc: '套话、说服与提升居民信任' },
      stealth: { label: '潜行', desc: '暗中尾随、窃听与排查不在场证明' },
    },
    outcomes: {
      crit_success: '大成功！',
      success: '检定成功',
      failure: '检定失败',
      crit_failure: '大失败！',
    },
    clueKeys: {
      clue_nervous_alibi: '你在对方的证词里捕捉到了前后矛盾的时间破绽。',
      clue_midnight_sighting: '目击者低声透露：昨夜子时曾见过一道熟悉的身影匆匆离去。',
      clue_cleared_alibi: '暗中查证后发现此人确有可靠不在场证明，可排除首要嫌疑。',
      clue_physical_trace: '你在现场角落发现了一枚沾有特殊颜料/泥痕的关键物证！',
    },
    motiveKeys: {
      stolen_ledger: '私藏伪造账簿',
      broken_oath: '旧日违约背盟',
      hidden_heirloom: '失落传家信物',
      smuggled_relic: '私运禁物秘宝',
      secret_pact: '地下暗约交易',
    },
    endingModalTitle: '终局纪事卷轴',
    endingTrueCulprit: {
      title: '真相大白 · 完美结案',
      body: '人证物证俱全，幕后之人无从抵赖。晨雾散去，小镇在你的见证下重归安宁。',
    },
    endingLuckyArrest: {
      title: '险中破局 · 虽胜犹疑',
      body: '你的直觉命中了真正元凶，但因证据尚有缺口，镇上依然流传着不少未解的窃窃私语。',
    },
    endingWrongAccusation: {
      title: '冤案铸成 · 暗影遁逃',
      body: '无辜者蒙受指责，而真正的始作俑者趁乱抹去了最后痕迹，消失在暮色之中。',
    },
    endingPeacefulPact: {
      title: '化干戈为玉帛 · 和平契约',
      body: '你没有将任何人推上审判台，而是促成各方立下新约，让秘密化作共建小镇的契机。',
    },
    endingCulpritEscaped: {
      title: '危机倒计时归零 · 线索中断',
      body: '最后钟声敲响，幕后之人抢先一步带走关键物件，留下满城悬疑等待下一次轮回。',
    },
    endingTruthReveal: (culprit, motive) => `命运种子真相：幕后之人是「${culprit}」 · 核心动机：${motive}`,
    endingStatsLine: (clues, total, checks, day) => `第 ${day} 日结案 · 发现线索 ${clues}/${total} · 共掷骰 ${checks} 次`,
    endingForkBtn: '以此结局分叉新时间线',
    endingContinueBtn: '继续留在小镇游玩',
    wizardStudioTitle: '世界创建工坊 · 打造你的专属小镇',
    wizardQuickStartBtn: '一键开局',
    wizardRandomBtn: '随机灵感',
    wizardTabMode: '1. 世界与地形',
    wizardTabStory: '3. 剧本与世界观',
    wizardTabCast: '2. 居民定制',
    wizardTabRules: '4. 玩法与规则',
    wizardPlayModes: {
      trpg: { title: 'TRPG 跑团破案', desc: '启用命运种子、危机倒计时、技能检定与多结局卷轴' },
      aquarium: { title: '自由漫游观察', desc: '不设危机倒计时，轻松欣赏 AI 居民自主社交、八卦与日常演化' },
      sandbox: { title: 'GM 造物沙盒', desc: '无限资源自由升级建筑、替换贴图与编写世界事件' },
    },
    wizardArtStyleLabel: '美术风格预设（供生图提示词与场景基调使用）',
    wizardArtStyles: [
      { id: 'watercolor_rpg', label: '手绘水彩 RPG', prompt: 'Hand-painted warm storybook watercolor RPG town, crisp linework' },
      { id: 'ink_wuxia', label: '国风青绿水墨', prompt: 'Traditional Chinese blue-green ink wash town, lantern glow, Jiangnan canals' },
      { id: 'cozy_ghibli', label: '清新吉卜力田园', prompt: 'Sunlit lush pastoral village, painted clouds, cozy wooden roofs' },
      { id: 'steampunk_brass', label: '维多利亚黄铜蒸汽', prompt: 'Gaslamp brass clockwork cobblestone town, warm amber fog' },
      { id: 'dark_gothic', label: '克苏鲁迷雾海港', prompt: 'Misty coastal gothic harbor town, weathered stone piers, oil lanterns' },
    ],
    wizardCustomStylePlaceholder: '（可选）自定义画风补充描述...',
    wizardDoomPaceLabel: '危机倒计时节奏',
    wizardDoomPaces: [
      { ticks: 8, label: '紧凑 (8 刻)' },
      { ticks: 12, label: '标准 (12 刻)' },
      { ticks: 18, label: '舒缓 (18 刻)' },
      { ticks: 0, label: '不限时（自由漫游）' },
    ],
    wizardScenarioSourceLabel: '开局剧本',
    wizardScenarioBuiltin: '内置主题剧本',
    wizardScenarioCustom: '一句话定制 / AI 生成',
    wizardScenarioDfAdv: '导入 DF 冒险包',
    wizardScenarioPromptPlaceholder: '输入一句话灵感，例如：暴雨封桥之夜，镇上古钟楼的青铜钥匙不翼而飞...',
    wizardScenarioGenBtn: '生成剧本大纲',
    wizardScenarioTitleLabel: '剧本标题',
    wizardScenarioHookLabel: '开局悬念 / 导语',
    wizardScenarioEditPresetBtn: '微调文案',
    wizardScenarioPhasesLabel: '剧本阶段',
    wizardNoDfAdventures: '当前未检测到 DF 冒险包，可直接使用内置或自定义剧本。',
    wizardLoreTitle: '世界书（背景设定词条）',
    wizardLoreSub: '居民对话与剧情推演时会自动检索相关词条作为背景知识。',
    wizardLoreSummary: (entries, dfBooks) =>
      dfBooks > 0 ? `${entries} 条词条 · ${dfBooks} 本 DF 世界书` : `${entries} 条词条`,
    wizardLoreLinkedDfLabel: '已关联 DF 世界书',
    wizardLoreManualBtn: '手写',
    wizardLoreAiBtn: 'AI 生成',
    wizardLoreImportBtn: '导入文件',
    wizardLoreDfToggle: 'DF 世界书',
    wizardLoreEntryTitlePlaceholder: '词条标题（如：青云渡夜禁）',
    wizardLoreEntryKwPlaceholder: '触发关键词（逗号分隔）',
    wizardLoreEntryBodyPlaceholder: '设定正文内容，居民对话与剧情推演时会自动检索注入...',
    wizardLoreAiTopicPlaceholder: '输入世界观主题词（如：蒸汽钟表渔村）',
    wizardLoreAddEntryBtn: '添加词条',
    wizardLoreEmpty: '暂未添加词条，可直接开局或点击上方补充。',
    wizardCustomNpcTitle: '自定义新增居民（可选，将与初始居民同台演出）',
    wizardCustomNpcNamePlaceholder: '居民姓名',
    wizardCustomNpcRolePlaceholder: '身份头衔（如：钟表匠）',
    wizardCustomNpcPersonaPlaceholder: '性格与隐藏秘密...',
    wizardCustomNpcAddBtn: '加入小镇名册',
    wizardAvatarStatsLabel: '化身初始技能加值（1–5）',
    wizardRuleSystemLabel: '检定规则引擎',
    wizardRuleSystems: {
      d20: { title: '经典 d20', desc: '1d20 + 技能加值 vs 难度 DC，20 大成功 / 1 大失败' },
      d100: { title: '百面骰 d100', desc: '投掷 1–100 低于技能阈值成功，01–05 大成功 / 96–100 大失败' },
      narrative: { title: '纯叙事免掷骰', desc: '弱化数值，按专长自动推进剧情线索' },
    },
    forgeTitle: '造镇工坊 · 局部替换 · 地图涂抹 · 多区域',
    forgeSubtitle: '无需重画整张大图：支持单独替换某栋建筑、15 秒手涂可行走道路生成 map.tmj、四向预览 21 帧立绘与跨区切换。',
    forgeTabPlots: '建筑局部替换',
    forgeTabMap: '自定义地图与路网',
    forgeTabSprite: '21 帧立绘预览',
    forgeTabZones: '多区域与串门',
    forgePlotLevel: (lv, max) => `Lv.${lv} / ${max}`,
    forgePlotUpgradeBtn: '升级建筑',
    forgePlotReplaceImgBtn: '上传/替换贴图',
    forgePlotCustomTag: '已替换局部贴图',
    forgeMapUploadBtn: '选择自定义底图 (PNG/JPG)',
    forgeMapBrushWalkable: '绿色路网画笔',
    forgeMapBrushErase: '橡皮擦（墙体/障碍）',
    forgeMapBrushSize: '笔刷大小',
    forgeMapZoneNameLabel: '区域名称',
    forgeMapSaveBtn: '生成 map.tmj 并应用',
    forgeMapHint: '在底图上直接用绿色画笔涂出居民与化身可以行走的道路和广场，点击保存即可自动生成标准 Tiled map.tmj！',
    forgeMapSavedToast: '自定义地图与行走路网已保存并切换生效！',
    forgeSpritePreviewTitle: '21 帧四方向实时行走预览（保存前即可检视动作）',
    forgeSpritePlayDir: { left: '向左走', right: '向右走', down: '向下走', up: '向上走' },
    forgeSpriteUploadBtn: '上传 21 帧绿幕图并自动抠图',
    forgeSpriteApplyAvatarBtn: '设为我的化身皮肤',
    forgeZonesTitle: '多区域地图册（大地图 ↔ 室内秘境 / 自定义区）',
    forgeZoneActiveBadge: '当前所在',
    forgeZoneSwitchBtn: '前往该区域',
    forgeZoneNames: {
      zoneMain: '主城镇大地图',
      zoneSanctuary: '室内私密据点 / 秘境',
      zoneCustom: '自定义扩建区域',
    },
    forgeVisitorTitle: '异步串门旅人卡（欢迎好友角色来做客 3 天）',
    forgeVisitorNamePlaceholder: '旅人姓名',
    forgeVisitorOriginPlaceholder: '来自哪个小镇',
    forgeVisitorNotePlaceholder: '随行口信或旅途见闻...',
    forgeVisitorInviteBtn: '接待来访旅人',
    forgeVisitorEmpty: '暂无来访旅人。填写旅人卡即可邀请好友角色来镇上留宿并写下见闻早报！',
    forgeVisitorDaysLeft: (days) => `剩余作客 ${days} 天`,
    customUploadPortraitBtn: '上传头像',
    customUploadSpriteBtn: '上传 21 帧图',
    downloadTemplate21Btn: '下载 21 帧模板',
    customOpeningMapBtn: '上传自定义世界地图 (PNG/JPG)',
    customOpeningMapClearBtn: '恢复内置地图',
    customOpeningMapBadge: '自定义底图已加载',
    openingAtmosphereLabel: '开局时辰与天气（真实作用于场景雨效、光影与剧情氛围）',
    openingAtmospheres: [
      { id: 'morning_sun', label: '清晨晴光 · 07:30', weather: 'sunny', minutes: 450 },
      { id: 'noon_sun', label: '午后暖阳 · 14:00', weather: 'sunny', minutes: 840 },
      { id: 'dusk_rain', label: '暮色细雨 · 18:30', weather: 'rainy', minutes: 1110 },
      { id: 'night_rain', label: '深夜雨夜 · 22:00', weather: 'rainy', minutes: 1320 },
    ],
    castRosterTitle: (n) => `全镇居民阵容（共 ${n} 人 · 点击任意角色即可编辑姓名/头像/人设/行走图）`,
    castAddBlankBtn: '新建原创角色',
    castAiGenBtn: 'AI 灵感生成 1 人',
    castImportDfBtn: '导入 DF 角色卡',
    castDfPickerTitle: '从 DiceFrame 角色库导入居民',
    castDfSearchPlaceholder: '搜索角色名、职业或背景…',
    castDfAddBtn: '加入名录',
    castDfAddedBadge: '已加入',
    castDfEmptyHint: '暂无可导入的 DiceFrame 角色卡，请先在主界面「角色库」创建角色卡。',
    castDfNoMatch: '没有找到匹配的角色卡',
    castDfImportedToast: (name) => `已导入 DF 角色「${name}」到居民名录`,
    castPickTemplateBtn: '选择角色模板',
    castTplTabBuiltin: '预设角色模板',
    castTplTabDf: 'DF 角色卡',
    castTplAllWorlds: '全部世界',
    castTplSearchPlaceholder: '搜索模板姓名、身份或设定…',
    castTplAppliedToast: (name) => `已套用角色模板「${name}」`,
    castClearAllBtn: '清空从零自建',
    castRestoreDefaultBtn: '恢复默认阵容',
    castEmptyHint: '当前居民为空！点击「新建原创角色」或「AI 灵感生成 1 人」打造完全属于你的小镇阵容。',
    castEditTitle: '正在自定义角色',
    castNameLabel: '角色姓名',
    castRoleLabel: '身份头衔',
    castPersonaLabel: '性格设定与隐藏秘密',
    castGreetingLabel: '初见开场白',
    castAvatarLabel: '角色头像（支持上传任意图片自动居中裁剪）',
    castSpriteLabel: '21 帧行走形象（可选内置或上传绿幕图自动抠图）',
    castDeleteBtn: '移出本镇',
    fateSeedExplainTitle: '命运种子到底决定什么？',
    fateSeedExplainBody: '命运种子决定本局的幕后真凶归属、4 条隐藏线索埋藏在哪些居民与物件上，以及随机突发事件的分支走向。相同种子可复现同一桩悬案，换一个种子即开启全新真相。',
    worldSummaryMapLabel: '世界地图',
    worldSummaryCastLabel: '入驻居民',
    worldSummaryLoreLabel: '世界观词条',
    worldSummaryAtmosLabel: '开局氛围',
    inspectorCustomizeBtn: '换头像 / 换皮肤',
    inspectorSaveBtn: '保存档案修改',
    storytellerLabel: '叙事导演人格（决定世界随机事件节奏与突发连锁反应）',
    storytellers: {
      peaceful: { title: '田园慢热', desc: '温和日常为主，偶发集市热潮与友善访客，适合休闲观景' },
      dramatic: { title: '悬疑递进', desc: '节奏层层升温，暴雨迫使避雨撞面、匿名信与猜忌逐步爆发' },
      randy: { title: '兰迪·极度随机', desc: '彻底不可预测！天气骤变、飞来横财、突发绝交与神秘谣言随机降临' },
    },
    castForgeEnsembleBtn: '一键随机生成全镇群像',
    bulletinTabTitle: '镇心物理公告栏 & 匿名书信',
    bulletinTitlePlaceholder: '告示或匿名信标题（如：昨夜桥头异响）',
    bulletinContentPlaceholder: '写下公告、线索或钓鱼假情报——居民路过阅读后才会记入脑中并传谣...',
    bulletinAnonLabel: '以「匿名」张贴（猜忌者会怀疑真伪，八卦者会添油加醋）',
    bulletinPostBtn: '张贴上墙',
    bulletinPostedToast: '已张贴到镇心公告栏！居民路过阅读后将产生连锁反应',
    bulletinEmpty: '公告栏暂空。贴一张公开告示或匿名假情报，观察居民如何读到并四处传播！',
    bulletinReadCount: (n) => `已有 ${n} 位居民路过读过`,
    traitLabels: {
      gossiper: '八卦狂',
      secretive: '深藏不露',
      hotheaded: '暴脾气',
      frugal: '精打细算',
      romantic: '多情浪漫',
      night_owl: '夜猫子',
      curious: '好奇宝宝',
      loyal: '重情重义',
      skeptic: '多疑谨慎',
      generous: '豪爽大方',
    },
    goalLabels: {
      gather_rumor: '打探全镇风声',
      earn_gold: '经营生计攒钱',
      protect_secret: '暗中守住秘密',
      seek_ally: '寻找可信同盟',
      inspect_square: '巡看广场告示',
      rest_indoors: '回屋歇息避雨',
      keep_appointment: '前往约见地点赴约',
    },
    coreBeliefsTitle: '夜间反思 · 核心信念',
    scenarioKindLabel: '核心规则剧本状态机（决定全镇的博弈目标与核心玩法）',
    scenarioKinds: {
      mystery: { title: 'TRPG 悬疑破案', desc: '线索搜查 + 出示证物当面质证 + 真凶暗中贴匿名信栽赃反侦察' },
      werewolf: { title: '雪夜狼人杀局', desc: '白天社交试探 → 黄昏放逐投票 → 暗夜猎杀与守卫 → 黎明结算' },
      battle_royale: { title: '荒岛涨潮大逃杀', desc: '5 圈海潮逐步吞没海滩，补给漂流交锋直至救援船抵达' },
      council_vote: { title: '议事公投博弈', desc: '白天游说拉票 → 演说 → 公开投票（可见选民心里盘算）→ 终局裁决' },
      relic_hunt: { title: '唯一秘宝争夺', desc: '全镇仅 1 件核心秘宝落入居民口袋，可交易换取、潜行顺走或结盟共守' },
      slice_of_life: { title: '悠闲日常慢生活', desc: '无倒计时、无凶案淘汰；喝茶逛集、种田造镇、围炉夜话的治愈慢节奏' },
    },
    scenarioConsoleTabTitle: '剧本博弈台',
    confrontTitle: '出示证物当面质证',
    confrontNoClues: '尚未发现线索：先按 [2] 掷骰搜查角色或物件拿到证物，即可回来当面摊牌！',
    confrontSelectClue: '选择要出示的已发现证物',
    confrontBtn: '当面出示证物',
    confrontClearedBadge: '已核实不在场证明',
    confrontBonusBadge: (n) => `质证破防优势 +${n}`,
    confrontOutcomeLabels: {
      culprit_shaken: '神色骤变露出致命破绽！（后续指证获得大幅优势）',
      culprit_deflected: '强作镇定岔开话题，但眼神已有动摇',
      alibi_confirmed: '坦然亮出人证物证，已洗清嫌疑',
    },
    councilTitle: '全镇议事公投博弈',
    councilTopics: {
      curfew_decree: '议题：是否推行子时宵禁令',
      bridge_toll: '议题：渡口石桥修缮与过桥税归属',
      festival_steward: '议题：推举灯会总管执事',
      archive_key: '议题：宗卷阁密匙保管权归属',
    },
    councilPhases: {
      campaign: '第一阶段 · 白天拉票',
      speeches: '第二阶段 · 广场演说',
      voting: '第三阶段 · 公开唱票',
      verdict: '第四阶段 · 终局裁决',
    },
    councilNextPhaseBtn: '推进至下一议程',
    councilResetBtn: '发起新一轮公投',
    councilLobbyBtn: '游说此人投票',
    councilLobbySuccess: '游说成功！对方已暗中承诺改投你支持的候选人',
    councilLobbyFail: '游说未果，对方仍坚持自己原本的盘算',
    councilReasonLabels: {
      persuaded_by_player: '被你白天说服拉票',
      self_interest: '暗中为自己谋权',
      skeptic_protest: '怀疑其他人别有用心',
      loyal_friend: '念及平日交情相挺',
    },
    councilWinnerBanner: (name) => `本轮公投胜出执事：${name}（裁决已自动张贴至镇心公告栏）`,
    relicTitle: '唯一稀缺秘宝争夺',
    relicNames: {
      jade_seal: '青云古玉印',
      brass_astrolabe: '黄铜星盘秘仪',
      starlight_compass: '星辉罗盘',
      crimson_key: '赤金密库钥匙',
    },
    relicHolderLabel: '当前秘密持有者',
    relicTradeBtn: '80G 交涉换取（游说）',
    relicStealBtn: '暗中顺走（潜行）',
    relicAllyBtn: '结盟共保秘宝（洞察）',
    relicOwnedBadge: '唯一秘宝已落入你手中！',
    relicActionSuccess: '行动得手！秘宝归属格局已改写',
    relicActionFail: '行动败露或交涉失败，持有者警觉大增！',
    relicNotEnoughGold: '金币不足 80G，可尝试潜行顺走或说服结盟',
    socialActionsTitle: '化身深度互动（附身 / 结伴 / 约见）',
    socialPossessBtn: '附身亲演此人',
    socialUnpossessBtn: '退出附身还原',
    socialFollowBtn: '邀其同行跟我走',
    socialUnfollowBtn: '结束结伴同行',
    socialAppointTitle: '定时定点约见碰头',
    socialAppointBtn: '约定此处碰头',
    socialCancelAppointBtn: '取消约见',
    socialPossessedToast: (name) => `已附身接管「${name}」，现在你可以以 TA 的身份漫步全镇！`,
    socialUnpossessedToast: '已退出附身，恢复你的本尊化身',
    socialFollowToast: (name) => `「${name}」已答应与你结伴同行，开启化身模式走动即可看见 TA 跟在身旁！`,
    socialAppointToast: '已定下约见！对方已调整日程立刻赶往约定地点',
    forgeAutoRoadBtn: '一键智能识别道路',
    forgeAutoRoadToast: (pct, rooms) => `智能提取完成：可行走道路占比 ${pct}%，并推断出 ${rooms} 处建筑区域`,
    forgeBrushBoxLabel: '拖拽框选建筑区',
    forgeRoomNamePlaceholder: '输入建筑/房间名称（如：临河茶楼）',
    forgeRoomIndoorLabel: '室内避雨区',
    forgeRoomCount: (n) => `已标注建筑区 (${n})`,
    forgeTabProps: '实体道具摆放',
    forgePropsHint: '选择下方道具原型，点击右侧地图任意道路/广场空地即可实景落地（自动防堵门防堆叠，篝火与灯柱在夜晚会真实发光）',
    forgePropKinds: {
      // 12 Buildable 3D Buildings (auto-sync into AI locations!)
      build_cottage: { label: '民居小屋', desc: '可掀屋顶与暖灯室内，建好即注册为新地点' },
      build_tavern: { label: '酒馆茶楼', desc: '双开大门、厅堂桌椅与门廊灯笼，居民社交聚点' },
      build_smithy: { label: '锻造铁匠铺', desc: '石墙烟囱、炭火炉灶、铁砧与兵器架' },
      build_archive: { label: '藏书阁 / 书院', desc: '双排高书架、烛火书案，适合查案与研读典籍' },
      build_store: { label: '杂货商铺', desc: '绿白遮雨篷、货柜与货箱，激活镇内商贸氛围' },
      build_council: { label: '议事厅 / 衙门', desc: '大跨度石基大厅，适合投票审判与公议密谈' },
      build_watchtower: { label: '瞭望钟楼', desc: '高耸尖顶石塔与铁艺风标，俯瞰全镇地标' },
      build_apothecary: { label: '药铺 / 炼金屋', desc: '冒着微光的草药釜与药柜，医治与秘药工坊' },
      build_shrine: { label: '神殿 / 祠堂', desc: '供奉烛火祭坛与祈愿红毯，神秘气息据点' },
      build_dockhouse: { label: '码头货栈', desc: '木构临水仓棚，堆满橡木桶与远航货箱' },
      build_hut: { label: '茅草木棚', desc: '斜坡草顶原木棚屋，适合荒野与海岛营地' },
      build_gatehouse: { label: '石砌门楼', desc: '平顶城垛石构关隘，守卫全镇出入口' },
      // 20 Interactive 3D World Props
      campfire: { label: '暖光篝火', desc: '入夜燃起跳动火苗与大片暖晕，吸引居民围坐' },
      lantern_post: { label: '铁艺灯柱', desc: '黄昏与夜晚自动亮起守夜灯火' },
      wind_lantern: { label: '朱漆风灯柱', desc: '高挑红柱垂挂暖黄大灯笼，夜市与庭院点睛' },
      brazier: { label: '铁制火盆', desc: '石基三足烈焰火盆，守城门楼与广场常备' },
      bench: { label: '木质长椅', desc: '供居民停歇闲聊的街边长凳' },
      stall: { label: '市集货摊', desc: '红白布篷与瓜果篮筐，点亮市集烟火气' },
      noticeboard: { label: '镇心告示牌', desc: '立在广场口的木框公告牌，扩散传闻与布告' },
      stone_well: { label: '石砌水井', desc: '带斜坡木棚与吊桶的古朴水井' },
      statue: { label: '守护石雕', desc: '石阶基座上的镇心纪念雕像' },
      stone_table: { label: '石桌茶座', desc: '四方石凳配清茶瓷壶，庭院雅聚必备' },
      flower_bed: { label: '石框花坛', desc: '随世界主题自动切换花色的精致草药花圃' },
      altar: { label: '祈愿石坛', desc: '铺红绸、点双烛的户外小型祭坛，入夜微光' },
      camp_tent: { label: '旅人帐篷', desc: '人字帆布营帐，适合野外哨卡与求生营地' },
      supply_crate: { label: '补给木箱', desc: '铁箍加固的堆叠探险物资箱' },
      barrel_stack: { label: '橡木酒桶堆', desc: '酒馆门前与码头常见的三叠木桶' },
      signpost: { label: '岔路路标', desc: '双向木牌指路柱，点缀街口与林道' },
      drying_rack: { label: '晾晒木架', desc: '悬挂布匹与海货的渔村生活架' },
      wooden_boat: { label: '停泊木舟', desc: '搁浅在岸边或渡口的带桨小渔船' },
      haystack: { label: '金黄草垛', desc: '田园村口与农庄常见的堆叠干草堆' },
      wood_fence: { label: '木质栅栏', desc: '模块化两格围栏，轻松圈出院落与防线' },
    },
    forgePropPlacedList: '已落地实体道具',
    forgePropRemoveBtn: '拆除',
    propPlacedToast: '实体道具已落地到小镇实景中！',
    propTooCloseToast: '此处与已有道具距离过近，请换一处空地摆放',
    plotImageUpdatedToast: '建筑贴图已更新并同步至小镇实景！',
    plotImageClearedToast: '已恢复该建筑的原始底图外观',
    plotClearImgBtn: '恢复原状',
    uploadFailedToast: '图片上传失败，请确认图片格式（PNG/JPG/WEBP）及登录状态',
    artGenNeedConfigToast: '请先在 DiceFrame「设置 → AI 服务商」或右上角「配置 AI」绑定图像生成模型（如 Seedream / Gemini / GPT Image）',
    artGenWorkingToast: '正在调用生图模型绘制，请稍候…',
    artGenFailedToast: 'AI 生图失败，请检查图像模型配置或网络状态',
    artGenSuccessToast: 'AI 图像已生成并自动载入！',
    aiGenPortraitBtn: 'AI 生成头像',
    aiGenSprite21Btn: 'AI 生成角色动画',
    artExtraPromptLabel: '外观/服饰附加要求（AI 生图选填）',
    artExtraPromptPlaceholder: '如：银色高马尾、青白古风长袍、腰间佩剑、手持油纸伞…',
    aiGenMapBtn: 'AI 生成 2K 俯视地图',
    aiGenPropBtn: 'AI 生成透明道具图',
    aiGenBuildingBtn: 'AI 生成透明建筑',
    tokenModeLabel: '使用「头像立牌棋子」模式（免角色动画图，单张头像即可上场走路）',
    tokenModeHint: '普通玩家只需传一张头像即可本色行走，完全无需准备 21 帧精灵表。',
    advancedSpriteToggle: '进阶：自定义角色行走动画（可选）',
    copySpritePromptBtn: '复制生图 Prompt',
    copySpritePromptToast: '已复制 21 帧标准生图提示词，可贴到 Seedream / Gemini / ChatGPT 出图后直接拖回！',
    wizardTabForgeOptional: '5. 地图精修 (可选)',
    wizardForgeOptionalBanner: '此步骤完全可选：可直接点左下角「生成并入住」秒开，也可在这里提前修路网、框选房间与摆放初始道具。',
    forgeTabStudioZones: '立绘与素材库',
    mapModeLabel: '世界地图生成方式',
    mapModePreset: '精选官方底图',
    mapModeProcedural: '种子随机 2K 拼装地图（每次换种子重构河流/道路/建筑）',
    mapModeProceduralDesc: '根据当前命运种子实时合成清爽不花的 2K 专属手绘地图，同步吐出 100% 精准防穿墙路网与建筑避雨区！',
    proceduralRerollBtn: '换个随机地形格局',
    proceduralWaterLabels: {
      vertical_river: '纵贯溪河',
      horizontal_river: '横江渡口',
      curved_river: '蜿蜒水巷',
      lake_bay: '湖畔半岛',
    },
    librarySectionTitle: '跨存档个人素材库 & 社区素材包 (.zip)',
    libraryUploadBuildingBtn: '入库新建筑 (PNG)',
    libraryUploadPropBtn: '入库新道具 (PNG)',
    libraryImportPackBtn: '导入社区素材包 (.zip)',
    libraryExportPackBtn: '导出我的素材库 (.zip)',
    libraryEmptyHint: '暂未沉淀个人素材。上传单件透明建筑/道具，或导入社区 .zip 素材包，即可在所有存档和种子随机地图中永久复用！',
    libraryAddedToast: '已沉淀到你的跨存档素材库！所有新旧存档均可复用',
    packImportedToast: (name) => `已导入素材包「${name}」！现在可用于建造与种子随机造镇`,
    packImportFailedToast: '素材包导入失败，请确认 .zip 内含 terrain/buildings/props PNG 素材',
    assetPackSelectLabel: '选用已导入的社区素材包（可选）',
    assetPackDefaultOption: '默认内置手绘母库',
    hd2dPitchLabel: '俯角',
    hd2dStreetBtn: '街景',
    hd2dOverlookBtn: '俯视',
    hd2dRenderModeHd2d: 'HD-2D',
    hd2dRenderModeClassic2d: '2D底图',
    hd2dRoofPeekHint: '悬停屋顶可透视室内',
    hd2dPlacePropBtn: '3D摆件',
    hd2dPlaceCancelBtn: '完成摆放',
    hd2dPlaceHintOk: '绿格可放置 · 左键落地',
    hd2dPlaceHintBlocked: '红格不可放置（河道或墙体）',
    trpgFeedBtn: '跑团实况',
    trpgFeedTitle: '跑团实况剧场',
    trpgFeedTabAll: '全部',
    trpgFeedTabDrama: '对白演戏',
    trpgFeedTabChecks: '骰子与线索',
    trpgFeedEmpty: '暂无演戏记录，推进一刻或让角色自由互动吧。',
    feedDayDivider: (day) => `第 ${day} 天`,
    autoPaceRunning: (speed) => `自动演进中（${speed}x）· 看戏即可，随时可化身或点按钮介入`,
    autoPacePaused: '已暂停演进 · 点击左上播放键或步进键继续',
    triggerCauseLabels: {
      god_whisper: '神谕触发',
      continuing_chat: '续聊前话',
      scheduled_meetup: '赴约碰头',
      weather_shelter: '雨中避雨',
      bulletin_rumor: '公告传闻',
      personal_goal: '循志相遇',
      daily_encounter: '街巷偶遇',
    },
    formatWorldEffect: (eff) => {
      if (eff.type === 'schedule_meetup') {
        return `达成约定：${eff.actorName || ''}${eff.targetName ? `与${eff.targetName}` : ''}约好 ${eff.detail || ''} 于${eff.locationName || ''}碰头`
      }
      if (eff.type === 'post_bulletin') {
        return `张贴公告：${eff.actorName || ''}在公告板贴出了「${eff.detail || ''}」`
      }
      if (eff.type === 'verify_rumor') {
        return `核实传闻：${eff.detail || ''}`
      }
      if (eff.type === 'move_goal') {
        return `动身前往：${eff.actorName || ''}决定前往${eff.locationName || eff.detail || ''}`
      }
      return eff.detail || ''
    },
    formatScenarioBeat: (beat) => {
      if (beat.kind === 'slice_of_life') {
        const map: Record<string, string> = {
          morning_market: `早市开摊：${beat.actorName || '镇民'}摆出今早新鲜货色`,
          midday_tea: `午后茶歇：${beat.actorName || '镇民'}泡起热茶招徕邻里闲话`,
          afternoon_craft: `午后手作：${beat.actorName || '镇民'}在街角忙活起手艺活`,
          evening_hearth: `傍晚围炉：${beat.actorName || '镇民'}点亮灯火，邻里陆续聚拢`,
        }
        return map[beat.eventKey || ''] || '小镇日常自然流转中'
      }
      if (beat.kind === 'werewolf') {
        if (beat.eventKey === 'vote_exile') return `黄昏表决：${beat.actorName || ''}被投票放逐`
        if (beat.eventKey === 'night_attack') return `黎明噩耗：${beat.actorName || ''}在昨夜倒下`
        if (beat.eventKey === 'peaceful_night') return `第 ${beat.round || 1} 夜平安度过`
        if (beat.phase === 'dusk_vote') return '黄昏钟响，全镇进入公开投票阶段'
        return `狼人杀自动推进至第 ${beat.round || 1} 轮`
      }
      if (beat.kind === 'council_vote') {
        if (beat.eventKey === 'verdict' && beat.actorName) return `议会表决落锤：${beat.actorName} 赢得本轮授权`
        if (beat.eventKey === 'new_round') return `议会开启第 ${beat.round || 1} 轮新议题`
        return `议会推进至「${beat.phase || ''}」阶段`
      }
      if (beat.kind === 'battle_royale') {
        if (beat.winner) return `荒岛终局：${beat.winner} 成功登上救援船！`
        if (beat.eventKey === 'eliminated') return `涨潮交锋：${beat.actorName || ''} 淘汰了 ${beat.targetName || ''}`
        return `潮水涨至第 ${beat.round || 1} 圈，求生者被迫聚拢`
      }
      return ''
    },
    scenarioHud: {
      mystery: {
        onboardingSteps: [
          '1. 点击下方「化身」进入城镇，用 WASD 漫步并按 [E] 与附近居民交谈或发起检定',
          '2. 在「掷骰检定」中用侦查/洞悉/话术/潜行挖出命运种子隐藏线索，并正式指认真凶',
          '3. 打开「造镇工坊」可实时切换 HD-2D 地形拓扑与昼夜气候，或在 3D 场景空地直接建房与摆放灯火摆件',
        ],
        feedBtn: '跑团实况',
        feedTitle: '跑团实况剧场',
        tabAll: '全部',
        tabDrama: '对白演戏',
        tabChecks: '骰子与线索',
        emptyHint: '暂无演戏记录，推进一刻或让角色自由互动吧。',
        chronicleLabel: '卷宗',
      },
      slice_of_life: {
        onboardingSteps: [
          '1. 点击下方「化身」漫步小镇，用 WASD 闲逛并按 [E] 找邻里闲聊串门',
          '2. 打开右上角「小镇日常」可随时围观居民买菜、品茶与闲话家常，无倒计时也不必破案',
          '3. 打开「造镇工坊」可自由切换昼夜气候、建屋种花与布置庭院灯火摆件',
        ],
        feedBtn: '小镇日常',
        feedTitle: '小镇日常实录',
        tabAll: '全部',
        tabDrama: '邻里闲谈',
        tabChecks: '见闻趣事',
        emptyHint: '街坊们正悠闲歇息，推进一刻看看大家在聊什么吧。',
        chronicleLabel: '纪事',
        cozyStatusLabel: '无倒计时 · 自由漫游与日常互动',
        cozyResidentsCount: (n) => `${n} 位镇民悠闲生活`,
      },
      werewolf: {
        onboardingSteps: [
          '1. 白天围观居民私下串联试探，也可点击下方「化身」亲自走近套话',
          '2. 在右侧「狼人杀实况」查看存活座位、推进黄昏投票放逐与暗夜行动',
          '3. 随时点击任意居民查看其立场发言与怀疑链条，找出隐藏的狼影',
        ],
        feedBtn: '狼人杀实况',
        feedTitle: '雪夜狼人杀实况',
        tabAll: '全部',
        tabDrama: '串联试探',
        tabChecks: '投票与夜动',
        emptyHint: '风雪初起，推进一刻观看居民们如何试探站队吧。',
        chronicleLabel: '局情',
      },
      battle_royale: {
        onboardingSteps: [
          '1. 留意五圈涨潮缩圈与冲岸补给，点击下方「化身」亦可亲自探索荒岛',
          '2. 在右侧「生存战况」查看幸存者装备与状态，推进涨潮并追踪结盟或冲突',
          '3. 撑到终圈救援船靠岸，见证最后登船的胜者诞生',
        ],
        feedBtn: '生存战况',
        feedTitle: '荒岛生存战况',
        tabAll: '全部',
        tabDrama: '遭遇交锋',
        tabChecks: '补给与缩圈',
        emptyHint: '海浪拍岸，推进一刻观看求生者搜刮与对峙吧。',
        chronicleLabel: '战报',
      },
      council_vote: {
        onboardingSteps: [
          '1. 点击下方「化身」走街串巷，按 [E] 与选民攀谈游说拉票',
          '2. 在右侧「议事实况」查看候选人与选民内心盘算，推进演说与公开投票',
          '3. 引导镇上民意风向，促成你支持的议案赢得终局表决',
        ],
        feedBtn: '议事实况',
        feedTitle: '议事公投实况',
        tabAll: '全部',
        tabDrama: '游说演说',
        tabChecks: '票型与事件',
        emptyHint: '议事将启，推进一刻听听各路候选人与选民怎么说吧。',
        chronicleLabel: '议案',
      },
      relic_hunt: {
        onboardingSteps: [
          '1. 留意镇上风声与居民行踪，打探全镇唯一的核心秘宝落在谁的口袋',
          '2. 在右侧「秘宝追踪」查看当前持有者，选择交易换取、潜行顺走或结盟共守',
          '3. 在多方暗中角力中运筹帷幄，决定秘宝的最终归属',
        ],
        feedBtn: '秘宝追踪',
        feedTitle: '唯一秘宝追踪',
        tabAll: '全部',
        tabDrama: '暗中博弈',
        tabChecks: '秘宝流转',
        emptyHint: '风声四起，推进一刻打听秘宝的最新动向吧。',
        chronicleLabel: '秘闻',
      },
    },
    hd2dTopologyLabel: 'HD-2D 种子地形拓扑（决定河流、海岛与街道格局）',
    hd2dTopologies: {
      river_valley: { label: '河谷渡口', desc: '青石河道穿镇而过，木桥连通两岸街坊' },
      snow_hollow: { label: '雪山林村', desc: '覆雪冰溪环抱暖灯村落，漫天飘雪' },
      island_ring: { label: '孤悬荒岛', desc: '碧海白沙环形海岛，中央高地与椰林营地' },
      peninsula: { label: '海岸半岛', desc: '三面环海的岬角渔镇，栈桥深入外海' },
      twin_rivers: { label: '双河交汇', desc: '两条水巷交叉汇聚成中心岛屿广场' },
      ring_town: { label: '环镇大道', desc: '棋盘环路串联多座院落与市集广场' },
    },
    hd2dBuildHouseBtn: '3D建房',
    hd2dBuildHintOk: '绿框空地可建房 · 左键落成 3D 建筑',
    hd2dBuildHintBlocked: '红框不可建房（距河道/道路/已有建筑过近）',
    hd2dHouseBuiltToast: '新 3D 建筑已拔地而起！悬停屋顶即可透视室内',
    werewolfTitle: '雪夜狼人杀局 · 实况控制台',
    werewolfPhases: {
      day_social: '白天 · 自由社交试探',
      dusk_vote: '黄昏 · 议事放逐投票',
      night_action: '暗夜 · 狼人出没与守卫',
      dawn_report: '黎明 · 昨夜战报揭晓',
    },
    werewolfRoles: {
      werewolf: '狼人',
      seer: '预言家',
      guard: '守卫',
      witch: '女巫',
      villager: '村民',
      hidden: '未知身份',
    },
    werewolfNextPhaseBtn: '推进下一阶段',
    werewolfToggleHideBtn: (hidden) => (hidden ? '上帝视角：显示身份' : '隐藏身份（沉浸推理）'),
    werewolfResetBtn: '重开一局',
    werewolfWinnerBanner: (winner) => (winner === 'wolves_win' ? '狼人阵营获胜！暗夜笼罩了村庄' : '好人阵营获胜！全员狼人已被放逐'),
    werewolfAliveCount: (alive, total) => `存活 ${alive}/${total}`,
    werewolfExiledTag: '投票放逐',
    werewolfFallenTag: '昨夜遇害',
    werewolfLogLabels: {
      vote_exile: '黄昏放逐',
      night_attack: '暗夜遇袭',
      peaceful_night: '平安夜（守卫成功）',
    },
    battleRoyaleTitle: '荒岛涨潮大逃杀 · 实况控制台',
    battleRoyaleTideLabel: (ring, max) => `海潮缩圈 · 第 ${ring}/${max} 圈`,
    battleRoyaleAdvanceBtn: '推进涨潮与交锋',
    battleRoyaleResetBtn: '重置荒岛战局',
    battleRoyaleAliveCount: (alive, total) => `幸存 ${alive}/${total}`,
    battleRoyaleWinnerBanner: (name) => `救援船抵达！「${name}」成为最终生还者`,
    battleRoyaleLogLabels: {
      supply_claimed: '拾获补给',
      skirmish: '正面交锋',
      eliminated: '击败淘汰',
      boat_escape: '乘船生还',
    },
    hd2dForgeTitle: 'HD-2D 造镇工坊 · 地图模板 · 3D 建房 · 摆件资产',
    hd2dForgeSub: '新建筑落成后会自动注册为 AI 居民可前往的真实地点，也可将当前地图布局保存为可复用的地图模板。',
    hd2dForgeTabTerrain: '地形与气候',
    hd2dForgeTabTemplates: '地图模板',
    hd2dForgeTabBuildings: '3D 建房',
    hd2dForgeTabProps: '3D 摆件',
    hd2dForgeTabVault: '素材库与串门',
    hd2dForgeApplyWorldBtn: '应用地形与气候',
    hd2dForgeWorldAppliedToast: 'HD-2D 地形拓扑与气候已实时重绘并保存！',
    hd2dForgeTimeLabel: '昼夜时刻（实时光影与街灯）',
    hd2dForgeWeatherLabel: '天气系统',
    hd2dForgeWeatherSunny: '晴朗',
    hd2dForgeWeatherRainy: '细雨',
    hd2dForgeBuildHint: '共有 12 种主题自适应 3D 建筑：可先填入自定义地名，点放置回到 3D 地图（按 R 旋转朝向），落成后 AI 居民会自动识别并造访！',
    hd2dForgeBuiltListTitle: '已建 3D 建筑（已同步为 AI 地点）',
    hd2dForgeBuiltEmpty: '暂未自建新建筑。选择上方任意原型，回到 3D 空地即可建造！',
    hd2dForgePlaceNowBtn: '去 3D 放置',
    hd2dForgePropHint: '共有 20 种 3D 场景摆件（含真实点光源灯火、水井、雕像、营帐与木舟），按 R 键可旋转 90° 朝向。',
    hd2dForgeOpenLiveConsoleBtn: '打开右侧跑团实况控制台',
    hd2dMapTemplates: {
      tplGrandMarket: { label: '繁华环城集市', desc: '环镇大道配商铺、药铺、钟楼、水井与灯笼货摊群' },
      tplFrontierFort: { label: '河谷守望要塞', desc: '石砌门楼、瞭望钟楼、议事厅、铁匠铺与营帐火盆防线' },
      tplSanctuaryGrove: { label: '幽静圣堂庭院', desc: '雪谷神殿、藏书阁、药铺配祭坛、石雕、茶座与花坛' },
      tplCastawayHarbor: { label: '环岛补给港湾', desc: '灯塔钟楼、码头货栈、双茅屋、木舟、篝火与求生帐篷' },
      tplTwilightFair: { label: '双河夜市灯会', desc: '双河交汇配酒馆、神殿、杂货铺与成排风灯夜市' },
      tplBlankPeninsula: { label: '海岸空白画布', desc: '清爽无多余摆件的半岛地形，适合从零自由造镇' },
    },
    hd2dTemplateHint: '一键套用精选格局模板，或用新建筑/摆件改好当前地图后保存为自己的专属模板，随时复用到任意存档。',
    hd2dTemplateSaveTitle: '将当前地图布局保存为新模板',
    hd2dTemplateNamePlaceholder: '模板名称（如：我的古风夜市 / 狼人杀堡垒）',
    hd2dTemplateDescPlaceholder: '简短说明布局特点（选填）',
    hd2dTemplateSaveBtn: '保存为模板',
    hd2dTemplateApplyBtn: '套用模板',
    hd2dTemplateAppliedToast: '地图模板已套用！新建筑已同步为 AI 地点',
    hd2dTemplateSavedToast: '已保存为可复用地图模板！',
    hd2dTemplateDeletedToast: '已删除自定义地图模板',
    hd2dTemplateClearBtn: '清空当前自建与摆件',
    hd2dTemplateClearedToast: '已清空当前区域所有自建建筑与摆件',
    hd2dTemplateBuiltinTag: '内置模板',
    hd2dTemplateCustomTag: '我的模板',
    hd2dTemplateCounts: (b, p) => `${b} 座建筑 · ${p} 件摆件`,
    hd2dBuildCustomNamePlaceholder: '自定义建筑名（留空使用默认名，如：醉仙楼）',
    hd2dRotateHint: (deg) => `朝向 ${deg}°（按 R 旋转）`,
    hd2dPropRenameBtn: '改名',
    hd2dPropRenamedToast: '名称已更新并同步至 AI 地点！',
    wizardMapTemplateLabel: '开局地图布局模板（可选，含预设 3D 建筑与摆件）',
    wizardMapTemplateNone: '默认自然格局（不额外预置）',
    wizardTemplateUniversalTab: '通用角色',
    browseAllSkinsBtn: (n) => `浏览全部形象 (${n})`,
    skinGalleryTitle: '选择角色形象',
    skinGallerySub: '悬停可预览角色动态，点击一键套用角色动画与配套头像',
    skinGalleryActiveTag: '当前',
    hd2dForgePropCatAll: '全部 (20)',
    hd2dForgePropCatLights: '灯火照明',
    hd2dForgePropCatCivic: '城镇地标',
    hd2dForgePropCatCamp: '营地航海',
    hd2dForgePropCatCraft: '市集农作',
  },
}

const en: TownCopy = {
  brandTitle: 'Diceframe Worlds · Mistbrook',
  brandSubtitle: 'AI Social Farming Sandbox Prototype',
  backToDiceframe: 'Back to DiceFrame',
  lobbyContinue: 'Continue Town',
  lobbyNewTown: 'New / Seed Town',
  lobbyJoinFriend: 'Join Friend',
  lobbySettings: 'Art & AI Notes',
  lobbySavesTitle: 'Your Towns',
  lobbyEmptyHint: 'No towns yet. Start your first homestead above.',
  lobbyDeleteConfirm: 'Delete this town save permanently?',
  lobbyDelete: 'Delete',
  lobbyEnter: 'Enter Town',
  lobbyOfficialBadge: 'Official Demo',
  lobbySeedLabel: 'World Seed',
  lobbySeedPlaceholder: 'Any text, e.g. MIST-2026',
  lobbyRandomSeed: 'Random Seed',
  lobbyTownNameLabel: 'Town Name',
  lobbyTownNameDefault: 'Mistbrook',
  lobbyThemeLabel: 'World Theme',
  lobbyBiomeLabel: 'Biome',
  lobbyLorebooksOptional: 'Bind DiceFrame Lorebooks (Optional)',
  lobbyCreateConfirm: 'Generate & Move In',
  questTrackerTitle: 'Current Goal',
  questAllDone: 'All starter goals completed! Expand your homestead and win auctions.',
  questCompletedToast: (title, gold) => `Goal complete: ${title} (+${gold}G)!`,
  welcomeGotIt: 'Got it, let us begin!',
  caravanBannerArrived: (name) => `${name} arrived! Press [M] for sealed reverse auction`,
  caravanCountdown: (name, days) => `${name} arrives in ${days} day(s)`,
  caravanBidTitle: 'Sealed Reverse Auction (Undercut your rival to win)',
  caravanBidLabel: 'Your Unit Bid (G)',
  caravanBidSubmit: 'Submit Sealed Bid',
  caravanWonToast: (earned, playerBid, rivalBid) => `Won auction! Your ${playerBid}G beat rival ${rivalBid}G (+${earned}G)!`,
  caravanLostToast: (playerBid, rivalBid) => `Rival won with ${rivalBid}G vs your ${playerBid}G.`,
  projectHeader: 'Town Restoration & Naming Project',
  projectProgress: (wood, reqWood, gold, reqGold) => `Timber ${wood}/${reqWood} · Gold ${gold}/${reqGold}G`,
  projectNamePlaceholder: 'Custom monument name…',
  projectContributeBtn: 'Contribute 4 Timber + 40G',
  projectCompletedBadge: (name) => `Completed & Named "${name}"`,
  dfBridgeTitle: 'DiceFrame Ecosystem Bridges (Read-Only)',
  dfImportCharacterTitle: 'Invite Residents from DF Character Cards',
  dfImportCharacterEmpty: 'No DF character cards found yet. Add or import ST cards in DiceFrame first.',
  dfImportCharacterBtn: 'Invite',
  dfImportCharacterDone: (name) => `${name} moved into town from your DF card library!`,
  dfLorebooksTitle: 'Bind DF Lorebooks as Town Knowledge',
  dfLorebooksEmpty: 'No DF lorebooks found yet.',
  dfLorebooksSaved: 'Town lorebook bindings updated.',
  foodDiminishedHint: ' (ate the same food recently: halved recovery)',
  dialogueAiBadgeLlm: (model, loreHits) => (loreHits > 0 ? `DF AI · ${model} · Lore×${loreHits}` : `DF AI · ${model}`),
  dialogueAiBadgeFallback: 'Local fallback (configure an AI provider in DF Settings for live LLM)',
  dialogueSending: 'Thinking…',
  toolUpgradeTitle: 'Smithy · Tool Upgrade',
  toolUpgradeBtn: (lvl, gold, ore) => `Upgrade to Lv.${lvl} (${gold}G + ${ore} Ore)`,
  toolUpgradeMax: 'Max Master Tools (half stamina cost & double ore yield)',
  toolUpgradedToast: (lvl) => `Tools upgraded to Lv.${lvl}!`,
  fishedToast: (item) => `Caught a fresh ${item}!`,
  minedToast: (item, qty) => `Mined ${item} ×${qty}!`,
  mailboxTitle: 'Resident Letters & Gifts',
  mailboxEmpty: 'No unread letters yet. Neighbors send tips & gifts every few days.',
  mailboxClaimBtn: 'Claim Gift',
  mailboxClaimedToast: (gold) => `Claimed letter gift (+${gold}G)!`,
  mailNotes: {
    tip_rival: 'Heard the rival merchant is cornering prices—sending some supplies to help!',
    rain_gift: 'Rainy day off from watering—enjoy these extra supplies!',
  },
  shareTitle: 'Multiplayer Share (Single-Port 9876 / Tunnel)',
  shareDesc: 'Share this link over LAN or your active DF tunnel so friends can join full-screen in real time.',
  shareEnableBtn: 'Enable Share Link',
  shareCopyBtn: 'Copy Invite Link',
  shareDisableBtn: 'Disable Share',
  shareCopiedToast: 'Town invite link copied!',
  onlinePeersBadge: (count) => `${count} online`,
  exportNpcBtn: 'Export DF Card',
  exportNpcToast: (name) => `Exported ${name} as a DiceFrame character card JSON!`,
  fishHintTag: 'Click water to fish · Click mine / ore rocks to mine',
  wizardTitle: 'New Town & Character Studio',
  wizardPlayerSection: 'Homesteader Look & Origin',
  wizardPlayerNameLabel: 'Your Name',
  wizardPlayerNameDefault: 'Mayor',
  wizardHairColor: 'Hair',
  wizardOutfitColor: 'Outfit',
  wizardOriginLabel: 'Origin Perk',
  wizardOrigins: {
    farmer: { title: 'Seasoned Farmer', perk: '120 Max Stamina · Extra starter seeds' },
    merchant: { title: 'Guild Merchant', perk: '600G Starting Gold · 60 Reputation' },
    miner: { title: 'Ridge Miner', perk: 'Lv.2 Tools at start · Extra iron ore' },
  },
  wizardPlayStyleLabel: 'Play Style',
  wizardPlayStyles: {
    cozy: { title: 'Cozy Homestead', desc: 'Balanced pace for farming, fishing & friendships' },
    rival: { title: 'Trade Rivalry', desc: 'Focus on reverse auctions, shop margins & contracts' },
    sandbox: { title: 'Sandbox Architect', desc: 'Start with terrain & building brushes unlocked' },
  },
  wizardPreviewTitle: 'Live Seeded Terrain Preview',
  wizardPreviewLegend: 'Grass · Water · Path · Plaza · Homestead',
  wizardDfCardsOptional: 'Invite DF Character Cards on Day 1 (Optional)',
  fishingTitle: 'River Fishing',
  fishingHint: 'Hold "Reel" or Spacebar to keep the green bar on the bobbing fish until the gauge fills!',
  fishingHoldBtn: 'Hold to Reel [Space]',
  fishingProgress: 'Catch Progress',
  fishingCancel: 'Pack Rod',
  fishingPerfectToast: (item, qty) => `Perfect catch! Landed ${item} ×${qty}!`,
  mineTitle: 'Deepstone Mine (Floors 1–10)',
  mineDepthBadge: (depth) => `Unlocked Floor ${depth}`,
  mineFloorLabel: (floor) => `Floor ${floor}`,
  mineStaminaCost: (cost) => `-${cost} 体力`,
  mineLootHint: (floor) =>
    floor >= 5
      ? 'Drops: Iron + Silver + Starlight Crystal'
      : floor >= 3
        ? 'Drops: Iron + Silver Ore'
        : 'Drops: Iron Ore',
  mineDescendBtn: 'Descend & Mine',
  mineEvents: {
    vein_normal: 'Struck a clean mineral seam.',
    treasure_chest: 'Found a forgotten treasure chest with bonus gold!',
    rockfall_dodge: 'Dodged a small rockfall (-5 extra stamina).',
  },
  mineReportToast: (floor, lootText, bonusGold) =>
    bonusGold > 0
      ? `Floor ${floor} haul: ${lootText}, Chest +${bonusGold}G!`
      : `Floor ${floor} haul: ${lootText}`,
  shopTitle: 'Self-Operated Shop Shelf (AI Residents Browse & Buy)',
  shopStatsBadge: (decor, rep) => `Decor ${decor} · Reputation ${rep} (higher boosts willingness to pay)`,
  shopItemLabel: 'Item',
  shopQtyLabel: 'Qty',
  shopPriceLabel: 'Price (G)',
  shopListBtn: 'Put on Shelf',
  shopOpenStallBtn: 'Open Shop Now',
  shopRemoveBtn: 'Take Off',
  shopEmpty: 'Your shelf is empty. Stock dishes, brews, or ore so AI shoppers buy them!',
  shopListedToast: (item, qty, price) => `Listed ${item} ×${qty} at ${price}G each`,
  shopSettledToast: (soldCount, earned, repDelta) =>
    `Sold ${soldCount} order(s) for +${earned}G (Reputation ${repDelta >= 0 ? `+${repDelta}` : repDelta})`,
  shopSettledEmptyToast: 'Browsers felt prices were a bit steep—try lowering price or boosting Decor!',
  festivalTitle: 'Seasonal Town Festival',
  festivalActiveBanner: (name) => `"${name}" is live today! Press [M] to submit your finest entry`,
  festivalCountdown: (name, days) => `${name} begins in ${days} day(s)`,
  festivalTrophies: (count) => `Trophies ×${count}`,
  festivalSubmitLabel: 'Choose one prized item (scored by Market Value + Decor + Reputation)',
  festivalSubmitBtn: 'Submit Entry',
  festivalWonToast: (prize, score, rival) => `Festival Champion! ${score} vs ${rival} (+${prize}G)!`,
  festivalLostToast: (prize, score, rival) => `Festival Runner-up (${score} vs ${rival}), award +${prize}G!`,
  bondLabels: {
    stranger: 'Stranger',
    acquaintance: 'Acquaintance',
    best_friend: 'Best Friend',
    partner: 'Partner',
  },
  deepenBondBtn: 'Deepen Bond',
  bondUpgradedToast: (name, bondLabel) => `Bond with ${name} advanced to ${bondLabel}!`,
  bondTrustLowToast: (required) => `Need at least ${required} Trust first—chat or gift more!`,
  ttsSpeakBtn: 'Speak',
  godEventTitle: 'Host World Event Broadcast',
  godEventDesc: 'Trigger instant town-wide events to spark emergent market swings and social reactions.',
  godEvents: {
    festival_now: 'Open Festival Early',
    caravan_now: 'Summon Caravan Now',
    gold_rush: 'Trigger Mineral Price Surge',
    blessing_rain: 'Blessing Rain (Grow All Crops)',
  },
  godEventToast: (label) => ` 体力 World Event Activated: ${label}`,
  hudDecor: 'Decor',
  hudReputation: 'Rep',
  hudMineQuick: 'Mine',
  lobbyCancel: 'Cancel',
  lobbyJoinHint: 'Multiplayer reuses DiceFrame single-port (9876) & tunnel sharing. Direct join activates in Phase 3.',
  lobbyShareCodeLabel: 'Invite Code / Link',
  lobbyShareCodePlaceholder: 'Paste full share URL or townId:shareCode',
  lobbyJoinAction: 'Connect',
  lobbyComingSoonTag: 'Real-time sync arrives in Phase 3',
  lobbyArtPackNote: 'Players never need an Image Gen API key. This prototype uses standard asset slots ready for offline AI art packs (.artpack).',
  biomes: { valley: 'River Valley', lakeside: 'Lakeside Port', forest: 'Woodland Glade' },
  seasons: { spring: 'Spring', summer: 'Summer', autumn: 'Autumn', winter: 'Winter' },
  weather: { sunny: 'Sunny', rainy: 'Rainy' },
  dayFormat: (year, season, day) => `Year ${year} · ${season} Day ${day}`,
  hudMenu: 'Menu',
  hudPause: 'Pause',
  hudPlay: 'Play',
  hudFast: '2× Speed',
  hudToggleWeather: 'Weather',
  hudSleep: 'Sleep / Next Day',
  hudBuildMode: 'Build [B]',
  hudSandboxBadge: 'Sandbox Brush',
  hudControlsHint: 'WASD / Click Move · Left-Click Work/Talk · 1-8 Tools · E Bag · R Residents · M Market',
  hudGold: 'Gold',
  hudStamina: 'Stamina',
  hudGazetteTitle: 'Town Feed',
  hudExpand: 'Show',
  hudCollapse: 'Hide',
  tools: {
    hoe: { label: 'Hoe', hint: 'Till grass into farmland' },
    watercan: { label: 'Watering Can', hint: 'Water soil for crop growth' },
    seed_wheat: { label: 'Wheat Seeds', hint: 'Plant golden wheat on tilled soil' },
    seed_berry: { label: 'Berry Seeds', hint: 'Plant mistberry on tilled soil' },
    harvest: { label: 'Scythe', hint: 'Harvest mature crops' },
    build_fence: { label: 'Wood Fence', hint: 'Place a wooden fence' },
    build_barrel: { label: 'Brew Barrel', hint: 'Place a brewing barrel' },
    build_lamp: { label: 'Warm Lamp', hint: 'Place a warm street lamp' },
    build_pot: { label: 'Flower Pot', hint: 'Place a flower pot to boost Decor score' },
    build_stall: { label: 'Shop Stall', hint: 'Place a shop stall to boost Decor & sales' },
  },
  tabs: {
    bag: 'Bag & Craft [E]',
    residents: 'Residents [R]',
    market: 'Market [M]',
    system: 'System [ESC]',
  },
  bagTitle: 'Satchel',
  bagEmpty: 'Your satchel is empty.',
  bagCraftTitle: 'Workshop Crafting',
  bagCraftAle: 'Craft Ale',
  bagCraftAleDesc: 'Costs 2 Golden Wheat. High profit at the tavern.',
  bagCraftAction: 'Brew ×1',
  bagEatAction: 'Eat (+25 Stamina)',
  residentsTitle: 'Town Residents',
  residentsTrust: 'Trust',
  residentsGold: 'Wealth',
  residentsTierDeep: 'Core AI',
  residentsTierRoutine: 'Routine',
  residentsMemories: 'Recent Memories',
  residentsNoMemory: 'No notable memories yet.',
  residentsContractsTitle: 'Active Authoritative Contracts',
  residentsNoContracts: 'No active contracts yet. Chat with residents to negotiate deals.',
  residentsTalk: 'Talk',
  marketTitle: 'Mistbrook Market',
  marketPrice: 'Price',
  marketStock: 'Stock',
  marketSellOne: 'Sell 1',
  marketBuyOne: 'Buy 1',
  marketGazetteHeader: 'Morning Gazette',
  systemTitle: 'Town System & Sandbox',
  systemSaveNow: 'Save Progress',
  systemSavedToast: 'Town progress saved.',
  systemSandboxToggle: 'Enable Host Sandbox Brush',
  systemSandboxDesc: 'Paint terrain, water, trees, and lamps directly onto the world.',
  systemSoundToggle: 'Game Sound Effects',
  systemReturnLobby: 'Return to Worlds Lobby',
  systemReturnDf: 'Return to DiceFrame',
  systemBrushLabel: 'Active Brush',
  brushes: {
    grass: 'Grass',
    dirt_path: 'Dirt Road',
    stone_path: 'Cobble Road',
    water: 'Stream',
    tree: 'Tree',
    lamp: 'Street Lamp',
    clear: 'Clear Object',
  },
  dialoguePlaceholder: 'Ask about prices, chat, or pitch a business deal…',
  dialogueSend: 'Send',
  dialogueTrade: 'Market',
  dialogueGift: 'Gift (+Trust)',
  dialogueContract: 'Draft Contract',
  dialogueClose: 'Leave [ESC]',
  contractHeader: 'Mistbrook Authoritative Contract',
  contractSeal: 'Ledger Verified',
  contractTermsLabel: 'Terms',
  contractPayoutLabel: 'Daily Payout',
  contractDurationLabel: 'Duration',
  contractSign: 'Sign & Seal',
  contractDecline: 'Later',
  contractSignedNotice: (name) => `Contract signed with ${name} and committed to ledger!`,
  items: {
    seed_wheat: 'Wheat Seeds',
    seed_berry: 'Mistberry Seeds',
    wheat: 'Golden Wheat',
    berry: 'Mistberry',
    bread: 'Hearth Bread',
    ale: 'Craft Ale',
    grilled_fish: 'Grilled River Fish',
    carp_feast: 'Golden Carp Feast',
    iron_ore: 'Iron Ore',
    silver_ore: 'Silver Ore',
    crystal: 'Starlight Crystal',
    steel_ingot: 'Steel Ingot',
    river_fish: 'River Fish',
    golden_carp: 'Golden Carp',
    wood: 'Timber',
    fence: 'Wood Fence',
    brew_barrel: 'Brew Barrel',
    lamp: 'Street Lamp',
    flower_pot: 'Flower Pot',
    shop_stall: 'Shop Stall',
  },
  roles: {
    smith: 'Master Blacksmith',
    innkeeper: 'Tavern Keeper',
    merchant: 'Rival Merchant',
    apprentice: 'Ambitious Apprentice',
  },
  personalities: {
    smith: 'Skilled and direct; always needs steady ore and tool partnerships.',
    innkeeper: 'Warm and well-informed; hears every rumor and market shift.',
    merchant: 'Sharp competitor tracking high-margin goods across town.',
    apprentice: 'Hardworking and eager to earn startup capital via fair contracts.',
  },
  greetings: {
    smith: '"Clang—good timing! How is your hoe holding up? Bring me ore or steady deals anytime."',
    innkeeper: '"Welcome to the tavern! Word is northern caravans are paying top coin for craft ale."',
    merchant: '"So you are the new homesteader? Let us see who wins the market this season."',
    apprentice: '"Morning! If your farm gets busy, sign a fair daily contract and I will pitch in."',
  },
  structures: {
    farmhouse: 'Your Farmhouse',
    smithy: "Aelin's Smithy",
    tavern: 'Mistbrook Tavern',
    general_store: 'General Market',
    mine_entrance: 'Deepstone Mine',
    notice_board: 'Notice Board',
  },
  toasts: {
    noStamina: 'Out of stamina! Eat berries or sleep to start a fresh day.',
    needSeed: 'Out of seeds! Buy more at the Market [M].',
    needSoil: 'Use the Hoe [1] to till grass before planting.',
    cannotPlantHere: 'Cannot farm on this tile.',
    harvested: (item, qty) => `Harvested ${item} ×${qty}!`,
    watered: 'Watered the plot. Crops will grow overnight.',
    tilled: 'Tilled fresh farmland.',
    placed: (item) => `Placed ${item}.`,
    blockedTile: 'This tile is blocked.',
    sold: (item, gold) => `Sold ${item} for +${gold}G`,
    bought: (item, gold) => `Bought ${item} for -${gold}G`,
    notEnoughGold: 'Not enough gold!',
    notEnoughItems: 'Missing required materials!',
    crafted: (item) => `Crafted ${item} ×1`,
    gifted: (npc) => `${npc} loved your gift! Trust increased.`,
    newDay: (day, payout) =>
      payout > 0
        ? `Day ${day} dawns! Crops updated and contract payout +${payout}G arrived.`
        : `Day ${day} dawns! Your stamina is fully restored.`,
    recoveredStamina: (amount) => `Ate fresh berries (+${amount} stamina).`,
  },
  npcReplies: {
    priceInquiry: (item, price) => `"Current market rate for ${item} is around ${price}G. Caravan days push it higher."`,
    contractPrompt: (item, payout) => `"Sounds fair! I can settle ${payout}G per day around ${item}. Hit Draft Contract to seal it!"`,
    friendlyChat: (name) => `"Nice breeze today. ${name} has been planning a bigger workshop—let us catch up at the tavern tonight!"`,
    rainComment: '"Rain saves us a morning of watering—good weather for brewing indoors."',
    nightComment: '"The lamps are glowing already. Stop by the tavern to hear the evening gossip."',
  },
  initialGazette: [
    'Welcome to Mistbrook! Till grass beside your farmhouse with [1], plant seeds, and water them.',
    'Caravan Watch: High demand expected for Craft Ale and Mistberries.',
    'Talk to residents to trade, gift, or sign authoritative daily contracts.',
  ],
  v2: {
    playSim: 'Play',
    pauseSim: 'Pause',
    nextBeat: 'Next Scene',
    paceHint: (speed) => `Dialogue and world pace ${speed}x · click to cycle 0.5x / 1x / 2x`,
    runningBadge: 'Live',
    pausedBadge: 'Paused',
    worldIntroBtn: 'World Lore',
    worldIntroTitle: 'Current World Scenario & Story Arc',
    godDirectorBtn: 'Director',
    enterAvatarBtn: 'Enter Avatar',
    exitAvatarBtn: 'Observer View',
    marketDockBtn: 'Market',
    menuDockBtn: 'Journal',
    mindBadge: 'Mind',
    followCamBtn: 'Follow',
    followingBadge: 'Following',
    unfollowCamBtn: 'Unfollow',
    liveFeedTitle: 'Town Feed',
    liveFeedEmpty: 'Press Play or Next Scene to watch residents meet, clash, and spread gossip autonomously.',
    liveFeedToggle: 'Feed',
    inspectorTabs: {
      live: 'Live & Lines',
      relations: 'Relations',
      director: 'Director',
      avatar: 'Interact',
    },
    whisperLabel: 'Private Whisper / Impulse (triggers on next scene)',
    whisperPlaceholder: 'e.g. You suddenly suspect a missing page from the ledger—confront someone...',
    whisperSendBtn: 'Send Whisper',
    whisperSentToast: (name) => `Whispered to ${name}! They will act on it in the next scene.`,
    editProfileTitle: 'Hot-Edit Character Persona',
    editRoleLabel: 'Role Title',
    editPersonalityLabel: 'Personality & Hidden Motive',
    saveProfileBtn: 'Save Persona',
    profileSavedToast: (name) => `Updated ${name}'s persona live!`,
    sandboxOpenBtn: 'Sandbox Chat (Isolated)',
    sandboxTitle: 'Isolated Sandbox Chat',
    sandboxSubtitle: 'Chat using this character’s real live memories under any disguise without altering the main save.',
    sandboxDisguiseLabel: 'Disguise',
    sandboxDisguises: ['Strange Traveler', 'Old Acquaintance', 'Undercover Scout', 'Business Rival', 'Mystery Courier'],
    sandboxInputPlaceholder: 'Question or test them in disguise...',
    sandboxSendBtn: 'Ask',
    sandboxResetBtn: 'Clear Chat',
    godEventsTitle: 'God Director · World Event Cards',
    godEventsSubtitle: 'Drop a sudden twist into town—every resident remembers it and reacts on the next beat.',
    godEventCards: [
      { kind: 'anonymous_letter', title: 'Anonymous Letter', desc: 'A sealed unsigned letter appears on the square notice board', tone: 'indigo' },
      { kind: 'secret_rumor', title: 'Midnight Rumor', desc: 'A shocking rumor sweeps the tavern and sets rivals on edge', tone: 'rose' },
      { kind: 'blessing_rain', title: 'Sudden Downpour', desc: 'Heavy rain drenches crops and drives residents indoors to whisper', tone: 'sky' },
      { kind: 'caravan_now', title: 'Early Caravan', desc: 'Merchant caravan arrives early—sealed reverse auction opens', tone: 'amber' },
      { kind: 'festival_now', title: 'Early Festival', desc: 'Lanterns light up for the grand contest—submit your finest item', tone: 'emerald' },
      { kind: 'gold_rush', title: 'Mineral Boom', desc: 'Ore and crystal prices surge overnight across town', tone: 'violet' },
    ],
    customEventPlaceholder: '(Optional) Custom rumor or letter text—leave blank for default drama...',
    noRelationsYet: 'No major ties yet—keep watching as alliances and rivalries emerge.',
    noSpeechYet: 'No recorded dialogue lines yet.',
    noMemoriesYet: 'No memory notes yet.',
    regionNames: {
      farmhouse: 'Farmhouse',
      farm: 'Farm Plots',
      bridge: 'Canal Bridge',
      river_bank: 'River Bank',
      tavern: 'Tavern',
      smithy: 'Forge',
      plaza: 'Town Square',
      store: 'Market Store',
      mine: 'Deep Mine',
    },
    stageListening: 'Click any resident portrait to follow, or press Next Scene to advance the story',
    avatarBarHint: 'Avatar Mode: WASD/Click to walk · Click river to fish · Click mine to delve · Click farm to tend',
    avatarModeToastOn: 'Entered Avatar Mode! Walk smoothly in 4 directions with WASD or click, enter interiors, and talk face-to-face.',
    avatarModeToastOff: 'Returned to God Observer View—pan, zoom, and direct the living town.',
    zoomReset: 'Fit Map',
    liveModeBtn: 'Live',
    replayModeBtn: 'Replay',
    replayScrubLabel: (idx, total) => `Timeline Replay · Scene ${idx} / ${total}`,
    replayEmpty: 'Run a few scenes first to scrub and replay any moment in history.',
    forkTimelineBtn: 'Fork Timeline',
    forkedToast: (name) => `Created parallel timeline "${name}"!`,
    cluesTitle: 'Key Clues & Secrets',
    cluesLocked: 'Undiscovered · Watch or interrogate residents to uncover',
    clueUnlockedToast: (title) => `Clue Unlocked: "${title}"!`,
    needsLabels: { energy: 'Energy', social: 'Social', curiosity: 'Curiosity', peace: 'Peace' },
    dfInviteBtn: 'Invite DF Card',
    dfImportModalTitle: 'DiceFrame Character Card Studio · 21-Frame 4-Dir Sprites',
    dfImportModalSub: 'Import any OC / SillyTavern card read-only. Portrait uses your card artwork; map avatar supports 13 built-in 21-frame skins or auto-chromakeyed custom 21-frame uploads.',
    wardrobePickLabel: 'Pick a Built-In 21-Frame 4-Direction Sprite Skin (Zero Cost)',
    customSpriteTitle: 'Custom: Upload 21-Frame Green-Screen Spritesheet (Auto Chromakey)',
    customSpriteDesc: 'Download the 21-frame pose skeleton + copy prompt, generate once in Gemini or any image model, and upload here for instant automatic green-screen removal!',
    customSpriteDownloadTpl: 'Download 21-Frame Skeleton',
    customSpriteCopyPrompt: 'Copy 21-Frame Prompt',
    customSpriteUploadBtn: 'Upload 21-Frame Green-Screen PNG',
    customSpriteReady: 'Custom 21-frame spritesheet ready!',
    customSpriteCopiedToast: 'Copied 21-frame spritesheet prompt!',
    avatarSkinLabel: 'Switch Avatar 21-Frame Skin',
    lobbyFeaturedTitle: 'Step Into a Living World',
    lobbyFeaturedSub: 'Launch a curated world in one click, or craft custom terrain, residents, and lorebooks.',
    lobbyPlayWorldBtn: 'Quick Start',
    lobbyResumeWorldBtn: 'Continue World',
    lobbyCustomizeWorldBtn: 'Customize',
    lobbyContinueLatestLabel: 'Continue Latest',
    lobbyWorldsSectionLabel: 'Featured Worlds',
    lobbySavedTimelinesTitle: 'Your Saved Timelines',
    lobbySaveMeta: (day, npcCount, seed) => `Day ${day} · ${npcCount} residents · #${seed}`,
    lobbyEmptyCtaBtn: 'Create Your First Town',
    lobbyAiOnline: 'AI Ready',
    lobbyAiOffline: 'Setup AI',
    lobbyBrandV3Title: 'Worlds',
    lobbyBrandV3Sub: 'DiceFrame Living Sandbox',
    castCountBadge: (n) => `${n} residents`,
    castListTitle: 'Cast Roster',
    backToLobbyBtn: 'Worlds',
    interactHint: (name) => `Click to interact: ${name}`,
    hoveredObjectToast: (name, desc) => `[${name}] ${desc}`,
    speakingBadge: 'Speaking',
    codexTabCast: 'Residents',
    codexTabClues: 'Case Clues',
    codexTabChronicle: 'Chronicle',
    hotbarAvatar: 'Avatar',
    hotbarExitAvatar: 'Observe',
    hotbarDirector: 'Director',
    hotbarCards: 'DF Cards',
    hotbarClues: 'Clues',
    uiScaleLabel: 'UI Scale',
    uiScaleReset: 'Reset',
    displaySettingsBtn: 'Display Settings',
    talkingToLabel: (name) => `Speaking with ${name}`,
    avatarWalkGuide: 'WASD / Arrows to walk · Click ground to pathfind · Click objects to interact',
    minimizeStageBtn: 'Hide Stage',
    expandStageBtn: 'Show Dialogue',
    spritePromptBuilder: (name, desc) =>
      [
        'Using reference-21frame.png as the exact pose layout, draw a crisp 21-frame chibi RPG character spritesheet.',
        `Character Name: ${name}`,
        `Appearance & Persona: ${desc}`,
        'Strict 6x5 grid on pure chroma green (#00B000), no text or gridlines, 1:1 aspect ratio.',
        'Row 1: 6 frames walk left; Row 2: 6 frames walk down; Row 3: 6 frames walk up; Row 4 cols 1-3: idle down/up/left; Row 5: blank.',
      ].join('\n'),
  },
  v4: {
    themeLabel: 'UI Theme',
    themeObsidian: 'Obsidian Brass',
    themeParchment: 'Parchment Daylight',
    soundLabel: 'Audio',
    soundOn: 'On',
    soundOff: 'Muted',
    aiSetupBtn: 'AI & ImageGen Setup',
    aiSetupTitle: 'Worlds · AI Provider & ImageGen Guide',
    aiSetupSubtitle: 'Uses DiceFrame canonical ai_providers catalog directly—configure & test connectivity without leaving /town.',
    aiLlmLabel: 'Dialogue & Scenario LLM',
    aiImageGenLabel: 'Art ImageGen API',
    aiReadyBadge: 'Ready',
    aiNotConfiguredBadge: 'Not Configured',
    aiDisabledBadge: 'Disabled',
    aiTabRouting: 'Model Routing',
    aiTabProviders: 'Providers',
    aiOpenFullSettingsBtn: 'Full Settings',
    aiSelectProviderLabel: 'Provider',
    aiSelectProviderPlaceholder: 'Select a provider…',
    aiEnableImageGenLabel: 'Enable AI ImageGen (Portraits / 21-Frame / Props)',
    aiSaveRoutingBtn: 'Save Model Routing',
    aiAddProviderBtn: 'Add Provider',
    aiDeleteProviderBtn: 'Delete Provider',
    aiDeleteProviderConfirm: 'Delete this provider? Linked model references and credentials will also be cleared.',
    aiKeySavedPlaceholder: 'Key saved (leave blank to keep)',
    aiModelsListLabel: 'Saved Models (comma-separated for quick pick)',
    aiNoProvidersHint: 'No providers yet—add one in the Providers tab first.',
    aiProviderModelsCount: (n) => `${n} models`,
    aiKeyPresentBadge: 'Key set',
    aiKeyMissingBadge: 'No key',
    aiSaveProviderBtn: 'Save Provider',
    aiQuickAddTitle: 'Provider Connection & Credentials (Shared ai_providers)',
    aiProviderNameLabel: 'Provider Name',
    aiBaseUrlLabel: 'Base URL',
    aiApiKeyLabel: 'API Key (Optional for local endpoints)',
    aiApiFormatLabel: 'API Format',
    aiLlmModelLabel: 'Main LLM Model',
    aiImageModelLabel: 'ImageGen Model (Optional)',
    aiSaveApplyBtn: 'Save & Activate',
    aiTestBtn: 'Test Connection',
    aiTestOk: 'Connection verified!',
    aiTestFail: 'Unreachable—check Base URL and API Key',
    aiSavedToast: 'AI provider settings saved',
    aiOfflineFallbackHint: 'Even without an LLM configured, offline scenarios, dice checks, farming, and World Forge work out of the box.',
    aiImageFallbackTitle: 'No ImageGen API configured? You can still craft everything',
    aiImageFallbackDesc: 'Download the 21-frame pose template in World Forge, generate art in any web tool, and drop it here for automatic green-screen removal & foot alignment.',
    doomClockLabel: 'Doom Clock',
    doomClockRemaining: (rem, total) => `${rem}/${total} ticks left`,
    aquariumBadge: 'Free Roam Mode',
    interactPromptKey: 'E',
    interactTalkBtn: 'Talk',
    interactCheckBtn: 'Roll Check',
    onboardingTitle: 'Welcome to DiceFrame Worlds',
    onboardingSteps: [
      '1. Click Avatar below, walk with WASD, and press [E] near residents to talk or roll a skill check',
      '2. Use Dice Check (Perception / Insight / Persuasion / Stealth) to uncover Fate Seed clues and accuse the culprit',
      '3. Open World Forge to switch HD-2D terrain topologies & weather live, or construct 3D buildings and lights directly on the map',
    ],
    onboardingDismissBtn: 'Got it',
    hotbarDice: 'Dice Check',
    hotbarForge: 'World Forge',
    diceModalTitle: 'TRPG Skill Check & Confrontation Stage',
    diceModalSubtitle: 'Every check leaves real marks on resident trust, clues, and the Doom Clock.',
    diceTargetLabel: 'Target',
    diceSkillLabel: 'Skill',
    diceApproachPlaceholder: '(Optional) Describe how you approach the check...',
    diceRollBtn: 'Roll Dice',
    diceRolling: 'Rolling...',
    diceAccuseTab: 'Formal Accusation',
    diceCheckTab: 'Skill Check',
    diceAccuseTitle: 'Unveil the Fate Seed · Final Confrontation',
    diceAccuseSelectLabel: 'Accuse the Culprit (or Propose a Peaceful Pact)',
    diceAccuseMotivePlaceholder: 'Write your deduction or motive statement...',
    diceAccuseSubmitBtn: 'Deliver Verdict',
    dicePeacePactOption: 'Accuse Nobody · Broker a Peaceful Pact',
    diceLogTitle: 'Recent Check Log',
    diceNoLogsYet: 'No checks rolled yet. Approach someone and press [E] or roll right here!',
    skills: {
      perception: { label: 'Perception', desc: 'Spot physical traces, footprints & hidden caches' },
      insight: { label: 'Insight', desc: 'Read lies, micro-expressions & hidden thoughts' },
      persuasion: { label: 'Persuasion', desc: 'Coax secrets and build resident trust' },
      stealth: { label: 'Stealth', desc: 'Shadow suspects and verify alibis quietly' },
    },
    outcomes: {
      crit_success: 'CRITICAL SUCCESS!',
      success: 'Success',
      failure: 'Failure',
      crit_failure: 'CRITICAL FAILURE!',
    },
    clueKeys: {
      clue_nervous_alibi: 'You caught a glaring timeline contradiction in their alibi.',
      clue_midnight_sighting: 'A witness whispers they saw a familiar silhouette slip away at midnight.',
      clue_cleared_alibi: 'Quiet verification confirms a solid alibi—likely a red herring.',
      clue_physical_trace: 'You uncovered a crucial physical trace tucked at the scene!',
    },
    motiveKeys: {
      stolen_ledger: 'Forged Ledger Cover-up',
      broken_oath: 'Broken Old Oath',
      hidden_heirloom: 'Missing Heirloom',
      smuggled_relic: 'Smuggled Relic',
      secret_pact: 'Underground Pact',
    },
    endingModalTitle: 'Chronicle Ending Scroll',
    endingTrueCulprit: {
      title: 'Truth Unveiled · Masterpiece Resolution',
      body: 'With airtight evidence and witness testimony, the culprit yields and peace returns to town.',
    },
    endingLuckyArrest: {
      title: 'Bold Accusation · Fragile Victory',
      body: 'Your instincts nailed the real instigator, though lingering gaps leave whispers in the alleys.',
    },
    endingWrongAccusation: {
      title: 'Wrongful Verdict · Shadow Escapes',
      body: 'An innocent resident bears the blame while the true mastermind slips quietly into the dusk.',
    },
    endingPeacefulPact: {
      title: 'Reconciliation · Peaceful Pact',
      body: 'Instead of condemnation, you forged a new covenant turning old secrets into shared renewal.',
    },
    endingCulpritEscaped: {
      title: 'Doom Clock Expired · Cold Trail',
      body: 'As the final bell tolls, the mastermind vanishes with the key evidence—awaiting a new timeline.',
    },
    endingTruthReveal: (culprit, motive) => `Fate Seed Truth: Culprit is "${culprit}" · Motive: ${motive}`,
    endingStatsLine: (clues, total, checks, day) => `Resolved Day ${day} · Clues ${clues}/${total} · ${checks} checks rolled`,
    endingForkBtn: 'Fork New Timeline from Here',
    endingContinueBtn: 'Keep Playing in Town',
    wizardStudioTitle: 'World Creation Studio · Craft Your Living Town',
    wizardQuickStartBtn: '1-Click Launch',
    wizardRandomBtn: 'Random Spark',
    wizardTabMode: '1. World & Map',
    wizardTabStory: '3. Scenario & Lore',
    wizardTabCast: '2. Custom Cast',
    wizardTabRules: '4. Seed & Rules',
    wizardPlayModes: {
      trpg: { title: 'TRPG Mystery Run', desc: 'Fate Seed, Doom Clock, skill checks & multi-ending chronicle' },
      aquarium: { title: 'Free Roam', desc: 'No countdown—relax and watch AI residents socialize & evolve' },
      sandbox: { title: 'GM Sandbox', desc: 'Free building upgrades, partial art swaps & world events' },
    },
    wizardArtStyleLabel: 'Art Style Preset (guides tone & imagegen prompts)',
    wizardArtStyles: [
      { id: 'watercolor_rpg', label: 'Watercolor RPG', prompt: 'Hand-painted warm storybook watercolor RPG town, crisp linework' },
      { id: 'ink_wuxia', label: 'Ink Wash Jiangnan', prompt: 'Traditional Chinese blue-green ink wash town, lantern glow, canals' },
      { id: 'cozy_ghibli', label: 'Pastoral Storybook', prompt: 'Sunlit lush pastoral village, painted clouds, cozy wooden roofs' },
      { id: 'steampunk_brass', label: 'Brass Clockwork', prompt: 'Gaslamp brass clockwork cobblestone town, warm amber fog' },
      { id: 'dark_gothic', label: 'Misty Coastal Harbor', prompt: 'Misty coastal gothic harbor town, weathered stone piers, oil lanterns' },
    ],
    wizardCustomStylePlaceholder: '(Optional) Extra art style notes...',
    wizardDoomPaceLabel: 'Doom Clock Pace',
    wizardDoomPaces: [
      { ticks: 8, label: 'Brisk (8 ticks)' },
      { ticks: 12, label: 'Standard (12 ticks)' },
      { ticks: 18, label: 'Relaxed (18 ticks)' },
      { ticks: 0, label: 'No Limit (Free Roam)' },
    ],
    wizardScenarioSourceLabel: 'Opening Scenario',
    wizardScenarioBuiltin: 'Built-in Theme',
    wizardScenarioCustom: '1-Sentence / AI Custom',
    wizardScenarioDfAdv: 'DF Adventure Package',
    wizardScenarioPromptPlaceholder: 'One sentence premise, e.g., On a stormy night, the belltower bronze key vanishes...',
    wizardScenarioGenBtn: 'Generate Scenario',
    wizardScenarioTitleLabel: 'Scenario Title',
    wizardScenarioHookLabel: 'Opening Hook',
    wizardScenarioEditPresetBtn: 'Tweak Text',
    wizardScenarioPhasesLabel: 'Scenario Phases',
    wizardNoDfAdventures: 'No DF adventure packages found locally—use a built-in or custom scenario.',
    wizardLoreTitle: 'Worldbook & Lore',
    wizardLoreSub: 'Relevant entries are automatically retrieved into resident dialogue and world events.',
    wizardLoreSummary: (entries, dfBooks) =>
      dfBooks > 0 ? `${entries} entries · ${dfBooks} DF lorebooks` : `${entries} entries`,
    wizardLoreLinkedDfLabel: 'Linked DF Lorebooks',
    wizardLoreManualBtn: 'Write',
    wizardLoreAiBtn: 'AI Generate',
    wizardLoreImportBtn: 'Import File',
    wizardLoreDfToggle: 'DF Lorebooks',
    wizardLoreEntryTitlePlaceholder: 'Entry title (e.g., Harbor Curfew)',
    wizardLoreEntryKwPlaceholder: 'Keywords (comma-separated)',
    wizardLoreEntryBodyPlaceholder: 'World lore body—automatically retrieved during resident dialogue & simulation...',
    wizardLoreAiTopicPlaceholder: 'World topic (e.g., Clockwork Fishing Hamlet)',
    wizardLoreAddEntryBtn: 'Add Entry',
    wizardLoreEmpty: 'No custom lore entries yet—start as is or add entries above.',
    wizardCustomNpcTitle: 'Add Custom Residents (Optional)',
    wizardCustomNpcNamePlaceholder: 'Resident name',
    wizardCustomNpcRolePlaceholder: 'Role title (e.g., Watchmaker)',
    wizardCustomNpcPersonaPlaceholder: 'Personality & secret...',
    wizardCustomNpcAddBtn: 'Add Resident',
    wizardAvatarStatsLabel: 'Avatar Starting Skill Modifiers (1-5)',
    wizardRuleSystemLabel: 'Skill Check Rule System',
    wizardRuleSystems: {
      d20: { title: 'Classic d20', desc: '1d20 + skill mod vs DC; nat 20 crit / nat 1 fumble' },
      d100: { title: 'Percentile d100', desc: 'Roll 1-100 under skill threshold; 1-5 crit / 96-100 fumble' },
      narrative: { title: 'Narrative Flow', desc: 'Dice-free dramatic beats driven by specialization' },
    },
    forgeTitle: 'World Forge · Partial Swaps · Map Painter · Multi-Zone',
    forgeSubtitle: 'Replace single buildings without redrawing the 2K map, paint walkable map.tmj roads in 15s, preview 21-frame walk cycles, and expand zones.',
    forgeTabPlots: 'Building Plots',
    forgeTabMap: 'Map & Road Painter',
    forgeTabSprite: '21-Frame Studio',
    forgeTabZones: 'Zones & Visitors',
    forgePlotLevel: (lv, max) => `Lv.${lv} / ${max}`,
    forgePlotUpgradeBtn: 'Upgrade Plot',
    forgePlotReplaceImgBtn: 'Swap Building PNG',
    forgePlotCustomTag: 'Custom Override Active',
    forgeMapUploadBtn: 'Choose Map Image (PNG/JPG)',
    forgeMapBrushWalkable: 'Walkable Road Brush',
    forgeMapBrushErase: 'Eraser (Obstacle)',
    forgeMapBrushSize: 'Brush Size',
    forgeMapZoneNameLabel: 'Zone Name',
    forgeMapSaveBtn: 'Export map.tmj & Apply',
    forgeMapHint: 'Paint green over walkable streets and plazas directly on your map image, then save to generate a real Tiled map.tmj!',
    forgeMapSavedToast: 'Custom map & walkable map.tmj saved and activated!',
    forgeSpritePreviewTitle: 'Live 21-Frame 4-Direction Walk Preview',
    forgeSpritePlayDir: { left: 'Walk Left', right: 'Walk Right', down: 'Walk Down', up: 'Walk Up' },
    forgeSpriteUploadBtn: 'Upload 21-Frame Green-Screen PNG',
    forgeSpriteApplyAvatarBtn: 'Equip on My Avatar',
    forgeZonesTitle: 'Multi-Zone Atlas (Overworld <-> Interior / Custom)',
    forgeZoneActiveBadge: 'Active',
    forgeZoneSwitchBtn: 'Travel Here',
    forgeZoneNames: {
      zoneMain: 'Main Overworld Town',
      zoneSanctuary: 'Interior Sanctuary / Hideout',
      zoneCustom: 'Custom Expanded Zone',
    },
    forgeVisitorTitle: 'Async Visiting Traveler Card (3-Day Stay)',
    forgeVisitorNamePlaceholder: 'Traveler name',
    forgeVisitorOriginPlaceholder: 'Home town',
    forgeVisitorNotePlaceholder: 'Travel note or greeting...',
    forgeVisitorInviteBtn: 'Welcome Visitor',
    forgeVisitorEmpty: 'No visitors currently in town. Send a traveler card to host a guest!',
    forgeVisitorDaysLeft: (days) => `${days}d stay left`,
    customUploadPortraitBtn: 'Upload Portrait',
    customUploadSpriteBtn: 'Upload 21-Frame',
    downloadTemplate21Btn: '21-Frame Template',
    customOpeningMapBtn: 'Upload Custom World Map (PNG/JPG)',
    customOpeningMapClearBtn: 'Use Built-In Map',
    customOpeningMapBadge: 'Custom Map Ready',
    openingAtmosphereLabel: 'Opening Time & Weather (drives live rain, lighting & drama tone)',
    openingAtmospheres: [
      { id: 'morning_sun', label: 'Morning Sun · 07:30', weather: 'sunny', minutes: 450 },
      { id: 'noon_sun', label: 'Afternoon Glow · 14:00', weather: 'sunny', minutes: 840 },
      { id: 'dusk_rain', label: 'Dusk Rain · 18:30', weather: 'rainy', minutes: 1110 },
      { id: 'night_rain', label: 'Midnight Storm · 22:00', weather: 'rainy', minutes: 1320 },
    ],
    castRosterTitle: (n) => `Full Town Roster (${n} residents · click anyone to edit name, portrait, persona & sprite)`,
    castAddBlankBtn: 'New Original Character',
    castAiGenBtn: 'AI Spark 1 Resident',
    castImportDfBtn: 'Import DF Card',
    castDfPickerTitle: 'Import Residents from DiceFrame Cards',
    castDfSearchPlaceholder: 'Search by name, class, or background…',
    castDfAddBtn: 'Add to Cast',
    castDfAddedBadge: 'Added',
    castDfEmptyHint: 'No DiceFrame character cards found yet. Create one in the main Character Library first.',
    castDfNoMatch: 'No matching character cards',
    castDfImportedToast: (name) => `Imported DF card "${name}" into cast roster`,
    castPickTemplateBtn: 'Pick Template',
    castTplTabBuiltin: 'Preset Templates',
    castTplTabDf: 'DF Cards',
    castTplAllWorlds: 'All Worlds',
    castTplSearchPlaceholder: 'Search template name, role, or bio…',
    castTplAppliedToast: (name) => `Applied character template "${name}"`,
    castClearAllBtn: 'Clear & Build From Scratch',
    castRestoreDefaultBtn: 'Restore Defaults',
    castEmptyHint: 'Roster is empty! Add your own original characters or click AI Spark to build from scratch.',
    castEditTitle: 'Customizing Resident',
    castNameLabel: 'Name',
    castRoleLabel: 'Role Title',
    castPersonaLabel: 'Personality & Secret',
    castGreetingLabel: 'Opening Greeting',
    castAvatarLabel: 'Portrait (upload any image for auto square crop)',
    castSpriteLabel: '21-Frame Walk Sprite (pick built-in or upload green-screen)',
    castDeleteBtn: 'Remove',
    fateSeedExplainTitle: 'What Does Fate Seed Actually Control?',
    fateSeedExplainBody: 'Fate Seed deterministically assigns the culprit, hides the 4 investigation clues across residents & objects, and branches random drama twists. Share a seed to replay the same mystery, or reroll for a brand-new truth.',
    worldSummaryMapLabel: 'World Map',
    worldSummaryCastLabel: 'Residents',
    worldSummaryLoreLabel: 'Lore Entries',
    worldSummaryAtmosLabel: 'Atmosphere',
    inspectorCustomizeBtn: 'Swap Portrait / Sprite',
    inspectorSaveBtn: 'Save Profile',
    storytellerLabel: 'AI Storyteller Personality (paces organic random world twists)',
    storytellers: {
      peaceful: { title: 'Peaceful Pastoral', desc: 'Cozy rhythms, gentle weather shifts, and friendly visitors' },
      dramatic: { title: 'Dramatic Arc', desc: 'Escalating tension: sudden rain shelters, anonymous tips & rivalries' },
      randy: { title: 'Randy Chaos', desc: 'Pure unpredictability—storms, windfalls, sudden feuds & wild rumors' },
    },
    castForgeEnsembleBtn: 'Roll Full Original Cast',
    bulletinTabTitle: 'Town Bulletin Board & Anonymous Notes',
    bulletinTitlePlaceholder: 'Notice or anonymous letter title...',
    bulletinContentPlaceholder: 'Post a notice, clue, or bait rumor—residents only learn it after walking past and reading...',
    bulletinAnonLabel: 'Post Anonymously (skeptics doubt it, gossipers amplify it)',
    bulletinPostBtn: 'Pin to Board',
    bulletinPostedToast: 'Pinned to the town square bulletin board!',
    bulletinEmpty: 'Board is empty. Pin a public notice or anonymous bait rumor and watch residents spread it!',
    bulletinReadCount: (n) => `Read by ${n} resident(s)`,
    traitLabels: {
      gossiper: 'Gossiper',
      secretive: 'Secretive',
      hotheaded: 'Hotheaded',
      frugal: 'Frugal',
      romantic: 'Romantic',
      night_owl: 'Night Owl',
      curious: 'Curious',
      loyal: 'Loyal',
      skeptic: 'Skeptic',
      generous: 'Generous',
    },
    goalLabels: {
      gather_rumor: 'Gathering town rumors',
      earn_gold: 'Saving up gold',
      protect_secret: 'Guarding a secret',
      seek_ally: 'Seeking a trusted ally',
      inspect_square: 'Checking the square board',
      rest_indoors: 'Sheltering & resting indoors',
      keep_appointment: 'Heading to scheduled rendezvous',
    },
    coreBeliefsTitle: 'Nightly Reflections · Core Beliefs',
    scenarioKindLabel: 'Core Scenario Rule Engine (drives the town win condition & drama)',
    scenarioKinds: {
      mystery: { title: 'TRPG Mystery Case', desc: 'Clue checks, face-to-face evidence confrontation & culprit counterplay' },
      werewolf: { title: 'Snow-Night Werewolf', desc: 'Day social probing -> Dusk exile vote -> Night wolves & guard -> Dawn report' },
      battle_royale: { title: 'Rising-Tide Battle Royale', desc: '5-ring ocean tide shrinks the island with supply drops & clashes until rescue' },
      council_vote: { title: 'Council Vote Politics', desc: 'Lobby voters by day -> Speeches -> Public ballot with inner thoughts -> Verdict' },
      relic_hunt: { title: 'Unique Relic Hunt', desc: 'One scarce relic sits in a resident pocket—trade, steal, or forge an alliance' },
      slice_of_life: { title: 'Cozy Slice-of-Life', desc: 'Zero countdowns or eliminations—relaxed tea chats, building & peaceful daily life' },
    },
    scenarioConsoleTabTitle: 'Scenario Engine',
    confrontTitle: 'Face-to-Face Evidence Confrontation',
    confrontNoClues: 'No clues discovered yet—press [2] to investigate residents or objects first!',
    confrontSelectClue: 'Pick a discovered clue to present',
    confrontBtn: 'Present Evidence',
    confrontClearedBadge: 'Alibi Cleared',
    confrontBonusBadge: (n) => `Confrontation Bonus +${n}`,
    confrontOutcomeLabels: {
      culprit_shaken: 'Visibly rattled—major crack in their alibi! (+3 bonus)',
      culprit_deflected: 'Deflected smoothly, though tension rose.',
      alibi_confirmed: 'Solid alibi verified—suspect cleared.',
    },
    councilTitle: 'Town Council Vote Game',
    councilTopics: {
      curfew_decree: 'Motion: Enforce Midnight Curfew',
      bridge_toll: 'Motion: Bridge Repair & Toll Stewardship',
      festival_steward: 'Motion: Elect Lantern Festival Steward',
      archive_key: 'Motion: Custody of the Archive Vault Key',
    },
    councilPhases: {
      campaign: 'Phase 1 · Lobbying',
      speeches: 'Phase 2 · Square Speeches',
      voting: 'Phase 3 · Open Ballots',
      verdict: 'Phase 4 · Final Verdict',
    },
    councilNextPhaseBtn: 'Advance Phase',
    councilResetBtn: 'Start New Council Round',
    councilLobbyBtn: 'Lobby Voter',
    councilLobbySuccess: 'Lobbying succeeded! Voter pledged to back your candidate.',
    councilLobbyFail: 'Unconvinced—the voter sticks to their own plan.',
    councilReasonLabels: {
      persuaded_by_player: 'Persuaded by your lobbying',
      self_interest: 'Backing their own ambition',
      skeptic_protest: 'Doubts the rival candidates',
      loyal_friend: 'Loyal to a trusted friend',
    },
    councilWinnerBanner: (name) => `Elected Council Winner: ${name} (posted to the Town Bulletin Board)`,
    relicTitle: 'Unique Scarce Relic Hunt',
    relicNames: {
      jade_seal: 'Ancient Jade Seal',
      brass_astrolabe: 'Brass Astrolabe',
      starlight_compass: 'Starlight Compass',
      crimson_key: 'Crimson Vault Key',
    },
    relicHolderLabel: 'Current Secret Holder',
    relicTradeBtn: 'Trade 80G (Persuasion)',
    relicStealBtn: 'Pickpocket (Stealth)',
    relicAllyBtn: 'Forge Pact (Insight)',
    relicOwnedBadge: 'You hold the unique relic!',
    relicActionSuccess: 'Success! Relic ownership shifted.',
    relicActionFail: 'Failed! The holder grew suspicious.',
    relicNotEnoughGold: 'Need 80G to trade—try Stealth or Alliance instead.',
    socialActionsTitle: 'Deep Avatar Interactions',
    socialPossessBtn: 'Possess Resident',
    socialUnpossessBtn: 'Exit Possession',
    socialFollowBtn: 'Ask to Follow Me',
    socialUnfollowBtn: 'Stop Following',
    socialAppointTitle: 'Schedule Rendezvous',
    socialAppointBtn: 'Set Meeting Point',
    socialCancelAppointBtn: 'Cancel Meeting',
    socialPossessedToast: (name) => `Now possessing ${name}—walk around town in their shoes!`,
    socialUnpossessedToast: 'Exited possession and returned to your own avatar.',
    socialFollowToast: (name) => `${name} is now following you! Walk in Avatar Mode to explore together.`,
    socialAppointToast: 'Appointment set! Resident is heading to the meeting spot.',
    forgeAutoRoadBtn: 'Auto-Detect Roads',
    forgeAutoRoadToast: (pct, rooms) => `Extracted ${pct}% walkable roads & suggested ${rooms} building zones.`,
    forgeBrushBoxLabel: 'Drag-Box Room',
    forgeRoomNamePlaceholder: 'Building or room name (e.g. Riverside Teahouse)',
    forgeRoomIndoorLabel: 'Indoor Rain Shelter',
    forgeRoomCount: (n) => `Labeled Rooms (${n})`,
    forgeTabProps: 'World Props',
    forgePropsHint: 'Choose a prop archetype and click the map preview to place it live in the world (campfires & lanterns glow at night!).',
    forgePropKinds: {
      build_cottage: { label: 'Cottage', desc: 'Cozy 3D house with peel-away roof & auto-registered AI location' },
      build_tavern: { label: 'Tavern Hall', desc: 'Lively timber hall with tables, counter & porch lanterns' },
      build_smithy: { label: 'Blacksmith Forge', desc: 'Stone forge with chimney, glowing hearth, anvil & weapon rack' },
      build_archive: { label: 'Library Archive', desc: 'Twin bookshelves & candlelit scholar desk for research' },
      build_store: { label: 'General Store', desc: 'Striped awning merchant shop with supply crates & counter' },
      build_council: { label: 'Council Hall', desc: 'Grand stone-foundation hall for town debates & trials' },
      build_watchtower: { label: 'Watchtower', desc: 'Tall spire tower overlooking the entire settlement' },
      build_apothecary: { label: 'Apothecary', desc: 'Herbalist clinic with glowing cauldron & medicine shelves' },
      build_shrine: { label: 'Shrine / Chapel', desc: 'Sacred sanctuary with candlelit altar & ceremonial rug' },
      build_dockhouse: { label: 'Dock Warehouse', desc: 'Timber waterfront boathouse stocked with barrels & cargo' },
      build_hut: { label: 'Thatch Hut', desc: 'Pitched thatch-roof cabin ideal for frontier or island camps' },
      build_gatehouse: { label: 'Stone Gatehouse', desc: 'Crenellated stone bastion guarding town approaches' },
      campfire: { label: 'Campfire', desc: 'Flickering hearth with warm night glow that draws residents' },
      lantern_post: { label: 'Lantern Post', desc: 'Iron streetlamp illuminating dusk & night pathways' },
      wind_lantern: { label: 'Festival Lantern', desc: 'Tall lacquered pillar with warm hanging silk lantern' },
      brazier: { label: 'Fire Brazier', desc: 'Iron firebowl on stone plinth for gates & plazas' },
      bench: { label: 'Wooden Bench', desc: 'Cozy roadside bench for resting and gossip' },
      stall: { label: 'Market Stall', desc: 'Canopied merchant stall stocked with fresh goods' },
      noticeboard: { label: 'Notice Board', desc: 'Wooden plaza board spreading town bulletins & rumors' },
      stone_well: { label: 'Stone Well', desc: 'Canopied village well with hanging wooden bucket' },
      statue: { label: 'Guardian Statue', desc: 'Carved stone monument on a stepped plaza plinth' },
      stone_table: { label: 'Stone Tea Table', desc: 'Courtyard stone table with four stools & teapot' },
      flower_bed: { label: 'Flower Planter', desc: 'Stone-edged garden bed adapting blossoms to world theme' },
      altar: { label: 'Votive Altar', desc: 'Outdoor stone shrine altar with glowing candles' },
      camp_tent: { label: 'Adventurer Tent', desc: 'A-frame canvas camp tent for scouts & survivors' },
      supply_crate: { label: 'Supply Crates', desc: 'Iron-banded expedition supply stack' },
      barrel_stack: { label: 'Oak Barrels', desc: 'Stacked iron-hooped barrels for taverns & docks' },
      signpost: { label: 'Crossroad Signpost', desc: 'Directional wooden signpost for trails & lanes' },
      drying_rack: { label: 'Drying Rack', desc: 'Timber drying frame with hanging cloth & provisions' },
      wooden_boat: { label: 'Wooden Skiff', desc: 'Beached wooden rowboat with resting oar' },
      haystack: { label: 'Haystack', desc: 'Golden farm hay mound for pastoral outskirts' },
      wood_fence: { label: 'Timber Fence', desc: 'Modular 2-tile fence rail for yards & perimeters' },
    },
    forgePropPlacedList: 'Placed World Props',
    forgePropRemoveBtn: 'Remove',
    propPlacedToast: 'World prop placed live on the map!',
    propTooCloseToast: 'Too close to another prop—pick a clearer spot.',
    plotImageUpdatedToast: 'Building overlay updated live on the map!',
    plotImageClearedToast: 'Reverted building back to original base map art.',
    plotClearImgBtn: 'Revert',
    uploadFailedToast: 'Image upload failed—check image format and sign-in status.',
    artGenNeedConfigToast: 'Bind an ImageGen model first in DiceFrame Settings or the top-right AI Setup panel.',
    artGenWorkingToast: 'Generating artwork via ImageGen model, please wait…',
    artGenFailedToast: 'AI image generation failed—check your ImageGen provider settings.',
    artGenSuccessToast: 'AI artwork generated and applied!',
    aiGenPortraitBtn: 'AI Portrait',
    aiGenSprite21Btn: 'AI Walk Anim',
    artExtraPromptLabel: 'Appearance / Outfit Extra Notes (Optional for AI Art)',
    artExtraPromptPlaceholder: 'e.g. silver ponytail, emerald hooded cloak, satchel, holding lantern…',
    aiGenMapBtn: 'AI 2K Map',
    aiGenPropBtn: 'AI Transparent Prop',
    aiGenBuildingBtn: 'AI Building',
    tokenModeLabel: 'Use Portrait Token Piece (walk immediately with any single portrait)',
    tokenModeHint: 'Upload any single portrait to walk immediately as a brass-framed RPG token.',
    advancedSpriteToggle: 'Advanced: Custom Walk Animation (Optional)',
    copySpritePromptBtn: 'Copy AI Prompt',
    copySpritePromptToast: 'Copied standard 21-frame prompt for Seedream / Gemini / ChatGPT!',
    wizardTabForgeOptional: '5. Map Forge (Optional)',
    wizardForgeOptionalBanner: 'Optional step: skip straight into the town anytime, or pre-detect roads, label indoor rooms & place props before launch.',
    forgeTabStudioZones: 'Library & Zones',
    mapModeLabel: 'World Map Generation Mode',
    mapModePreset: 'Curated Official Map',
    mapModeProcedural: 'Seed-Driven 2K Random Map (new rivers, roads & buildings per seed)',
    mapModeProceduralDesc: 'Synthesizes a clean, uncluttered 2K map directly from your seed with a 100% pixel-accurate walkable TMJ.',
    proceduralRerollBtn: 'Reroll Terrain Layout',
    proceduralWaterLabels: {
      vertical_river: 'North-South River',
      horizontal_river: 'Cross-Town Canal',
      curved_river: 'Winding Creek',
      lake_bay: 'Lakeside Peninsula',
    },
    librarySectionTitle: 'Cross-Save Asset Library & Community Packs (.zip)',
    libraryUploadBuildingBtn: 'Add Building (PNG)',
    libraryUploadPropBtn: 'Add Prop (PNG)',
    libraryImportPackBtn: 'Import Asset Pack (.zip)',
    libraryExportPackBtn: 'Export My Pack (.zip)',
    libraryEmptyHint: 'Your cross-save vault is empty. Add any building/prop PNG or import a community .zip pack to reuse across every town!',
    libraryAddedToast: 'Saved to your cross-save Asset Library!',
    packImportedToast: (name) => `Imported Asset Pack "${name}"! Ready for building & seeded maps.`,
    packImportFailedToast: 'Failed to import pack—ensure .zip contains terrain/buildings/props PNGs.',
    assetPackSelectLabel: 'Use Imported Asset Pack (Optional)',
    assetPackDefaultOption: 'Built-In Modular Library',
    hd2dPitchLabel: 'Pitch',
    hd2dStreetBtn: 'Street',
    hd2dOverlookBtn: 'Overlook',
    hd2dRenderModeHd2d: 'HD-2D',
    hd2dRenderModeClassic2d: '2D Map',
    hd2dRoofPeekHint: 'Hover roof to peek inside',
    hd2dPlacePropBtn: '3D Place',
    hd2dPlaceCancelBtn: 'Done',
    hd2dPlaceHintOk: 'Green tile ready · Click to place',
    hd2dPlaceHintBlocked: 'Blocked tile (water or wall)',
    trpgFeedBtn: 'Live Script',
    trpgFeedTitle: 'Live TRPG Theater',
    trpgFeedTabAll: 'All',
    trpgFeedTabDrama: 'Dialogue',
    trpgFeedTabChecks: 'Dice & Clues',
    trpgFeedEmpty: 'No scenes yet. Advance a tick to watch the cast act.',
    feedDayDivider: (day) => `Day ${day}`,
    autoPaceRunning: (speed) => `Auto-running (${speed}x) · Watch live or intervene anytime`,
    autoPacePaused: 'Paused · Click Play or Step in the top-left to advance',
    triggerCauseLabels: {
      god_whisper: 'Whisper',
      continuing_chat: 'Follow-up',
      scheduled_meetup: 'Meetup',
      weather_shelter: 'Rain Shelter',
      bulletin_rumor: 'Bulletin Rumor',
      personal_goal: 'Personal Goal',
      daily_encounter: 'Passing By',
    },
    formatWorldEffect: (eff) => {
      if (eff.type === 'schedule_meetup') {
        return `Meetup set: ${eff.actorName || ''}${eff.targetName ? ` & ${eff.targetName}` : ''} at ${eff.locationName || ''} (${eff.detail || ''})`
      }
      if (eff.type === 'post_bulletin') {
        return `Posted notice: ${eff.actorName || ''} pinned "${eff.detail || ''}"`
      }
      if (eff.type === 'verify_rumor') {
        return `Rumor checked: ${eff.detail || ''}`
      }
      if (eff.type === 'move_goal') {
        return `Heading out: ${eff.actorName || ''} set off for ${eff.locationName || eff.detail || ''}`
      }
      return eff.detail || ''
    },
    formatScenarioBeat: (beat) => {
      if (beat.kind === 'slice_of_life') {
        const map: Record<string, string> = {
          morning_market: `Morning stalls open: ${beat.actorName || 'A neighbor'} set out fresh goods`,
          midday_tea: `Midday tea: ${beat.actorName || 'A neighbor'} brewed a pot for passersby`,
          afternoon_craft: `Afternoon craft: ${beat.actorName || 'A neighbor'} started workshop chores`,
          evening_hearth: `Evening hearth: ${beat.actorName || 'A neighbor'} lit the warm lanterns`,
        }
        return map[beat.eventKey || ''] || 'Daily town rhythm flows onward'
      }
      if (beat.kind === 'werewolf') {
        if (beat.eventKey === 'vote_exile') return `Dusk ballot: ${beat.actorName || ''} was exiled`
        if (beat.eventKey === 'night_attack') return `Dawn news: ${beat.actorName || ''} fell during the night`
        if (beat.eventKey === 'peaceful_night') return `Night ${beat.round || 1} passed peacefully`
        if (beat.phase === 'dusk_vote') return 'Dusk bell rang — village voting begins'
        return `Werewolf advanced to Round ${beat.round || 1}`
      }
      if (beat.kind === 'council_vote') {
        if (beat.eventKey === 'verdict' && beat.actorName) return `Council verdict: ${beat.actorName} won the mandate`
        if (beat.eventKey === 'new_round') return `Council opened Round ${beat.round || 1}`
        return `Council moved to ${beat.phase || ''}`
      }
      if (beat.kind === 'battle_royale') {
        if (beat.winner) return `Island finale: ${beat.winner} escaped on the rescue boat!`
        if (beat.eventKey === 'eliminated') return `Tide clash: ${beat.actorName || ''} eliminated ${beat.targetName || ''}`
        return `Tide rose to Ring ${beat.round || 1}`
      }
      return ''
    },
    scenarioHud: {
      mystery: {
        onboardingSteps: [
          '1. Click Avatar below, walk with WASD, and press [E] near residents to talk or roll a skill check',
          '2. Use Dice Check (Perception / Insight / Persuasion / Stealth) to uncover Fate Seed clues and accuse the culprit',
          '3. Open World Forge to switch HD-2D terrain topologies & weather live, or construct 3D buildings and lights directly on the map',
        ],
        feedBtn: 'Live Script',
        feedTitle: 'Live TRPG Theater',
        tabAll: 'All',
        tabDrama: 'Dialogue',
        tabChecks: 'Dice & Clues',
        emptyHint: 'No scenes yet. Advance a tick to watch the cast act.',
        chronicleLabel: 'Case',
      },
      slice_of_life: {
        onboardingSteps: [
          '1. Click Avatar below to stroll around town with WASD and press [E] to chat with neighbors',
          '2. Open Town Life on the top right to enjoy everyday chatter and cozy scenes—no doom clock, no mystery required',
          '3. Open World Forge anytime to change time/weather, build cozy homes, and decorate the streets',
        ],
        feedBtn: 'Town Life',
        feedTitle: 'Cozy Town Journal',
        tabAll: 'All',
        tabDrama: 'Chitchat',
        tabChecks: 'Moments',
        emptyHint: 'Townsfolk are taking it easy. Advance a tick to listen in.',
        chronicleLabel: 'Journal',
        cozyStatusLabel: 'No doom clock · Relaxed slice-of-life sandbox',
        cozyResidentsCount: (n) => `${n} residents living peacefully`,
      },
      werewolf: {
        onboardingSteps: [
          '1. Watch residents form alliances by day, or enter Avatar mode to question suspects face-to-face',
          '2. Use the Werewolf panel on the right to inspect seats, call dusk votes, and advance night actions',
          '3. Click any resident to trace their alibis and suspicions until the wolves are caught',
        ],
        feedBtn: 'Werewolf',
        feedTitle: 'Werewolf Console',
        tabAll: 'All',
        tabDrama: 'Debates',
        tabChecks: 'Votes & Night',
        emptyHint: 'Snow falls softly. Advance a tick to watch residents test each other.',
        chronicleLabel: 'Briefing',
      },
      battle_royale: {
        onboardingSteps: [
          '1. Track the 5-ring rising tide and supply drops, or enter Avatar mode to explore the island yourself',
          '2. Open Survival on the right to monitor survivors, advance the tide ring, and follow clashes',
          '3. Outlast the tide until the rescue boat arrives for the final survivor',
        ],
        feedBtn: 'Survival',
        feedTitle: 'Battle Royale Feed',
        tabAll: 'All',
        tabDrama: 'Encounters',
        tabChecks: 'Supplies & Tide',
        emptyHint: 'Waves rise around the island. Advance a tick to see who moves first.',
        chronicleLabel: 'Report',
      },
      council_vote: {
        onboardingSteps: [
          '1. Enter Avatar mode to stroll through town and press [E] to lobby voters',
          '2. Open Council on the right to see candidates, voter thoughts, and advance speeches & voting',
          '3. Sway public opinion to carry your favored motion at the final ballot',
        ],
        feedBtn: 'Council',
        feedTitle: 'Council Chamber',
        tabAll: 'All',
        tabDrama: 'Speeches',
        tabChecks: 'Ballots & News',
        emptyHint: 'The council is gathering. Advance a tick to hear the first pitches.',
        chronicleLabel: 'Docket',
      },
      relic_hunt: {
        onboardingSteps: [
          '1. Follow town whispers to uncover who currently holds the single coveted relic',
          '2. Open Relic Hunt on the right to trade for it, steal it quietly, or form a defensive pact',
          '3. Outmaneuver rival factions to decide the relic’s final keeper',
        ],
        feedBtn: 'Relic Hunt',
        feedTitle: 'Relic Hunt Feed',
        tabAll: 'All',
        tabDrama: 'Intrigues',
        tabChecks: 'Relic Moves',
        emptyHint: 'Rumors swirl across town. Advance a tick to track the relic.',
        chronicleLabel: 'Lore',
      },
    },
    hd2dTopologyLabel: 'HD-2D Seed Terrain Topology (Rivers, Island & Streets)',
    hd2dTopologies: {
      river_valley: { label: 'River Valley', desc: 'Canal winds through town with wooden bridges' },
      snow_hollow: { label: 'Snow Hollow', desc: 'Icy stream & snow-dusted village with live snowfall' },
      island_ring: { label: 'Island Ring', desc: 'Tropical sand beach surrounded by azure ocean' },
      peninsula: { label: 'Peninsula', desc: 'Coastal headland bordered by open sea on 3 sides' },
      twin_rivers: { label: 'Twin Rivers', desc: 'Crossing waterways framing a central plaza island' },
      ring_town: { label: 'Ring Boulevard', desc: 'Looping cobblestone avenue connecting courtyards' },
    },
    hd2dBuildHouseBtn: '3D Build',
    hd2dBuildHintOk: 'Green lot clear · Click to construct 3D building',
    hd2dBuildHintBlocked: 'Lot blocked (too close to water, road, or building)',
    hd2dHouseBuiltToast: 'New 3D building constructed! Hover its roof to peek inside.',
    werewolfTitle: 'Werewolf Council · Live Control',
    werewolfPhases: {
      day_social: 'Day · Social Investigation',
      dusk_vote: 'Dusk · Exile Ballot',
      night_action: 'Night · Wolves & Guard',
      dawn_report: 'Dawn · Night Report',
    },
    werewolfRoles: {
      werewolf: 'Werewolf',
      seer: 'Seer',
      guard: 'Guard',
      witch: 'Witch',
      villager: 'Villager',
      hidden: 'Hidden Role',
    },
    werewolfNextPhaseBtn: 'Advance Phase',
    werewolfToggleHideBtn: (hidden) => (hidden ? 'God View: Reveal Roles' : 'Hide Roles (Mystery Mode)'),
    werewolfResetBtn: 'Restart Match',
    werewolfWinnerBanner: (winner) => (winner === 'wolves_win' ? 'Werewolves Win! Darkness claims the village.' : 'Villagers Win! Every werewolf has been exiled.'),
    werewolfAliveCount: (alive, total) => `Alive ${alive}/${total}`,
    werewolfExiledTag: 'Exiled',
    werewolfFallenTag: 'Fallen',
    werewolfLogLabels: {
      vote_exile: 'Exiled by Vote',
      night_attack: 'Night Attack',
      peaceful_night: 'Peaceful Night (Guarded)',
    },
    battleRoyaleTitle: 'Rising-Tide Battle Royale · Live Control',
    battleRoyaleTideLabel: (ring, max) => `Tide Ring · ${ring}/${max}`,
    battleRoyaleAdvanceBtn: 'Advance Tide & Clash',
    battleRoyaleResetBtn: 'Reset Match',
    battleRoyaleAliveCount: (alive, total) => `Survivors ${alive}/${total}`,
    battleRoyaleWinnerBanner: (name) => `Rescue Boat Arrived! ${name} is the lone champion!`,
    battleRoyaleLogLabels: {
      supply_claimed: 'Supply Found',
      skirmish: 'Skirmish',
      eliminated: 'Eliminated',
      boat_escape: 'Rescued Winner',
    },
    hd2dForgeTitle: 'HD-2D World Forge · Templates · 3D Build · Props',
    hd2dForgeSub: 'Every custom building automatically becomes a live AI location, and you can save edited layouts as reusable map templates.',
    hd2dForgeTabTerrain: 'Terrain & Sky',
    hd2dForgeTabTemplates: 'Map Templates',
    hd2dForgeTabBuildings: '3D Buildings',
    hd2dForgeTabProps: '3D Props',
    hd2dForgeTabVault: 'Vault & Visitors',
    hd2dForgeApplyWorldBtn: 'Apply Terrain & Climate',
    hd2dForgeWorldAppliedToast: 'HD-2D world topology and climate updated live!',
    hd2dForgeTimeLabel: 'Time of Day (Live Sun, Moon & Lamps)',
    hd2dForgeWeatherLabel: 'Weather',
    hd2dForgeWeatherSunny: 'Clear',
    hd2dForgeWeatherRainy: 'Rainy',
    hd2dForgeBuildHint: '12 theme-adaptive 3D building archetypes: enter an optional name, press R to rotate in 3D, and AI residents immediately visit what you build!',
    hd2dForgeBuiltListTitle: 'Constructed 3D Buildings (Synced as AI Locations)',
    hd2dForgeBuiltEmpty: 'No custom 3D buildings yet. Pick any archetype above to build on an open lot!',
    hd2dForgePlaceNowBtn: 'Place in 3D',
    hd2dForgePropHint: '20 3D world props (lit campfires, wells, statues, tents, boats & more). Press R to rotate 90° while placing.',
    hd2dForgeOpenLiveConsoleBtn: 'Open Live Theater Console',
    hd2dMapTemplates: {
      tplGrandMarket: { label: 'Grand Ring Market', desc: 'Ring boulevard with store, apothecary, watchtower, well & market stalls' },
      tplFrontierFort: { label: 'Frontier Keep', desc: 'Stone gatehouse, watchtower, council hall, armory forge & scout camp' },
      tplSanctuaryGrove: { label: 'Sanctuary Grove', desc: 'Alpine shrine, library, clinic, votive altar, statue & tea courtyard' },
      tplCastawayHarbor: { label: 'Castaway Harbor', desc: 'Signal lighthouse, boathouse, beach huts, skiff, campfire & tents' },
      tplTwilightFair: { label: 'Twilight Lantern Fair', desc: 'Twin rivers with riverside tavern, shrine, curio shop & lantern market' },
      tplBlankPeninsula: { label: 'Blank Coastal Canvas', desc: 'Clean peninsula with zero extra placements for freeform building' },
    },
    hd2dTemplateHint: 'Apply curated starter layouts in one click, or save your customized map as a reusable template across all saves.',
    hd2dTemplateSaveTitle: 'Save Current Map Layout as Template',
    hd2dTemplateNamePlaceholder: 'Template name (e.g. Night Market / Mystery Keep)',
    hd2dTemplateDescPlaceholder: 'Short layout notes (optional)',
    hd2dTemplateSaveBtn: 'Save Template',
    hd2dTemplateApplyBtn: 'Apply Template',
    hd2dTemplateAppliedToast: 'Map template applied! Custom buildings synced as AI locations.',
    hd2dTemplateSavedToast: 'Saved as a reusable map template!',
    hd2dTemplateDeletedToast: 'Deleted custom map template.',
    hd2dTemplateClearBtn: 'Clear Custom Buildings & Props',
    hd2dTemplateClearedToast: 'Cleared all custom buildings and props in this zone.',
    hd2dTemplateBuiltinTag: 'Built-in',
    hd2dTemplateCustomTag: 'Custom',
    hd2dTemplateCounts: (b, p) => `${b} buildings · ${p} props`,
    hd2dBuildCustomNamePlaceholder: 'Custom building name (optional, e.g. Moonlit Inn)',
    hd2dRotateHint: (deg) => `Facing ${deg}° (Press R to rotate)`,
    hd2dPropRenameBtn: 'Rename',
    hd2dPropRenamedToast: 'Name updated and synced to AI locations!',
    wizardMapTemplateLabel: 'Starter Map Template (Optional, includes preset 3D buildings & props)',
    wizardMapTemplateNone: 'Default Natural Layout (No extra presets)',
    wizardTemplateUniversalTab: 'Universal Cast',
    browseAllSkinsBtn: (n) => `Browse All (${n})`,
    skinGalleryTitle: 'Choose Character Appearance',
    skinGallerySub: 'Hover any character to preview animation; click to apply sprite & matching portrait',
    skinGalleryActiveTag: 'Active',
    hd2dForgePropCatAll: 'All (20)',
    hd2dForgePropCatLights: 'Lights & Fire',
    hd2dForgePropCatCivic: 'Civic & Plaza',
    hd2dForgePropCatCamp: 'Camp & Coast',
    hd2dForgePropCatCraft: 'Market & Craft',
  },
}

export function getTownCopy(locale: Locale): TownCopy {
  if (locale === 'zh-CN') return zhCN
  return en
}
