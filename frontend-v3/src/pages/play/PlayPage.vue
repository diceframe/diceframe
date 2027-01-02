<script setup lang="ts">
import type { PlaySidebarTab } from '@/features/play/usePlayInvestigation'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { bumpGameViews } from '@/features/views/game/gameViewsBus'
import { useRoute, useRouter } from 'vue-router'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import JoinFriendModal from '@/components/common/JoinFriendModal.vue'
import RelayStatusDetails from '@/components/common/RelayStatusDetails.vue'
import PlayAtmosphereBackdrop from './PlayAtmosphereBackdrop.vue'
import PlayEmptyState from './PlayEmptyState.vue'
import PlayHeaderBar from './PlayHeaderBar.vue'
import PlayModalsHost from './PlayModalsHost.vue'
import PlayPluggableOverlays from './PlayPluggableOverlays.vue'
import PlayWorkspace from './PlayWorkspace.vue'
import { resolveRulesetUi } from '@/features/rulesets/uiRegistry'
import type { JsonRecord } from '@/features/rulesets/api'
import type { DeepWorkbenchTab } from '@/features/play-panels/PlayDeepPanelsModal.vue'
import { extractCurrencySystem } from '@/lib/currency'
import type { PendingQuoteAction } from './PlayInlineProposals.vue'
import { catalogApi } from '@/api/endpoints'
import { getCurrentGameKey, hasAccessToken, peekApiCache } from '@/api/client'
import type { GameDetail, LogEntry, PlayerSeat, PrivateMessage, RuleSummary } from '@/api/types'
import { useGameAudio, useGameStream, useSidebarResize, useTacticalSceneState } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleTitleById, setSavedPlayUserId } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'
import { setGestureTrackingActive } from '@/lib/gestureEntropy'
import { useToastStore } from '@/stores/useToastStore'
import { extractPlayerSkills, type InlineAdventureChoice } from './playAdventureHelpers'
import { resolveActiveRoundNumber } from './playLoadSync'
import { resolvePlayIdentity } from './playViewerIdentity'
import { usePlayActions, type OptimisticPlayAction } from './usePlayActions'
import { usePlayGameLoader } from './usePlayGameLoader'
import { usePlayBackdrop } from './usePlayBackdrop'
import { usePlayPeerRecovery } from './usePlayPeerRecovery'
import { supportsAuthoritativeIntents, usePlayRulesetGameplay } from './usePlayRulesetGameplay'
import { usePlaySeatOps } from './usePlaySeatOps'

const CINEMA_STORAGE_KEY = 'df_play_cinema_mode'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const showEyebrow = computed(() => locale.value === 'zh-CN' || locale.value === 'ja')
const { mode, toggleThemeMode } = useThemeState()
const toast = useToastStore()

const gameKey = computed(() => String(route.query.game || getCurrentGameKey() || ''))
const cachedGame = gameKey.value ? peekApiCache<GameDetail>(`/games/${encodeURIComponent(gameKey.value)}`) : undefined
const game = ref<GameDetail | null>(cachedGame || null)
const rulesList = ref<RuleSummary[]>(peekApiCache<{ rules?: RuleSummary[] }>('/rules')?.rules || [])
const players = ref<PlayerSeat[]>([])
const viewingUserId = ref('')
const contextUserId = ref('')
const npcs = ref<Array<Record<string, unknown>>>([])
const ruleAttrs = ref<Array<Record<string, unknown>>>([])
const ruleMeta = ref<Record<string, unknown> | null>(null)
const currencySystem = computed(() => extractCurrencySystem(ruleMeta.value))
const currencyFallbackLabel = computed(() => String(ruleMeta.value?.currency || ''))
const gameLog = ref<LogEntry[]>([])
const logTotal = ref(0)
const logPage = ref(1)
const loadingOlderLog = ref(false)
const checkReveals = ref<Record<string, unknown>>({})
const logDiceRevealMode = ref('')
const privateMessages = ref<PrivateMessage[]>([])
const sceneBackdropUrl = ref('')
const { playBackdropUrl } = usePlayBackdrop(game, sceneBackdropUrl)
const loading = ref(false)
const loadError = ref('')
const submitting = ref(false)
const optimisticAction = ref<OptimisticPlayAction | null>(null)
const activeRoundNumber = computed(() => resolveActiveRoundNumber(game.value, gameLog.value))
const mobileDrawerOpen = ref(false)

// P0-11 / P0-13: Authoritative viewer identity decoupled from sidebar seat inspection
const isPreview = ref(false)
const delegate = ref(route.query.delegate === '1')
const viewerQuery = computed(() => ({
  user: route.query.user ? String(route.query.user) : undefined,
  share: route.query.share ? String(route.query.share) : undefined,
  delegate: delegate.value || undefined,
}))
const tableTalkVersion = ref(0); const unreadTableTalk = ref(0)
const playIdentity = computed(() => resolvePlayIdentity({
  game: game.value,
  isPreview: isPreview.value,
  routeUser: String(route.query.user || ''),
  routeShare: String(route.query.share || ''),
  hasAccessToken: hasAccessToken(),
  contextUserId: contextUserId.value,
  viewingUserId: viewingUserId.value,
}))
const isGm = computed(() => playIdentity.value.isGm)
const activeUserId = computed(() => playIdentity.value.effectiveActorId)
const authenticatedActorId = computed(() => playIdentity.value.authenticatedActorId || activeUserId.value)
const viewerReadonly = computed(() => isPreview.value && !delegate.value)
const lifecycleLocked = computed(() => {
  const raw = (game.value as unknown as JsonRecord | null)?.run_lifecycle
  const status = raw && typeof raw === 'object' ? String((raw as JsonRecord).status || 'playing') : ''
  return status === 'preparing' || status === 'ended' || game.value?.state === 'ended'
})

// P1-12: Responsive md+ check so dockWidth only applies on md+
const isMdUp = ref(typeof window !== 'undefined' ? window.matchMedia('(min-width: 768px)').matches : true)
let mdQuery: MediaQueryList | null = null
const onMdChange = (ev: MediaQueryListEvent) => {
  isMdUp.value = ev.matches
  if (ev.matches) mobileDrawerOpen.value = false
}

// Dock, Cinema (persisted), & Mobile Board/Chat Switcher
const dockSide = ref<'left' | 'right'>('left')
const { width: dockWidth, startResize } = useSidebarResize({ side: dockSide, initialWidth: 316, minWidth: 250, maxWidth: 460 })
const sidebarOpen = ref(true)
const activeTab = ref<PlaySidebarTab>('character')
const partySplitOpposite = ref(false)
const cinemaMode = ref(false)
try { cinemaMode.value = localStorage.getItem(CINEMA_STORAGE_KEY) === '1' } catch { /* ignore */ }
watch(cinemaMode, (val) => {
  try { localStorage.setItem(CINEMA_STORAGE_KEY, val ? '1' : '0') } catch { /* ignore */ }
})
const boardOpen = ref(false)
const mobileStageTab = ref<'board' | 'chat'>('board')
const stageOpen = ref(false); const phoneOpen = ref(false); const portraitStudioOpen = ref(false); const phoneUnread = ref(0)
watch(() => game.value?.phone_unread, (v) => { if (typeof v === 'number' && Number.isFinite(v)) phoneUnread.value = v }, { immediate: true })

// Modals
const rollModalOpen = ref(false); const askGmModalOpen = ref(false)
const directorModalOpen = ref(false); const recapModalOpen = ref(false)
const inviteModalOpen = ref(false); const prefsModalOpen = ref(false)
const lorebookSelectOpen = ref(false)
const storyboardModalOpen = ref(false)
const manualRollsOpen = ref(false)
const storyPortraitsOpen = ref(false)
const sceneImageModalOpen = ref(false)
const roomPasswordOpen = ref(false)
const roomPasswordMode = ref<'verify' | 'manage'>('verify')
const rulesetDrawerOpen = ref(false)
const deepWorkbenchOpen = ref(false)
const deepWorkbenchTab = ref<DeepWorkbenchTab>('economy')
const paymentModalOpen = ref(false)
const paymentModalConfig = ref<{ selfCheckout?: boolean; payerUid?: string; items?: string[] }>({})
function openPaymentModal(config: { selfCheckout?: boolean; payerUid?: string; items?: string[] } = {}) {
  paymentModalConfig.value = config
  paymentModalOpen.value = true
}
function openPaymentFromQuote(quote: PendingQuoteAction) {
  openPaymentModal({ selfCheckout: quote.selfCheckout, payerUid: quote.payerUid, items: quote.items })
}
const peerRepairModalOpen = ref(false)
const adventureChoice = ref<InlineAdventureChoice | null>(null)
const authoritativeIntentsSupported = computed(() => supportsAuthoritativeIntents(game.value))
const {
  gameplayRes, rulesetGameplay, combatSplitActive, combatFullscreen, openCombatFullscreen,
  toggleCombatFullscreen, closeCombatStage, rulesetBusy, hasAuthoritativeCombat,
  combatActive, combatStateVersion, rulesetRuntimeId, combatActors, pendingDecisions, openScene,
  encounterPending, loadGameplay, applyGameplayPayload, submitRulesetIntent, submitCombatMessage, resolveCombatDecision,
} = usePlayRulesetGameplay(gameKey, () => loadGame(), { supportsIntents: authoritativeIntentsSupported })
const directorProposal = computed<JsonRecord | null>(() => {
  const raw = (game.value as unknown as JsonRecord | null)?.director_proposal || rulesetGameplay.value?.director_proposal
  return raw && typeof raw === 'object' ? (raw as JsonRecord) : null
})
const roundImages = ref<Record<number, string[]>>({})
const editingPlayer = ref<PlayerSeat | null>(null); const dossierPlayer = ref<PlayerSeat | null>(null)

const { speakingKey, autoSpeak, toggleAutoSpeak, speak: handleSpeak, stopAudio } = useGameAudio(gameKey, gameLog)
const {
  scenesList, activeScene, activeSceneRevision, creatingBoard, loadTacticalScene, createQuickBattle,
  selectScene: handleSelectScene, importScene: handleImportScene, deleteScene: handleDeleteScene,
  moveToken: handleMoveToken, updateToken: handleUpdateToken, addWall: handleAddWall,
  addLight: handleAddLight, updateScene: handleUpdateScene, addToken: handleAddToken,
  deleteToken: handleDeleteToken, addEncounter: handleAddEncounter, setTurn,
} = useTacticalSceneState(gameKey, () => loadGame())

const {
  liveNarration, liveStory, streamResetReason, disconnected: sseDisconnected,
  accessClosed, clearLiveNarration, closeStream, connectStream, reconnectNow,
} = useGameStream({
  gameKey,
  onRefresh: (scope) => { void loadGame(scope) },
  onTacticalUpdate: () => { if (boardOpen.value) void loadTacticalScene() },
  onRoomPasswordRequired: () => {
    roomPasswordMode.value = 'verify'
    roomPasswordOpen.value = true
  },
})

const { loadGame, loadOlderLog, invalidatePendingLoads } = usePlayGameLoader({
  gameKey,
  viewerQuery,
  routeQuery: computed(() => route.query),
  game,
  rulesList,
  players,
  activeUserId: viewingUserId,
  contextUserId,
  npcs,
  ruleAttrs,
  ruleMeta,
  gameLog,
  logTotal,
  logPage,
  loadingOlderLog,
  checkReveals,
  logDiceRevealMode,
  privateMessages,
  sceneBackdropUrl,
  roundImages,
  adventureChoice,
  loading,
  loadError,
  submitting,
  optimisticAction,
  isPreview,
  delegate,
  activeTab,
  sidebarOpen,
  mobileDrawerOpen,
  tableTalkVersion,
  unreadTableTalk,
  roomPasswordMode,
  roomPasswordOpen,
  clearLiveNarration,
  loadGameplay,
  notifyError: msg => toast.error(msg),
})

const { peerSession, peerRecoveryState, peerRecoveryDetail, initializePeerForPlay, clearPeerRecovery } = usePlayPeerRecovery({
  gameKey,
  routeQuery: computed(() => route.query),
  t,
  onReady: () => {
    void loadGame().then(() => { if (game.value) { void connectStream(); void loadTacticalScene() } })
  },
  onRevoked: () => { closeStream(); game.value = null },
})

const { copySeatLink, setPlayerAway, setPlayerControl, kickPlayer } = usePlaySeatOps(gameKey, () => loadGame())

const {
  submitAction, runGmAction, handleRollbackRound, handleForceAdvance, handleEndCombat, handleLuckDecision,
} = usePlayActions({
  gameKey,
  activeRoundNumber,
  players,
  activeUserId,
  viewerQuery,
  submitting,
  optimisticAction,
  isGm,
  rulesetBusy,
  clearLiveNarration,
  loadGame,
  submitRulesetIntent,
})

watch(isGm, (gm) => {
  if (!gm && activeTab.value === 'gm') activeTab.value = 'character'
})

const gmTitle = computed(() => game.value?.gm_title || 'GM')
const ruleDisplayName = computed(() => resolveRuleTitleById(game.value?.rule_id, rulesList.value, locale.value, game.value?.rule_name))
const activePlayerSkills = computed(() => extractPlayerSkills(players.value, activeUserId.value))
const decisionBanner = computed(() => resolveRulesetUi(rulesetRuntimeId.value, String(game.value?.rule_id || ''))?.decisionBanner || null)

function selectPlayUser(uid: string) {
  viewingUserId.value = uid
  if (isGm.value || uid === playIdentity.value.authenticatedActorId) {
    setSavedPlayUserId(gameKey.value, uid)
  }
}

function toggleDelegate() {
  delegate.value = !delegate.value
  void router.replace({ query: { ...route.query, delegate: delegate.value ? '1' : undefined } })
}

watch(() => route.query.delegate, (val) => {
  delegate.value = val === '1' || val === 'true'
})

function resetGameScopedState() {
  closeStream(); clearLiveNarration(); stopAudio(); invalidatePendingLoads()
  game.value = null; players.value = []; viewingUserId.value = ''; contextUserId.value = ''; npcs.value = []; ruleAttrs.value = []; ruleMeta.value = null
  gameLog.value = []; logTotal.value = 0; logPage.value = 1; loadingOlderLog.value = false
  checkReveals.value = {}; logDiceRevealMode.value = ''; privateMessages.value = []
  sceneBackdropUrl.value = ''; roundImages.value = {}; optimisticAction.value = null; adventureChoice.value = null
  loadError.value = ''; boardOpen.value = false; loading.value = true
}

async function toggleBoard() {
  boardOpen.value = !boardOpen.value
  if (boardOpen.value) {
    combatSplitActive.value = false
    mobileStageTab.value = 'board'
    await loadTacticalScene()
  }
}

function toggleCombatSplit() {
  if (!combatActive.value) return
  combatSplitActive.value = !combatSplitActive.value
  if (combatSplitActive.value) boardOpen.value = false
  else combatFullscreen.value = false
}

async function onSceneCombatStarted() {
  await loadGame()
  await loadGameplay()
  rulesetDrawerOpen.value = true
}

watch(
  () => [String(gameKey.value || ''), game.value?.round_number ?? null],
  () => { if (gameKey.value) bumpGameViews(String(gameKey.value)) },
)

watch(gameKey, (nextKey, prevKey) => {
  if (nextKey !== prevKey) resetGameScopedState()
  if (!initializePeerForPlay()) return
  void loadGame().then(() => { if (game.value) void connectStream() })
})
watch(locale, async (reqLocale) => {
  if (!rulesList.value.length) return
  try {
    const res = await catalogApi.rules()
    if (locale.value === reqLocale) rulesList.value = res.rules || []
  } catch { /* keep current rules on transient failure */ }
})

onMounted(() => {
  setGestureTrackingActive(true)
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    mdQuery = window.matchMedia('(min-width: 768px)')
    isMdUp.value = mdQuery.matches
    mdQuery.addEventListener?.('change', onMdChange)
  }
  if (!initializePeerForPlay()) return
  void loadGame().then(() => {
    if (game.value) {
      void connectStream()
      void loadTacticalScene()
    }
  })
})
onBeforeUnmount(() => {
  setGestureTrackingActive(false)
  clearPeerRecovery()
  mdQuery?.removeEventListener?.('change', onMdChange)
})
</script>

<template>
  <div class="relative h-full min-h-0 flex-1 w-full flex flex-col overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
    <PlayAtmosphereBackdrop :play-backdrop-url="playBackdropUrl" :mode="mode" />

    <PlayHeaderBar
      :game="game" :game-key="gameKey" :players="players"
      :rule-display-name="ruleDisplayName" :scene-backdrop-url="playBackdropUrl"
      :mode="mode"
      :board-open="boardOpen" :stage-open="stageOpen" :phone-unread="phoneUnread"
      :cinema-mode="cinemaMode"
      :dock-side="dockSide"
      :is-gm="isGm"
      :access-closed="accessClosed"
      :sse-disconnected="sseDisconnected"
      :speaking-key="speakingKey"
      :auto-speak="autoSpeak"
      :unread-table-talk="unreadTableTalk"
      @back="router.push('/overview')"
      @toggle-board="toggleBoard" @toggle-stage="stageOpen = !stageOpen"
      @open-phone="phoneOpen = true" @open-portraits="portraitStudioOpen = true"
      @toggle-cinema="cinemaMode = !cinemaMode"
      @toggle-dock="dockSide = dockSide === 'left' ? 'right' : 'left'"
      @toggle-theme="toggleThemeMode" @toggle-auto-speak="toggleAutoSpeak" @stop-audio="stopAudio"
      @open-table-talk="cinemaMode = false; activeTab = 'party'; sidebarOpen = true; mobileDrawerOpen = true; unreadTableTalk = 0"
      @open-mobile-drawer="cinemaMode = false; mobileDrawerOpen = true; if (activeTab === 'party') unreadTableTalk = 0"
      @reconnect="reconnectNow" @force-advance="handleForceAdvance"
    />

    <!-- Peer Session Recovery / Empty / Error State -->
    <div v-if="peerRecoveryState === 'restoring'" data-testid="play-peer-restoring" class="relative z-10 flex-1 overflow-y-auto grid place-items-center p-6">
      <div class="df-hero-frame df-liquid-glass max-w-md w-full rounded-3xl p-8 text-center space-y-3">
        <p class="text-sm font-semibold text-[var(--accent-strong)]">{{ t('directConnectRestoringSession') }}</p>
        <RelayStatusDetails v-if="peerSession.mode === 'hubless'" class="text-left" :relay-statuses="peerSession.relayStatuses" :fallback-relays="peerSession.activeRelays" :selection-mode="peerSession.relaySelectionMode" :diagnostic="peerSession.diagnostic" allow-self-probe />
      </div>
    </div>
    <PlayEmptyState
      v-else-if="peerRecoveryState === 'manual-repair' || peerRecoveryState === 'lost'"
      :game-key="gameKey" :show-eyebrow="showEyebrow" :subtitle="peerRecoveryDetail"
      :load-error="peerRecoveryState === 'manual-repair' ? t('directConnectManualRepairTitle') : t('directConnectSessionLostTitle')"
      :repair-label="t('directConnectRepairAction')"
      @back="router.push('/overview')" @repair="peerRepairModalOpen = true" @retry="initializePeerForPlay()"
    />
    <PlayEmptyState v-else-if="!gameKey || (!loading && !game)" :game-key="gameKey" :load-error="loadError" :show-eyebrow="showEyebrow" @back="router.push('/overview')" @retry="loadGame()" />
    <DfLoadingState v-else-if="!game" :loading="loading" :loaded="false" :error="loadError" variant="play" @retry="loadGame()" />

    <!-- Main Play Workspace Body -->
    <PlayWorkspace
      v-else
      v-model:sidebar-open="sidebarOpen" v-model:mobile-drawer-open="mobileDrawerOpen"
      v-model:active-tab="activeTab" v-model:unread-table-talk="unreadTableTalk"
      v-model:party-split-opposite="partySplitOpposite" v-model:board-open="boardOpen"
      v-model:mobile-stage-tab="mobileStageTab"
      :game="game" :game-key="gameKey" :players="players" :npcs="npcs" :rule-attrs="ruleAttrs"
      :private-messages="privateMessages" :game-log="gameLog" :log-total="logTotal" :loading-older-log="loadingOlderLog"
      :active-user-id="activeUserId" :authenticated-actor-id="authenticatedActorId" :viewing-user-id="viewingUserId"
      :viewer-query="viewerQuery" :scenes-list="scenesList" :active-scene="activeScene"
      :active-scene-revision="activeSceneRevision"
      :play-backdrop-url="playBackdropUrl" :is-gm="isGm" :viewer-readonly="viewerReadonly"
      :lifecycle-locked="lifecycleLocked" :currency-system="currencySystem" :currency-fallback-label="currencyFallbackLabel"
      :submitting="submitting" :optimistic-action="optimisticAction" :table-talk-version="tableTalkVersion"
      :open-scene="openScene" :combat-active="combatActive" :combat-state-version="combatStateVersion"
      :encounter-pending="encounterPending" :combat-split-active="combatSplitActive"
      :combat-fullscreen="combatFullscreen" :ruleset-runtime-id="rulesetRuntimeId"
      :ruleset-gameplay="rulesetGameplay" :gameplay-res="gameplayRes" :ruleset-busy="rulesetBusy"
      :has-authoritative-combat="hasAuthoritativeCombat" :pending-decisions="pendingDecisions"
      :combat-actors="combatActors" :decision-banner="decisionBanner" :gm-title="gmTitle"
      :active-player-skills="activePlayerSkills" :check-reveals="checkReveals"
      :log-dice-reveal-mode="logDiceRevealMode" :round-images="roundImages"
      :adventure-choice="adventureChoice" :director-proposal="directorProposal"
      :live-narration="liveNarration" :live-story="liveStory" :stream-reset-reason="streamResetReason"
      :speaking-key="speakingKey" :auto-speak="autoSpeak" :stage-open="stageOpen" :is-preview="isPreview" :delegate="delegate"
      :cinema-mode="cinemaMode" :dock-side="dockSide" :dock-width="dockWidth" :is-md-up="isMdUp"
      :start-resize="startResize" :creating-board="creatingBoard"
      :select-play-user="selectPlayUser" :toggle-board="toggleBoard" :on-scene-combat-started="onSceneCombatStarted"
      :create-quick-battle="createQuickBattle" :handle-select-scene="handleSelectScene"
      :handle-import-scene="handleImportScene" :handle-delete-scene="handleDeleteScene"
      :handle-move-token="handleMoveToken" :handle-update-token="handleUpdateToken"
      :handle-add-wall="handleAddWall" :handle-add-light="handleAddLight"
      :handle-update-scene="handleUpdateScene" :handle-add-token="handleAddToken"
      :handle-delete-token="handleDeleteToken" :handle-add-encounter="handleAddEncounter"
      :set-turn="setTurn" :copy-seat-link="copySeatLink" :set-player-away="setPlayerAway"
      :set-player-control="setPlayerControl" :kick-player="kickPlayer" :run-gm-action="runGmAction"
      :clear-live-narration="clearLiveNarration"
      :handle-rollback-round="handleRollbackRound" :handle-force-advance="handleForceAdvance"
      :handle-end-combat="handleEndCombat" :handle-luck-decision="handleLuckDecision"
      :handle-speak="handleSpeak" :submit-action="submitAction" :submit-combat-message="submitCombatMessage"
      :toggle-combat-split="toggleCombatSplit" :open-combat-fullscreen="openCombatFullscreen"
      :toggle-combat-fullscreen="toggleCombatFullscreen" :close-combat-stage="closeCombatStage"
      :submit-ruleset-intent="submitRulesetIntent" :resolve-combat-decision="resolveCombatDecision"
      :toggle-delegate="toggleDelegate"
      @refresh="loadGame()" @load-older-log="loadOlderLog()" @open-edit-char="editingPlayer = $event" @open-dossier="dossierPlayer = $event"
      @open-recap="recapModalOpen = true" @open-invite="inviteModalOpen = true"
      @open-workbench="deepWorkbenchTab = 'economy'; deepWorkbenchOpen = true"
      @open-payment="openPaymentModal()"
      @open-payment-quote="openPaymentFromQuote"
      @open-finale="deepWorkbenchTab = 'runStory'; deepWorkbenchOpen = true"
      @open-preferences="prefsModalOpen = true"
      @open-room-password="roomPasswordMode = 'manage'; roomPasswordOpen = true"
      @open-lorebook-select="lorebookSelectOpen = true" @open-storyboard="storyboardModalOpen = true"
      @open-manual-rolls="manualRollsOpen = true" @open-story-portraits="storyPortraitsOpen = true"
      @open-scene-image="sceneImageModalOpen = true" @open-combat="rulesetDrawerOpen = true"
      @open-adventure="deepWorkbenchTab = 'adventure'; deepWorkbenchOpen = true"
      @free-roll="rollModalOpen = true" @ask-gm="askGmModalOpen = true"
      @open-director="directorModalOpen = true" @open-ruleset="rulesetDrawerOpen = true"
      @exit-stage="stageOpen = false" @toggle-voice="toggleAutoSpeak" @open-portraits="portraitStudioOpen = true"
    />
    <PlayPluggableOverlays
      v-model:phone-open="phoneOpen" v-model:portrait-studio-open="portraitStudioOpen" v-model:phone-unread="phoneUnread"
      :game-key="gameKey" :actor-uid="authenticatedActorId || activeUserId" :players="players" :npcs="npcs" :language="game?.language || ''" :scene-name="game?.scene || game?.world_name || ''" :is-gm="isGm"
      @open-stage="stageOpen = true" @meet-action="submitAction($event)" @speak="handleSpeak" @refresh="loadGame()"
    />

    <PlayModalsHost
      v-model:roll-open="rollModalOpen" v-model:ask-gm-open="askGmModalOpen"
      v-model:director-open="directorModalOpen" v-model:recap-open="recapModalOpen"
      v-model:invite-open="inviteModalOpen" v-model:prefs-open="prefsModalOpen"
      v-model:room-password-open="roomPasswordOpen" v-model:lorebook-select-open="lorebookSelectOpen"
      v-model:storyboard-open="storyboardModalOpen" v-model:manual-rolls-open="manualRollsOpen"
      v-model:story-portraits-open="storyPortraitsOpen" v-model:scene-image-open="sceneImageModalOpen"
      v-model:editing-player="editingPlayer" v-model:dossier-player="dossierPlayer"
      v-model:ruleset-drawer-open="rulesetDrawerOpen" v-model:deep-workbench-open="deepWorkbenchOpen"
      v-model:payment-modal-open="paymentModalOpen"
      :game-key="gameKey" :game="game" :rule-attrs="ruleAttrs" :game-log="gameLog"
      :players="players" :active-user-id="activeUserId" :authenticated-actor-id="authenticatedActorId" :is-gm="isGm" :readonly="viewerReadonly"
      :round-number="activeRoundNumber"
      :room-password-mode="roomPasswordMode" :scene-backdrop-url="playBackdropUrl"
      :gm-title="gmTitle" :deep-workbench-tab="deepWorkbenchTab"
      :currency-system="currencySystem" :currency-fallback-label="currencyFallbackLabel"
      :latest-round="activeRoundNumber" :payment-modal-config="paymentModalConfig"
      :apply-gameplay-payload="applyGameplayPayload"
      @refresh="loadGame()"
      @password-verified="loadGame().then(() => reconnectNow())"
      @open-fullscreen="boardOpen = false; openCombatFullscreen()"
    />
    <JoinFriendModal v-model:open="peerRepairModalOpen" @close="peerRepairModalOpen = false" />
  </div>
</template>
