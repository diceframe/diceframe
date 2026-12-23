<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Compass, MessageSquare, Sliders, User, Users, X } from 'lucide-vue-next'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import PlayAuxModals from './PlayAuxModals.vue'
import PlayChronicle from './PlayChronicle.vue'
import PlayCombatSplitPane from './PlayCombatSplitPane.vue'
import PlayComposer, { type ActionSubmitResult } from './PlayComposer.vue'
import PlayEmptyState from './PlayEmptyState.vue'
import PlayHeaderBar from './PlayHeaderBar.vue'
import PlayOppositePartyDock from './PlayOppositePartyDock.vue'
import PlayPendingBanner from './PlayPendingBanner.vue'
import PlaySidebar from './PlaySidebar.vue'
import PlayToolsModals from './PlayToolsModals.vue'
import TacticalBoardPanel from './TacticalBoardPanel.vue'
import RulesetPlayDrawer from '@/features/rulesets/RulesetPlayDrawer.vue'
import PlayCombatLiveBar from '@/features/rulesets/PlayCombatLiveBar.vue'
import SceneCard from '@/features/rulesets/SceneCard.vue'
import { resolveRulesetUi } from '@/features/rulesets/uiRegistry'
import PlayDeepPanelsModal from '@/features/play-panels/PlayDeepPanelsModal.vue'
import { playDeepApi, type JsonRecord } from '@/features/rulesets/api'
import { catalogApi, gamesApi } from '@/api/endpoints'
import { ApiError, errorMessage, getCurrentGameKey, hasAccessToken, peekApiCache, setCurrentGameKey } from '@/api/client'
import { activePeerGameClient } from '@/peer/game/bridge'
import type { CheckResult, GameDetail, LogEntry, PlayerSeat, PrivateMessage, RuleSummary } from '@/api/types'
import { useGameAudio, useGameStream, useSidebarResize, useTacticalSceneState } from '@/composables'
import type { GameRefreshScope } from '@/composables/gameSse'
import { useAppLocale } from '@/lib/i18n'
import { getSavedPlayUserId, resolveRuleTitleById, setSavedPlayUserId } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'
import { sampleGestureEntropy, setGestureTrackingActive } from '@/lib/gestureEntropy'
import { useToastStore } from '@/stores/useToastStore'
import {
  applySectionOutcome,
  extractPendingAdventureChoice,
  extractPlayerSkills,
  isOptimisticActionSubmitted,
  isRoomPasswordError,
  loadGroupedRoundImages,
  loadSceneBackdropUrl,
  logSnapshotFingerprint,
  resolveActiveSeatUid,
  settleSection,
  type InlineAdventureChoice,
} from './playAdventureHelpers'
import { usePlayBackdrop } from './usePlayBackdrop'
import { usePlayRulesetGameplay } from './usePlayRulesetGameplay'
import { usePlayMobileDrawerA11y } from './usePlayMobileDrawerA11y'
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
const activeUserId = ref('')
const npcs = ref<Array<Record<string, unknown>>>([])
const ruleAttrs = ref<Array<Record<string, unknown>>>([])
const gameLog = ref<LogEntry[]>([])
const checkReveals = ref<Record<string, unknown>>({})
const logDiceRevealMode = ref('')
const privateMessages = ref<PrivateMessage[]>([])
const sceneBackdropUrl = ref('')
const { playBackdropUrl } = usePlayBackdrop(game, sceneBackdropUrl)
const loading = ref(false)
const loadError = ref('')
const submitting = ref(false)
const optimisticAction = ref<{ user_id: string; character_name: string; text: string } | null>(null)
const chronicleRef = ref<{ scrollToRound?: (r: number) => void } | null>(null)
const mobileDrawerOpen = ref(false)

// P0-11: Accurate viewer identity & permission gating
const isPreview = ref(false)
const delegate = ref(route.query.delegate === '1')
const isPlayerRoute = computed(() => Boolean(route.query.user || route.query.share))
const viewerQuery = computed(() => ({
  user: route.query.user ? String(route.query.user) : undefined,
  share: route.query.share ? String(route.query.share) : undefined,
  delegate: delegate.value || undefined,
}))
const tableTalkVersion = ref(0); const unreadTableTalk = ref(0)
const isGm = computed(() => {
  if (!game.value || isPreview.value) return false
  const qUser = String(route.query.user || '')
  if (qUser) return Boolean(game.value.gm_uid && game.value.gm_uid === qUser)
  if (route.query.share) return false
  if (hasAccessToken()) return true
  return !isPlayerRoute.value && (!game.value.gm_uid || activeUserId.value === game.value.gm_uid)
})
const viewerReadonly = computed(() => isPreview.value && !delegate.value)

// P1-12: Responsive md+ check so dockWidth only applies on md+
const isMdUp = ref(typeof window !== 'undefined' ? window.matchMedia('(min-width: 768px)').matches : true)
let mdQuery: MediaQueryList | null = null
const onMdChange = (ev: MediaQueryListEvent) => { isMdUp.value = ev.matches }
const { drawerEl: mobileDrawerEl, dialogAttrs: mobileDrawerDialogAttrs } = usePlayMobileDrawerA11y(mobileDrawerOpen, isMdUp, () => t('playRailAriaLabel'))

// Dock, Cinema (persisted), & Mobile Board/Chat Switcher
const dockSide = ref<'left' | 'right'>('left')
const { width: dockWidth, startResize } = useSidebarResize({ side: dockSide, initialWidth: 316, minWidth: 250, maxWidth: 460 })
const sidebarOpen = ref(true)
const activeTab = ref<'character' | 'party' | 'scene' | 'gm'>('character')
const partySplitOpposite = ref(false)
const cinemaMode = ref(false)
try { cinemaMode.value = localStorage.getItem(CINEMA_STORAGE_KEY) === '1' } catch { /* ignore */ }
watch(cinemaMode, (val) => {
  try { localStorage.setItem(CINEMA_STORAGE_KEY, val ? '1' : '0') } catch { /* ignore */ }
})
const boardOpen = ref(false)
const mobileStageTab = ref<'board' | 'chat'>('board')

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
const deepWorkbenchTab = ref<'economy' | 'adventure' | 'runStory' | 'recovery' | 'media' | 'room'>('economy')
const adventureChoice = ref<InlineAdventureChoice | null>(null)
const {
  gameplayRes, rulesetGameplay, combatSplitActive, combatFullscreen, openCombatFullscreen,
  toggleCombatFullscreen, closeCombatStage, rulesetBusy, hasAuthoritativeCombat,
  combatActive, combatStateVersion, rulesetRuntimeId, combatActors, pendingDecisions, openScene,
  encounterPending, loadGameplay, applyGameplayPayload, submitRulesetIntent, submitCombatMessage, resolveCombatDecision,
} = usePlayRulesetGameplay(gameKey, () => loadGame())
const directorProposal = computed<JsonRecord | null>(() => {
  const raw = (game.value as unknown as JsonRecord | null)?.director_proposal || rulesetGameplay.value?.director_proposal
  return raw && typeof raw === 'object' ? (raw as JsonRecord) : null
})
const showNoticeSceneCard = computed(() => Boolean(openScene.value && !combatActive.value && !(sidebarOpen.value && activeTab.value === 'scene')))
const roundImages = ref<Record<number, string[]>>({})
const editingPlayer = ref<PlayerSeat | null>(null); const dossierPlayer = ref<PlayerSeat | null>(null)
let loadEpoch = 0
const domainSeq = { detail: 0, players: 0, log: 0, private: 0 }

const { speakingKey, autoSpeak, toggleAutoSpeak, speak: handleSpeak, stopAudio } = useGameAudio(gameKey, gameLog)
const {
  scenesList, activeScene, creatingBoard, loadTacticalScene, createQuickBattle,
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

const { copySeatLink, setPlayerAway, setPlayerControl, kickPlayer } = usePlaySeatOps(gameKey, () => loadGame())

const navTabs = computed(() => {
  const base = [
    { id: 'character' as const, label: t('character'), icon: User },
    { id: 'party' as const, label: t('party'), icon: Users },
    { id: 'scene' as const, label: t('scene'), icon: Compass },
  ]
  return isGm.value ? [...base, { id: 'gm' as const, label: t('gmWorkbenchTab'), icon: Sliders }] : base
})

watch(isGm, (gm) => {
  if (!gm && activeTab.value === 'gm') activeTab.value = 'character'
})

const gmTitle = computed(() => game.value?.gm_title || 'GM')
const ruleDisplayName = computed(() => resolveRuleTitleById(game.value?.rule_id, rulesList.value, locale.value, game.value?.rule_name))
const activePlayerSkills = computed(() => extractPlayerSkills(players.value, activeUserId.value))
const decisionBanner = computed(() => resolveRulesetUi(rulesetRuntimeId.value, String(game.value?.rule_id || ''))?.decisionBanner || null)

function selectPlayUser(uid: string) {
  activeUserId.value = uid
  setSavedPlayUserId(gameKey.value, uid)
}

function toggleDelegate() {
  delegate.value = !delegate.value
  void router.replace({ query: { ...route.query, delegate: delegate.value ? '1' : undefined } })
}

watch(() => route.query.delegate, (val) => {
  delegate.value = val === '1' || val === 'true'
})

function resetGameScopedState() {
  closeStream(); clearLiveNarration(); stopAudio()
  game.value = null; players.value = []; activeUserId.value = ''; npcs.value = []; ruleAttrs.value = []
  gameLog.value = []; checkReveals.value = {}; logDiceRevealMode.value = ''; privateMessages.value = []
  sceneBackdropUrl.value = ''; roundImages.value = {}; optimisticAction.value = null; adventureChoice.value = null
  loadError.value = ''; boardOpen.value = false; loading.value = true
}

async function loadGame(scope?: GameRefreshScope[]) {
  if (!gameKey.value) {
    game.value = null; players.value = []; npcs.value = []; ruleAttrs.value = []; gameLog.value = []; privateMessages.value = []
    loading.value = false
    return
  }
  const full = !scope || scope.length === 0
  const want = (s: GameRefreshScope) => full || scope.includes(s)
  if (want('tableTalk')) { tableTalkVersion.value += 1; if (!full && !(activeTab.value === 'party' && (sidebarOpen.value || mobileDrawerOpen.value))) unreadTableTalk.value += 1 }
  const epoch = full ? ++loadEpoch : loadEpoch
  const dSeq = want('detail') ? ++domainSeq.detail : 0
  const pSeq = want('players') ? ++domainSeq.players : 0
  const lSeq = want('log') ? ++domainSeq.log : 0
  const prSeq = want('private') ? ++domainSeq.private : 0
  const targetKey = gameKey.value
  setCurrentGameKey(targetKey)
  if (full && !game.value) {
    loading.value = true
    loadError.value = ''
  }
  try {
    const [d, charsOutcome, logOutcome, privateOutcome, rulesOutcome, contextOutcome] = await Promise.all([
      want('detail') ? gamesApi.detail(targetKey) : Promise.resolve(null),
      want('players') ? settleSection(gamesApi.characters(targetKey)) : Promise.resolve(null),
      want('log') ? settleSection(gamesApi.log(targetKey)) : Promise.resolve(null),
      want('private') ? settleSection(gamesApi.privateLog(targetKey)) : Promise.resolve(null),
      full && !rulesList.value.length ? settleSection(catalogApi.rules()) : Promise.resolve(null),
      full ? settleSection(gamesApi.playerContext(targetKey, viewerQuery.value)) : Promise.resolve(null),
    ])
    if (targetKey !== gameKey.value) return
    if (full && epoch !== loadEpoch) return
    const sectionErrors: unknown[] = []
    applySectionOutcome(rulesOutcome, (rls) => { rulesList.value = rls.rules || [] }, sectionErrors)
    applySectionOutcome(contextOutcome, (pctx) => {
      isPreview.value = Boolean(pctx.preview)
      if (pctx.delegate) delegate.value = true
    }, sectionErrors)
    if (d && dSeq === domainSeq.detail) {
      game.value = d
      if (isOptimisticActionSubmitted(d, optimisticAction.value)) optimisticAction.value = null
      const backdropSeq = dSeq
      loadSceneBackdropUrl(targetKey, d, (url) => {
        if (targetKey === gameKey.value && backdropSeq === domainSeq.detail) sceneBackdropUrl.value = url
      })
    }
    if (pSeq === domainSeq.players) applySectionOutcome(charsOutcome, (chars) => {
      players.value = chars.players || []
      npcs.value = chars.npcs || []
      if (Array.isArray(chars.rule_attrs)) ruleAttrs.value = chars.rule_attrs
      const resolvedUid = resolveActiveSeatUid(players.value, [String(route.query.user || ''), getSavedPlayUserId(targetKey), activeUserId.value])
      if (resolvedUid) { activeUserId.value = resolvedUid; setSavedPlayUserId(targetKey, resolvedUid) }
    }, sectionErrors)
    if (lSeq === domainSeq.log) applySectionOutcome(logOutcome, (lg) => {
      const nextLog = lg.log || []
      const logChanged = logSnapshotFingerprint(nextLog) !== logSnapshotFingerprint(gameLog.value)
      gameLog.value = nextLog
      checkReveals.value = lg.check_reveals || {}
      logDiceRevealMode.value = String(lg.dice_reveal_mode || '')
      const activelyJudging = submitting.value || game.value?.state === 'active_judgment'
      if (logChanged || !activelyJudging) {
        clearLiveNarration()
        if (logChanged) optimisticAction.value = null
      }
    }, sectionErrors)
    if (prSeq === domainSeq.private) applySectionOutcome(privateOutcome, (pl) => {
      privateMessages.value = pl.messages || pl.private_log || pl.entries || []
    }, sectionErrors)
    if (full && sectionErrors.length) {
      if (sectionErrors.some(isRoomPasswordError)) { roomPasswordMode.value = 'verify'; roomPasswordOpen.value = true }
      else toast.error(errorMessage(sectionErrors[0]))
    }
    if (want('gameplay')) void loadGameplay(targetKey)
    if (full) {
      void loadGroupedRoundImages(targetKey, () => epoch === loadEpoch).then((grouped) => { if (grouped) roundImages.value = grouped })
      if (!route.query.user && !route.query.share && !activePeerGameClient()) void playDeepApi.claimGm(targetKey).catch(() => {})
      void playDeepApi.adventure(targetKey)
        .then((res) => { if (epoch === loadEpoch) adventureChoice.value = extractPendingAdventureChoice(res) })
        .catch(() => { /* preserve the last known inline adventure choice */ })
    }
  } catch (err) {
    if (epoch !== loadEpoch || targetKey !== gameKey.value) return
    if (isRoomPasswordError(err)) { roomPasswordMode.value = 'verify'; roomPasswordOpen.value = true }
    if (full) { loadError.value = errorMessage(err); game.value = null }
    else toast.error(errorMessage(err))
  } finally {
    if (full && epoch === loadEpoch) loading.value = false
  }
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

async function submitAction(text: string, selectedSkill?: string): Promise<ActionSubmitResult> {
  if (!gameKey.value) return { ok: false, message: t('requestFailed') }
  const curPlayer = players.value.find(p => p.user_id === activeUserId.value) || players.value[0]
  clearLiveNarration()
  optimisticAction.value = { user_id: activeUserId.value || curPlayer?.user_id || '', character_name: String(curPlayer?.character_name || curPlayer?.name || t('player')), text }
  submitting.value = true
  try {
    const ent = sampleGestureEntropy()
    await gamesApi.submitAction(gameKey.value, {
      action: text,
      text,
      ...(activeUserId.value ? { user_id: activeUserId.value } : {}),
      ...(selectedSkill ? { selected_skill: selectedSkill } : {}),
      ...(ent ? { entropy: ent.entropy, entropy_source: ent.entropySource } : {}),
    }, viewerQuery.value)
    await loadGame(['detail', 'players', 'log'])
    return { ok: true }
  } catch (err) {
    optimisticAction.value = null
    const msg = errorMessage(err)
    toast.error(msg)
    return { ok: false, code: err instanceof ApiError ? err.code : undefined, message: msg }
  } finally {
    submitting.value = false
  }
}

async function runGmAction(fn: () => Promise<unknown>, successKey?: string) {
  if (!gameKey.value) return
  submitting.value = true
  try {
    await fn()
    await loadGame()
    if (successKey) toast.success(t(successKey))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function handleRollbackRound() {
  if (!isGm.value || !gameKey.value) return
  const ok = await toast.confirm({ title: t('rollbackRound'), content: t('rollbackRound'), confirmText: t('confirm'), danger: true })
  if (!ok) return
  await runGmAction(() => gamesApi.rollback(gameKey.value))
}

async function handleForceAdvance() {
  if (!isGm.value || !gameKey.value) return
  await runGmAction(() => gamesApi.advance(gameKey.value, true))
}

async function handleEndCombat() {
  if (!isGm.value || rulesetBusy.value) return
  const ok = await toast.confirm({ title: t('combatEndBattle'), content: t('combatEndBattle'), confirmText: t('confirm'), danger: true })
  if (ok) await submitRulesetIntent({ type: 'combat.end' })
}

async function handleLuckDecision(check: CheckResult, spend: boolean) {
  if (!gameKey.value || !check.check_id) return
  await runGmAction(() => gamesApi.checkLuck(gameKey.value, String(check.check_id), spend))
}

watch(gameKey, (nextKey, prevKey) => {
  if (nextKey !== prevKey) resetGameScopedState()
  void loadGame().then(() => { if (game.value) void connectStream() })
})
onMounted(() => {
  setGestureTrackingActive(true)
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    mdQuery = window.matchMedia('(min-width: 768px)')
    isMdUp.value = mdQuery.matches
    mdQuery.addEventListener?.('change', onMdChange)
  }
  void loadGame().then(() => {
    if (game.value) {
      void connectStream()
      void loadTacticalScene()
    }
  })
})
onBeforeUnmount(() => {
  setGestureTrackingActive(false)
  mdQuery?.removeEventListener?.('change', onMdChange)
})
</script>

<template>
  <div class="relative h-[100dvh] w-full flex flex-col overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
    <!-- Atmospheric Scene Backdrop -->
    <div class="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      <div class="absolute inset-0 bg-cover bg-center scale-[1.03]" :class="mode === 'dark' ? 'opacity-[0.30]' : 'opacity-[0.20]'" :style="{ backgroundImage: `url('${playBackdropUrl}')` }" />
      <div
        class="absolute inset-0"
        :style="mode === 'dark'
          ? 'background: radial-gradient(ellipse 75% 45% at 50% 0%, var(--accent-glow), transparent 60%), linear-gradient(180deg, rgba(8,11,19,0.40) 0%, rgba(8,11,19,0.74) 52%, rgba(8,11,19,0.88) 100%);'
          : 'background: linear-gradient(180deg, rgba(243,241,235,0.46) 0%, rgba(243,241,235,0.78) 100%);'"
      />
    </div>

    <PlayHeaderBar
      :game="game" :game-key="gameKey" :players="players"
      :rule-display-name="ruleDisplayName" :scene-backdrop-url="playBackdropUrl"
      :mode="mode"
      :board-open="boardOpen"
      :cinema-mode="cinemaMode"
      :dock-side="dockSide"
      :is-gm="isGm"
      :access-closed="accessClosed"
      :sse-disconnected="sseDisconnected"
      :speaking-key="speakingKey"
      :auto-speak="autoSpeak"
      :unread-table-talk="unreadTableTalk"
      @back="router.push('/overview')"
      @toggle-board="toggleBoard"
      @toggle-cinema="cinemaMode = !cinemaMode"
      @toggle-dock="dockSide = dockSide === 'left' ? 'right' : 'left'"
      @toggle-theme="toggleThemeMode" @toggle-auto-speak="toggleAutoSpeak" @stop-audio="stopAudio"
      @open-table-talk="cinemaMode = false; activeTab = 'party'; sidebarOpen = true; mobileDrawerOpen = true; unreadTableTalk = 0"
      @reconnect="reconnectNow" @force-advance="handleForceAdvance"
    />

    <!-- Empty / Error Recovery State -->
    <PlayEmptyState v-if="!gameKey || (!loading && !game)" :game-key="gameKey" :load-error="loadError" :show-eyebrow="showEyebrow" @back="router.push('/overview')" @retry="loadGame()" />
    <DfLoadingState v-else-if="!game" :loading="loading" :loaded="false" :error="loadError" variant="play" @retry="loadGame()" />

    <!-- Main Play Workspace Body -->
    <div v-else class="relative z-10 flex-1 min-h-0 flex overflow-hidden" :class="dockSide === 'right' ? 'flex-row-reverse' : 'flex-row'">
      <template v-if="!cinemaMode">
        <nav data-guide-target="play-rail" class="w-14 shrink-0 border-x border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl flex flex-col items-center py-2.5 gap-1.5 select-none">
          <button
            v-for="tab in navTabs"
            :key="tab.id"
            type="button"
            :title="tab.label"
            class="relative w-12 py-1.5 px-0.5 rounded-xl flex flex-col items-center justify-center gap-0.5 transition-colors cursor-pointer border"
            :class="sidebarOpen && activeTab === tab.id
              ? 'bg-[var(--bg-active)] border-[var(--accent-border)] text-[var(--accent-strong)]'
              : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]'"
            @click="if (sidebarOpen && activeTab === tab.id) { sidebarOpen = false; mobileDrawerOpen = false } else { activeTab = tab.id; sidebarOpen = true; mobileDrawerOpen = true; if (tab.id === 'party') unreadTableTalk = 0 }"
          >
            <span v-if="tab.id === 'party' && unreadTableTalk > 0" class="absolute top-1 right-1.5 h-2 w-2 rounded-full bg-[var(--danger)]" />
            <component :is="tab.icon" class="h-[17px] w-[17px]" />
            <span class="text-[9.5px] leading-none truncate max-w-[44px]">{{ tab.label }}</span>
          </button>
        </nav>

        <div v-if="mobileDrawerOpen && game" class="md:hidden fixed inset-0 z-30 bg-[var(--bg-canvas)]/70 backdrop-blur-[2px]" @click="mobileDrawerOpen = false" />
        <aside
          v-if="(sidebarOpen || mobileDrawerOpen) && game" ref="mobileDrawerEl" v-bind="mobileDrawerDialogAttrs"
          class="min-h-0 flex-col bg-[var(--glass-bg)] backdrop-blur-xl border-[var(--border-subtle)]"
          :class="[
            mobileDrawerOpen ? 'fixed inset-y-0 left-0 z-40 flex w-[84vw] max-w-[340px] bg-[var(--bg-surface-1)] border-r shadow-2xl md:static md:z-auto md:w-auto md:max-w-none md:shadow-none md:bg-[var(--glass-bg)]' : 'hidden md:flex',
            sidebarOpen ? 'md:flex' : 'md:hidden',
            dockSide === 'left' ? 'md:border-r' : 'md:border-l',
          ]"
          :style="isMdUp && sidebarOpen ? { width: `${dockWidth}px` } : undefined"
        >
          <div class="md:hidden h-11 px-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between shrink-0">
            <strong class="text-xs font-bold text-[var(--accent-strong)] truncate">{{ game.world_name || gameKey }}</strong>
            <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)]" :aria-label="t('close')" @click="mobileDrawerOpen = false">
              <X class="h-4 w-4" />
            </button>
          </div>
          <PlaySidebar
            :game="game"
            :players="players"
            :npcs="npcs"
            :rule-attrs="ruleAttrs"
            :private-messages="privateMessages"
            :scenes="scenesList"
            :active-scene-id="activeScene?.canonical_id"
            :scene-backdrop-url="playBackdropUrl"
            :active-user-id="activeUserId"
            :viewer-query="viewerQuery"
            :game-key="gameKey"
            :active-tab="activeTab"
            :party-split-opposite="partySplitOpposite"
            :is-gm="isGm"
            :readonly="viewerReadonly"
            :busy="submitting"
            :table-talk-version="tableTalkVersion"
            :open-scene="openScene"
            :combat-active="combatActive"
            :combat-state-version="combatStateVersion"
            :encounter-pending="encounterPending"
            @scene-combat-started="onSceneCombatStarted"
            @open-board="mobileDrawerOpen = false; toggleBoard()"
            @select-scene="mobileDrawerOpen = false; boardOpen = true; handleSelectScene($event)"
            @select-user="selectPlayUser"
            @open-map-page="router.push({ name: 'map', query: { game: gameKey, ...(route.query.share ? { share: String(route.query.share) } : {}), ...(route.query.user ? { user: String(route.query.user) } : {}), ...(route.query.delegate ? { delegate: String(route.query.delegate) } : {}) } })"
            @traveled="loadGame()"
            @open-edit-char="mobileDrawerOpen = false; editingPlayer = $event"
            @open-dossier="mobileDrawerOpen = false; dossierPlayer = $event"
            @toggle-party-split="partySplitOpposite = !partySplitOpposite"
            @toggle-pause="runGmAction(() => game?.state === 'paused' ? gamesApi.resume(gameKey) : gamesApi.pause(gameKey))"
            @advance-round="runGmAction(() => gamesApi.advance(gameKey))"
            @force-advance="handleForceAdvance"
            @rollback-round="handleRollbackRound"
            @open-recap="mobileDrawerOpen = false; recapModalOpen = true"
            @open-invite="mobileDrawerOpen = false; inviteModalOpen = true"
            @open-workbench="mobileDrawerOpen = false; deepWorkbenchTab = 'economy'; deepWorkbenchOpen = true"
            @open-preferences="mobileDrawerOpen = false; prefsModalOpen = true"
            @open-room-password="mobileDrawerOpen = false; roomPasswordMode = 'manage'; roomPasswordOpen = true"
            @open-lorebook-select="mobileDrawerOpen = false; lorebookSelectOpen = true"
            @open-storyboard="mobileDrawerOpen = false; storyboardModalOpen = true"
            @open-manual-rolls="mobileDrawerOpen = false; manualRollsOpen = true"
            @open-story-portraits="mobileDrawerOpen = false; storyPortraitsOpen = true"
            @generate-scene-art="runGmAction(() => gamesApi.generateSceneImage(gameKey, String(game?.scene || game?.world_name || '')), 'generateSceneArt')"
            @open-scene-image="mobileDrawerOpen = false; sceneImageModalOpen = true"
            @open-memory="router.push({ name: 'memory', query: { game: gameKey } })"
            @open-lorebook="router.push({ name: 'lorebook', query: { game: gameKey } })"
            @open-characters="router.push({ name: 'characters', query: { game: gameKey } })"
            @jump-round="mobileDrawerOpen = false; chronicleRef?.scrollToRound?.($event)"
            @add-pin="(txt, rn) => runGmAction(() => gamesApi.pinMemory(gameKey, txt, rn), 'pinned')"
            @delete-pin="(pid) => runGmAction(() => gamesApi.deletePin(gameKey, pid))"
            @copy-seat-link="copySeatLink"
            @set-player-away="setPlayerAway"
            @set-player-control="setPlayerControl"
            @kick-player="kickPlayer"
            @refresh="loadGame()"
          />
        </aside>

        <div v-if="sidebarOpen" class="hidden md:block w-1 shrink-0 cursor-col-resize hover:bg-[var(--accent)]/50 transition-colors" @pointerdown="startResize" />
      </template>

      <!-- Center Stage -->
      <div class="flex-1 min-w-0 min-h-0 flex flex-col">
        <!-- Sticky Pending Authoritative Combat Decisions (P0-19) -->
        <div v-if="decisionBanner && pendingDecisions.length && !combatSplitActive" class="shrink-0 px-3 md:px-5 pt-2 space-y-2 z-20">
          <div class="mx-auto w-full max-w-[840px] space-y-2">
            <component :is="decisionBanner" v-for="(dec, idx) in pendingDecisions" :key="String(dec.decision_id || dec.id || idx)"
              :decision="dec"
              :actors="combatActors"
              :busy="rulesetBusy"
              sticky
              @decide="(opt: string, extra?: JsonRecord) => resolveCombatDecision(dec, opt, extra)"
            />
          </div>
        </div>

        <!-- Mobile (<lg) Chat / Tactical Board Switcher when Board is Open (P1-12) -->
        <div v-if="boardOpen" class="lg:hidden shrink-0 px-3 py-1.5 border-b border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] flex items-center gap-1.5">
          <button
            type="button"
            class="flex-1 h-8 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer"
            :class="mobileStageTab === 'board' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'text-[var(--text-muted)]'"
            @click="mobileStageTab = 'board'"
          >
            <Compass class="h-3.5 w-3.5" />
            <span>{{ t('tacticalBoard') }}</span>
          </button>
          <button
            type="button"
            class="flex-1 h-8 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer"
            :class="mobileStageTab === 'chat' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'text-[var(--text-muted)]'"
            @click="mobileStageTab = 'chat'"
          >
            <MessageSquare class="h-3.5 w-3.5" />
            <span>{{ t('navPlay') }}</span>
          </button>
        </div>

        <div class="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
          <PlayCombatSplitPane
            v-if="combatSplitActive && combatActive"
            :game-key="gameKey"
            :rule-id="String(game?.rule_id || '')"
            :ruleset-id="rulesetRuntimeId"
            :actor-id="activeUserId"
            :is-gm="isGm"
            :gameplay-res="gameplayRes"
            :busy="rulesetBusy"
            :fullscreen="combatFullscreen"
            @close="closeCombatStage"
            @toggle-fullscreen="boardOpen = false; toggleCombatFullscreen()"
            @submit="submitRulesetIntent"
            @decide="resolveCombatDecision"
          />

          <div v-else-if="boardOpen" class="flex-1 min-w-0 min-h-0 p-2 sm:p-3" :class="mobileStageTab === 'board' ? 'flex flex-col' : 'hidden lg:flex lg:flex-col'">
            <TacticalBoardPanel
              :scene="activeScene"
              :scenes="scenesList"
              :game-key="gameKey"
              :rule-id="String(game?.rule_id || '')"
              :scene-name="String(game?.scene || game?.world_name || '')"
              :creating="creatingBoard" :is-gm="isGm" :show-manual-turn="!hasAuthoritativeCombat" :show-encounter-cr="hasAuthoritativeCombat" :active-user-id="activeUserId"
              @quick-battle="createQuickBattle"
              @select-scene="handleSelectScene"
              @import-scene="handleImportScene"
              @delete-scene="handleDeleteScene"
              @move-token="handleMoveToken"
              @update-token="handleUpdateToken"
              @add-token="handleAddToken"
              @delete-token="handleDeleteToken"
              @add-wall="handleAddWall"
              @add-light="handleAddLight"
              @update-scene="handleUpdateScene"
              @add-encounter="handleAddEncounter" @set-turn="setTurn"
              @close="boardOpen = false"
            />
          </div>

          <div
            class="min-h-0 flex flex-col"
            :class="boardOpen
              ? (mobileStageTab === 'chat' ? 'flex-1 lg:flex-none lg:w-[clamp(330px,34%,430px)] lg:shrink-0 lg:border-l lg:border-[var(--border-subtle)]' : 'hidden lg:flex w-[clamp(330px,34%,430px)] shrink-0 border-l border-[var(--border-subtle)]')
              : (combatSplitActive && combatActive ? 'flex-1 lg:flex-none lg:w-[clamp(340px,36%,450px)] lg:shrink-0' : 'flex-1 min-w-0')"
          >
            <PlayChronicle
              ref="chronicleRef"
              :game-key="gameKey"
              :game="game"
              :log="gameLog"
              :players="players"
              :npcs="npcs"
              :rule-id="String(game?.rule_id || '')"
              :actor-id="activeUserId"
              :is-gm="isGm"
              :push-quick-confirm="game?.push_quick_confirm !== false"
              :readonly="viewerReadonly"
              :optimistic-action="optimisticAction"
              :submitted-actions="game?.multiplayer?.submitted_actions || []"
              :gm-title="gmTitle"
              :compact="boardOpen || (combatSplitActive && combatActive)"
              :busy="submitting"
              :speaking-key="speakingKey"
              :dice-reveal-mode="logDiceRevealMode || String((game as unknown as Record<string, unknown>)?.dice_reveal_mode || '')"
              :check-reveals="checkReveals"
              :manual-rolls="(game?.manual_rolls || []) as Array<Record<string, unknown>>"
              :live-narration="liveNarration" :live-story="liveStory" :stream-reset-reason="streamResetReason"
              :round-images="roundImages"
              :adventure-choices="adventureChoice"
              :director-proposal="directorProposal"
              @reroll="(r, g, tOff) => runGmAction(() => gamesApi.rerollRound(gameKey, r, g || '', tOff || 0))"
              @select-swipe="(r, idx) => runGmAction(() => gamesApi.selectSwipe(gameKey, r, idx))"
              @continue="(r) => runGmAction(() => gamesApi.continueStory(gameKey, r))"
              @edit="(r, txt) => runGmAction(() => gamesApi.editNarration(gameKey, r, txt), 'saved')"
              @pin="(txt, r) => runGmAction(() => gamesApi.pinMemory(gameKey, txt, r), 'pinned')"
              @fact="(txt, r) => runGmAction(() => gamesApi.addFact(gameKey, txt, r), 'factRecorded')"
              @speak="handleSpeak"
              @reveal-check="(cid) => runGmAction(() => playDeepApi.revealCheck(gameKey, cid))"
              @luck-decision="handleLuckDecision"
              @refresh="loadGame()"
              @open-combat="rulesetDrawerOpen = true"
              @open-adventure="deepWorkbenchTab = 'adventure'; deepWorkbenchOpen = true"
            />
          </div>
        </div>

        <div v-if="showNoticeSceneCard && openScene" class="shrink-0 px-4 md:px-6 pt-2">
          <div class="mx-auto w-full max-w-[840px]">
            <SceneCard
              :game-key="gameKey" :scene="openScene" :is-gm="isGm" :players="players"
              :run-id="game?.run_id || ''" :state-version="combatStateVersion" :encounter-pending="encounterPending"
              @started="onSceneCombatStarted" @requested="loadGame()" @resumed="loadGame()" @revoked="loadGame()" @replaced="loadGame()"
            />
          </div>
        </div>

        <PlayCombatLiveBar
          :gameplay="rulesetGameplay" :active-user-id="activeUserId" :split-active="combatSplitActive" :is-gm="isGm" :busy="rulesetBusy"
          @open-combat="rulesetDrawerOpen = true" @toggle-split="toggleCombatSplit"
          @open-fullscreen="boardOpen = false; openCombatFullscreen()" @end-combat="handleEndCombat"
        />
        <PlayPendingBanner :game-key="gameKey" :game="game" :actor-id="activeUserId" :is-gm="isGm" :push-quick-confirm="game?.push_quick_confirm !== false" @refresh="loadGame()" />

        <PlayComposer
          :game-key="gameKey"
          :run-id="game?.run_id"
          :actor-id="activeUserId"
          :round-number="game?.round_number || 0"
          :quick-actions="game?.quick_actions || []"
          :action-deck="game?.table_surface?.action_deck || []"
          :skills="activePlayerSkills"
          :director-armed="Boolean(game?.table_chronicle?.director?.armed)"
          :director-text="game?.table_chronicle?.director?.text || ''"
          :gm-title="gmTitle"
          :is-gm="isGm"
          :is-preview="isPreview"
          :delegate="delegate"
          :paused="game?.state === 'paused'"
          :submitting="submitting"
          :board-open="boardOpen"
          :show-combat-btn="hasAuthoritativeCombat"
          :combat-active="combatActive"
          :combat-state-version="combatStateVersion"
          :submit-handler="submitAction"
          :combat-submit-handler="submitCombatMessage"
          @refresh="loadGame()"
          @clear-director="runGmAction(() => gamesApi.directorClear(gameKey))"
          @free-roll="rollModalOpen = true"
          @ask-gm="askGmModalOpen = true"
          @open-director="directorModalOpen = true"
          @open-ruleset="rulesetDrawerOpen = true"
          @open-preferences="prefsModalOpen = true"
          @toggle-delegate="toggleDelegate"
        />
      </div>

      <PlayOppositePartyDock
        v-if="!cinemaMode && partySplitOpposite && game"
        :players="players"
        :dock-side="dockSide"
        @close="partySplitOpposite = false"
      />
    </div>

    <!-- Focused Play Modals -->
    <PlayToolsModals
      v-model:roll-open="rollModalOpen"
      v-model:ask-gm-open="askGmModalOpen"
      v-model:director-open="directorModalOpen"
      v-model:recap-open="recapModalOpen"
      v-model:invite-open="inviteModalOpen"
      :game-key="gameKey"
      :run-id="game?.run_id"
      :gm-title="gmTitle"
      :active-user-id="activeUserId"
      :is-gm="isGm"
      :has-room-password="Boolean(game?.has_room_password)"
      :solo-mode="Boolean(game?.solo_mode)"
      @refresh="loadGame()"
    />

    <PlayAuxModals
      v-model:prefs-open="prefsModalOpen"
      v-model:room-password-open="roomPasswordOpen"
      v-model:lorebook-select-open="lorebookSelectOpen"
      v-model:storyboard-open="storyboardModalOpen"
      v-model:manual-rolls-open="manualRollsOpen"
      v-model:story-portraits-open="storyPortraitsOpen"
      v-model:scene-image-open="sceneImageModalOpen"
      v-model:editing-player="editingPlayer"
      v-model:dossier-player="dossierPlayer"
      :game-key="gameKey" :rule-attrs="ruleAttrs"
      :game="game"
      :log="gameLog"
      :players="players"
      :active-user-id="activeUserId"
      :is-gm="isGm"
      :room-password-mode="roomPasswordMode"
      :scene-backdrop-url="playBackdropUrl"
      @refresh="loadGame()"
      @open-room-password="roomPasswordMode = 'manage'; roomPasswordOpen = true"
      @password-verified="loadGame().then(() => reconnectNow())"
    />

    <RulesetPlayDrawer
      v-model:open="rulesetDrawerOpen"
      :game-key="gameKey"
      :rule-id="String(game?.rule_id || '')"
      :players="players"
      :active-user-id="activeUserId"
      :is-gm="isGm"
      :run-id="game?.run_id || ''"
      :world-name="String(game?.world_name || '')" :scene-name="String(game?.scene || game?.world_name || '')"
      @gameplay-updated="applyGameplayPayload"
      @open-fullscreen="boardOpen = false; openCombatFullscreen()"
      @refresh="loadGame()"
    />

    <PlayDeepPanelsModal
      v-model:open="deepWorkbenchOpen"
      :game-key="gameKey"
      :game="game"
      :players="players"
      :active-user-id="activeUserId"
      :is-gm="isGm"
      :initial-tab="deepWorkbenchTab"
      @refresh="loadGame()"
      @open-storyboard="storyboardModalOpen = true"
    />
  </div>
</template>
