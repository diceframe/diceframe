<script setup lang="ts">
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { NIcon } from 'naive-ui'
import { ChevronBack, ChevronForward, KeyOutline, PlayForwardOutline, ShareOutline } from '@vicons/ionicons5'
import { useRoute, useRouter } from 'vue-router'
import { api } from '@/api/client'
import type { CharacterSheet, CheckResult, Player, PublicAction, RestActivity } from '@/api/types'
import { useGame } from '@/composables/useGame'
import { usePlayReactions } from '@/features/play/usePlayReactions'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useLocale } from '@/composables/useLocale'
import { cinemaModeCopy } from '@/features/play/cinema/copy'
import { useCinemaMode } from '@/features/play/cinema/useCinemaMode'
import '@/features/play/cinema/cinema.css'
import { useSettingsStore } from '@/stores/useSettingsStore'
import InviteQrModal from '@/features/play/InviteQrModal.vue'
import RoomPasswordDialog from '@/features/play/RoomPasswordDialog.vue'
import GameTimeline from '@/components/GameTimeline.vue'
import ActionComposer from '@/components/ActionComposer.vue'
import PlayTopHud from '@/features/play/shell/PlayTopHud.vue'
import PlayVerticalRail, { type PlayRailWorkspaceTarget } from '@/features/play/shell/PlayVerticalRail.vue'
import { readPlayDockSide, writePlayDockSide, type PlayDockSide } from '@/features/play/shell/types'
import { useTheme } from '@/composables/useTheme'
import RunFinalePanel from '@/features/play/run-story/RunFinalePanel.vue'
import DirectorProposalCard from '@/components/play/DirectorProposalCard.vue'
import CombatMessageComposer from '@/components/play/CombatMessageComposer.vue'
import KpQuestionDialog from '@/components/play/KpQuestionDialog.vue'
import FreeRollModal from '@/features/play/manual-rolls/FreeRollModal.vue'
import TableTalkFeed from '@/components/play/TableTalkFeed.vue'
import EconomyProposalCard from '@/components/play/EconomyProposalCard.vue'
import GmChargeComposer from '@/features/play/economy/GmChargeComposer.vue'
import GameSidebar from '@/components/GameSidebar.vue'
import ResourceRecoveryPanel from '@/features/play/recovery/ResourceRecoveryPanel.vue'
import RestNotifications from '@/features/play/rest-notices/RestNotifications.vue'
import PlayHelpCenter from '@/components/PlayHelpCenter.vue'
import HealthPanel from '@/components/HealthPanel.vue'
import Modal from '@/components/ui/Modal.vue'
import GmToolbar from '@/components/play/GmToolbar.vue'
import TableClocksAndClues from '@/components/play/TableClocksAndClues.vue'
import PlayStageHeader from '@/features/play/surface/PlayStageHeader.vue'
import ScenePanel from '@/features/play/surface/ScenePanel.vue'
import { scenePanelCopy } from '@/features/play/surface/copy'
import PlayComposerTools from '@/features/play/surface/PlayComposerTools.vue'
import PlayRoomModals from '@/features/play/surface/PlayRoomModals.vue'
import CharacterQuickStatus from '@/features/play/surface/CharacterQuickStatus.vue'
import PartyRail from '@/features/play/surface/PartyRail.vue'
import { useDesktopDock } from '@/features/play/surface/useDesktopDock'
import { usePlayDrawerFocus } from '@/features/play/surface/usePlayDrawerFocus'
import { workbenchCopy } from '@/features/play/workbench/copy'
import MultiplayerPanel from '@/components/play/MultiplayerPanel.vue'
import MapWorkspace from '@/components/play/MapWorkspace.vue'
import CurrentRoundImageModal from '@/components/play/CurrentRoundImageModal.vue'
import PortraitPicker from '@/components/admin/PortraitPicker.vue'
import AdventureSceneImagePicker from '@/components/common/AdventureSceneImagePicker.vue'
import MapBackgroundSettingsModal from '@/components/play/MapBackgroundSettingsModal.vue'
import GameLorebookSelectionDialog from '@/components/play/GameLorebookSelectionDialog.vue'
import PartyActions from '@/features/play/party/PartyActions.vue'
import AISeatsPanel from '@/features/play/ai-seats/AISeatsPanel.vue'
import { pendingPostChecks, postCheckWaiting } from '@/features/play/check-decisions/projection'
import { useCheckReveal } from '@/features/play/check-decisions/useCheckReveal'
import CheckModePanel from '@/features/play/check-modes/CheckModePanel.vue'
import AdventurePanel from '@/components/play/AdventurePanel.vue'
import AdventureChoiceCard from '@/features/adventures/AdventureChoiceCard.vue'
import type { PendingChoice } from '@/features/adventures/pendingChoice'
import RulesetCharacterCenterHost from '@/features/rulesets/RulesetCharacterCenterHost.vue'
import RulesetPanels from '@/features/play/RulesetPanels.vue'
import RulesetPlayHost from '@/features/rulesets/RulesetPlayHost.vue'
import Board from '@/features/tactical-scene/Board.vue'
import CombatLiveBar from '@/components/play/CombatLiveBar.vue'
import { usePlayBoardStage } from '@/features/play/surface/usePlayBoardStage'
import { resolveRulesetPlayExtension } from '@/features/rulesets/registry'
import { sceneImageStyle } from '@/api/sceneImages'
import { useRulesetGameplay } from '@/features/play/useRulesetGameplay'
import { usePlaySessionLifecycle } from '@/features/play/usePlaySessionLifecycle'
import { usePlayEconomy } from '@/features/play/usePlayEconomy'
import { usePlaySeatActions } from '@/features/play/usePlaySeatActions'
import { usePlayTableActions } from '@/features/play/usePlayTableActions'
import { setGestureTrackingActive } from '@/lib/gestureEntropy'

defineOptions({ name: 'PlayView' })

const route = useRoute(), router = useRouter()
const isPlayer = computed(() => !!(route.query.user || route.query.share))
function goBack() { router.push({ name: 'overview' }) }
function navigateWorkspace(target: PlayRailWorkspaceTarget) {
  if (target === 'characters') router.push({ name: 'characters' })
  else if (target === 'content') router.push({ name: 'library' })
  else router.push({ name: 'settings' })
}

const game = useGame()
usePlayReactions(game)
const settings = useSettingsStore()
const toast = useToast()
const { confirm } = useConfirm()
const { locale, setLocale, t } = useLocale()
const { openThemePanel } = useTheme()
const { enabled: cinemaMode, toggle: toggleCinemaMode, exitAnd: exitCinemaAnd } = useCinemaMode()

function errorMessage(error: unknown): string { return error instanceof Error ? error.message : String(error || t('operationFailed')) }
function translate(key: string, params?: Record<string, string | number>): string { return t(key as Parameters<typeof t>[0], params) }
function joinNames(names: string[]) { return names.filter(Boolean).join(t('listSeparator')) }
async function ensureSettingsLoaded() {
  if (!Object.keys(settings.config).length && !settings.loading) {
    await settings.load().catch(() => undefined)
  }
}

const session = usePlaySessionLifecycle({
  game,
  route,
  router,
  formatError: errorMessage,
  reportError: message => toast.error(message),
})
const { ruleMeta, health, unresolvedHealthCount, preview, delegate, toggleDelegate, loadPlayContext, resolveHealth } = session

// A kept-alive PlayView can receive a new room/viewer while it is hidden.
// Defer those reloads until onActivated so a deactivated table never fetches
// or reconnects; when active, loadPlayContext is the single orchestrator of
// refresh + connect for both room and viewer switches.
let suspended = false
let deactivatedOnce = false
function requestLoadPlayContext() {
  // While suspended, onActivated performs exactly one reload from scratch.
  if (!game.currentGame.value || suspended) return
  void loadPlayContext()
}

const help = ref(false)
const showKpQuestion = ref(false)
const showRoomPassword = ref(false)
const showMap = ref(false)
const showScenePanel = ref(false)
const showMapBackgroundEditor = ref(false)
const showGameLorebooks = ref(false)
const showCharacterCenter = ref(false)
const characterCenterHostRef = ref<{ confirmDiscard?: () => Promise<boolean> } | null>(null)
const characterCenterFocus = ref<'rest'>()
const closeCharacterCenter = async () => {
  if (await characterCenterHostRef.value?.confirmDiscard?.() ?? true) showCharacterCenter.value = false
}
const showFreeRoll = ref(false)

const checkModeTool = ref<{ open: () => void } | null>(null)
const gmToolbar = ref<{ openSection: (section: 'advance' | 'party' | 'settings') => void } | null>(null)
const checkModeStatus = ref({ pendingCount: 0, error: '' })
const aiAttentionCount = ref(0)
const actionRecoveryStatus = ref({ count: 0, message: '' })
const actionComposer = ref<{ focusRecovery: () => void } | null>(null)
const recoveryRefreshToken = ref('')
const resourceRecoveryPanel = ref<{ open: () => void } | null>(null)
const gmToggle = ref<HTMLButtonElement | null>(null)
const economyCard = ref<InstanceType<typeof EconomyProposalCard> | null>(null)
const workbenchOpenedForGame = ref('')

const characterDocked = useDesktopDock()
const playDockSide = ref<PlayDockSide>(readPlayDockSide())
function togglePlayDockSide() {
  playDockSide.value = playDockSide.value === 'left' ? 'right' : 'left'
  writePlayDockSide(playDockSide.value)
}
// 移动端只有一个抽屉槽：角色 / 队伍 / GM 互斥；桌面端纵向工具栏同样驱动单一联动停靠槽，
// 避免左角色栏与右队伍/GM 栏互相挤压，主叙事与战术舞台获得更大空间。
const mobileDrawer = ref<'' | 'character' | 'party' | 'gm'>('')
const desktopDock = ref<'' | 'character' | 'party' | 'scene' | 'gm'>('character')
const lastDesktopDock = ref<'character' | 'party' | 'scene' | 'gm'>('character')
const railCollapsed = computed({
  get: () => desktopDock.value !== 'gm',
  set: (collapsed: boolean) => {
    if (collapsed) {
      if (desktopDock.value === 'gm') desktopDock.value = ''
    } else {
      lastDesktopDock.value = 'gm'
      desktopDock.value = 'gm'
    }
  },
})
const characterSidebarCollapsed = computed({
  get: () => desktopDock.value !== 'character',
  set: (collapsed: boolean) => {
    if (collapsed) {
      if (desktopDock.value === 'character') desktopDock.value = ''
    } else {
      lastDesktopDock.value = 'character'
      desktopDock.value = 'character'
    }
  },
})
const partyRailCollapsed = computed({
  get: () => desktopDock.value !== 'party',
  set: (collapsed: boolean) => {
    if (collapsed) {
      if (desktopDock.value === 'party') desktopDock.value = ''
    } else {
      lastDesktopDock.value = 'party'
      desktopDock.value = 'party'
    }
  },
})
const sidebarOpen = computed(() => !characterDocked.value && mobileDrawer.value === 'character')
const gmToolsOpen = computed(() => characterDocked.value ? desktopDock.value === 'gm' : mobileDrawer.value === 'gm')
const characterPanelOpen = computed(() => characterDocked.value ? desktopDock.value === 'character' : mobileDrawer.value === 'character')
const partyPanelOpen = computed(() => characterDocked.value ? desktopDock.value === 'party' : mobileDrawer.value === 'party')
function toggleDesktopCollapse() {
  if (desktopDock.value) {
    lastDesktopDock.value = desktopDock.value
    desktopDock.value = ''
  } else {
    desktopDock.value = lastDesktopDock.value || 'character'
  }
}
const detailNpcs = computed<Array<Record<string, unknown>>>(() => game.npcs?.value ?? [])
const gmDrawer = ref<HTMLElement | null>(null)
const { trapTab: trapDrawerTab } = usePlayDrawerFocus(gmToolsOpen, gmDrawer)

const actorId = computed(() => game.actorId.value || game.player.value?.user_id || '')
const workspaceCopy = computed(() => workbenchCopy(locale.value))
const scenesCopy = computed(() => scenePanelCopy(locale.value))
// Even while the GM dock is closed the AI seat badge must follow the table's
// revision; the panel uses this signal to re-read seat outcomes without polling.
const aiSeatsRefreshSignal = computed(() => `${game.detail.value?.round_number || 0}:${game.detail.value?.gm_workspace_revision || ''}`)

const hasAuthoritativeCombat = computed(() => Boolean(
  game.detail.value?.ruleset_runtime?.capabilities?.authoritative_intents
  && game.detail.value?.ruleset_runtime?.capabilities?.deterministic_combat,
))
const hasRulesAwareCharacters = computed(() => (
  game.detail.value?.ruleset_runtime?.capabilities?.character_lifecycle === 'rules_aware'
))
const hasCampaignGuidance = computed(() => Boolean(
  game.detail.value?.ruleset_runtime?.capabilities?.session_zero
  || game.detail.value?.ruleset_runtime?.capabilities?.tutorial_coach,
))

const economy = usePlayEconomy({
  session,
  detail: game.detail,
  players: game.players,
  isGm: game.isGm,
  actorId,
  ruleMeta,
  refreshGame: game.refresh,
  t: translate,
  formatError: errorMessage,
  toast,
  focusEconomyCard: () => { economyCard.value?.focus() },
})
const {
  pendingPay,
  payResolving,
  showPaymentComposer,
  composerPayerUid,
  composerInitialItems,
  composerSelfCheckout,
  composerRecipientUid,
  paymentBusy,
  economyCurrencyName,
  economyCurrencySystem,
  economyEditableUnitSuffix,
  purchaseQuotes,
  pendingEconomyCount,
  quotePlayerName,
  economyPlayerName,
  openPaymentComposer,
  openQuoteComposer,
  createPaymentProposal,
  postponePendingPay,
  pendingEconomyDismissLabel,
  pendingEconomyHelp,
  reopenPendingEconomy,
  resolvePay,
} = economy

const seats = usePlaySeatActions({
  session,
  router,
  currentGame: game.currentGame,
  detail: game.detail,
  players: game.players,
  player: game.player,
  isGm: game.isGm,
  actorId,
  ruleMeta,
  preview,
  delegate,
  hasRulesAwareCharacters,
  ensureSettingsLoaded,
  refreshGame: game.refresh,
  t: translate,
  formatError: errorMessage,
  confirm,
  toast,
})
const {
  cards,
  showCards,
  adoptLocked,
  inviteTitle,
  inviteHint,
  inviteSeatToken,
  hostingUid,
  controlLinkBusyUid,
  showPortraitEditor,
  portraitDraft,
  portraitBusy,
  canEditOwnPortrait,
  openPortraitEditor,
  savePortrait,
  invite,
  openCards,
  createCharacterForCurrentGame,
  selectCard,
  allocateLevelUp,
  kick,
  setAway,
  setControl,
  openMemberControlLink,
  onEdit,
} = seats

const pendingCheckDecisions = computed(() => pendingPostChecks(game.detail.value))
const pendingCheckDecisionsCount = computed(() => pendingCheckDecisions.value.length)
const revealChecks = computed(() => game.detail.value?.round_check_results || pendingCheckDecisions.value)
const serverJudging = computed(() => game.detail.value?.state === 'active_judgment' && !pendingCheckDecisions.value.length)
const roundJudgmentStuck = computed(() => game.detail.value?.state === 'active_judgment')
// While Luck/Push choices are open, the same GM override closes them with the
// original results (backend: advance force=True) — say so instead of "stuck".
const continueAsFailure = computed(() => roundJudgmentStuck.value && pendingCheckDecisions.value.length > 0)

const table = usePlayTableActions({
  session,
  currentGame: game.currentGame,
  detail: game.detail,
  ruleMeta,
  locale,
  economyCurrencySystem,
  pendingCheckDecisionsCount,
  continueAsFailure,
  refreshGame: game.refresh,
  reloadPlayContext: loadPlayContext,
  t: translate,
  formatError: errorMessage,
  confirm,
  toast,
})
const {
  gmThinking,
  storyRecapBusy,
  luckBusyId,
  showCurrentRoundImage,
  currentRoundImageBusy,
  worldCandidates,
  showWorldSwitch,
  showGameSettings,
  awayPolicyInput,
  awayPolicyTouched,
  rewardPolicyMode,
  rewardPolicyCap,
  rewardPolicyTouched,
  playSceneImageUrl,
  showSceneImageEditor,
  sceneImageDraft,
  sceneImageDefaultUrl,
  sceneImageBusy,
  refreshPlaySceneImage,
  openSceneImageEditor,
  closeSceneImageEditor,
  saveSceneImage,
  onLuckDecision,
  command,
  onForceAdvance,
  generateStoryRecap,
  generateCurrentRoundImageRequest,
  onCommand,
  onPerception,
  onMode,
  onNarrativePerspective,
  onStoryMode,
  onGmStyle,
  onAdvancementControl,
  onAccess,
  openGameSettings,
  saveGameSettings,
  copyBotBind,
  openWorldSwitch,
  switchWorld,
  lifecycle,
  exportSave,
} = table

const gmPendingCount = computed(() => (
  checkModeStatus.value.pendingCount
  + pendingCheckDecisions.value.length
  + pendingEconomyCount.value
  + unresolvedHealthCount.value
  + aiAttentionCount.value
  + actionRecoveryStatus.value.count
))

const canAskKp = computed(() => Boolean(
  game.actorId.value
  && game.players.value.some(player => player.user_id === game.actorId.value)
  && (!preview.value || delegate.value),
))

const rulesetRefreshKey = ref(0)
const adventureRefreshKey = ref(0)
watch(
  () => [game.detail.value?.round_number, game.log.value] as const,
  () => { adventureRefreshKey.value += 1 },
)
const adventurePanel = ref<InstanceType<typeof AdventurePanel> | null>(null)
const pendingAdventureChoice = ref<PendingChoice | null>(null)
const adventureChoiceBusy = ref(false)
const adventureChoiceError = ref('')
// The engine leaves an open route to the table: offer the choice where the story is read.
async function chooseAdventureBranch(choiceId: string) {
  const nodeId = pendingAdventureChoice.value?.node.id
  if (!nodeId || adventureChoiceBusy.value) return
  adventureChoiceBusy.value = true
  adventureChoiceError.value = await adventurePanel.value?.completeNode(nodeId, choiceId) ?? ''
  adventureChoiceBusy.value = false
}

type RulesetTool = 'campaign' | 'combat'
const activeRulesetTool = ref<RulesetTool | ''>('')
const { gameplay: rulesetGameplay, availableActions: rulesetAvailableActions, refresh: refreshRulesetGameplay } = useRulesetGameplay({
  gameKey: game.currentGame,
  viewer: game.userId,
  isGm: game.isGm,
  detail: game.detail,
  stateSignal: game.rulesetStateSignal,
})
async function refreshRulesetPanels(): Promise<void> {
  rulesetRefreshKey.value += 1
  await game.refresh(true)
  await refreshRulesetGameplay()
}
const directorProposal = computed(() => rulesetGameplay.value?.director?.proposal?.kind === 'narrative'
  ? null : rulesetGameplay.value?.director?.proposal || null)
const rulesetCombatStatus = computed(() => String(rulesetGameplay.value?.combat?.status || 'none'))
const rulesetCampaignStatus = computed(() => String(rulesetGameplay.value?.campaign?.tutorial?.status || ''))
// Keep the sidebar absent when no valid declarative nodes are projected.
const hasRulesetPanels = computed(() => (rulesetGameplay.value?.panels || []).some(node => (
  !!node && typeof node === 'object' && typeof (node as { component?: unknown }).component === 'string'
)))
const hasCombatExtension = computed(() => Boolean(game.detail.value?.combat_extension))
const hasProfessionalTools = computed(() => hasCampaignGuidance.value || hasAuthoritativeCombat.value)
const runReadOnly = computed(() => game.detail.value?.state === 'ended' || ['preparing', 'ended'].includes(game.detail.value?.run_lifecycle?.status || ''))
const canFreeRoll = computed(() => Boolean(game.currentGame.value && game.detail.value?.run_id && actorId.value && !runReadOnly.value))
const freeRollLabel = computed(() => String(locale.value).startsWith('zh') ? '自由掷骰' : 'Free roll')
const hasSequentialActionCapability = computed(() => Boolean(
  game.detail.value?.ruleset_runtime?.capabilities?.sequential_checks
  || game.detail.value?.ruleset_runtime?.capabilities?.composite_action,
))
// These capabilities gate action-composer UI only, not gameplay/panel fetching.
const hasRulesetActionCapability = computed(() => {
  const capabilities = game.detail.value?.ruleset_runtime?.capabilities
  if (!capabilities?.authoritative_intents) return false
  return Boolean(
    capabilities.deterministic_combat
    || capabilities.sequential_checks
    || capabilities.composite_action,
  )
})
// 自由规则可能只开启 combat_extension：此时 tools 栏也必须出现，否则「战斗动作」没有入口。
// 同理，仅声明顺序检定/组合技能的非战斗规则（SK-01）与全员可用的自由掷骰也需要工具栏承载入口。
const hasComposerTools = computed(() => hasProfessionalTools.value || canAskKp.value || canFreeRoll.value || hasCombatExtension.value || hasRulesetActionCapability.value)
const rulesetToolCopy = computed(() => (
  resolveRulesetPlayExtension(String(game.detail.value?.ruleset_runtime?.id || ''))
    ?.copy(String(locale.value))
  || { menu: 'Ruleset tools', campaign: 'Campaign', combat: 'Combat', title: 'Ruleset tools' }
))
function openRulesetTool(tool: RulesetTool): void { activeRulesetTool.value = tool }
function navigateRulesetTool(tool: RulesetTool): void {
  if (tool === 'campaign' ? hasCampaignGuidance.value : hasAuthoritativeCombat.value) {
    activeRulesetTool.value = tool
  }
}

let previousEncounterPhase = ''
watch(rulesetGameplay, (gameplay) => {
  if (!hasAuthoritativeCombat.value || !gameplay) {
    previousEncounterPhase = ''
    return
  }
  const combatActive = gameplay.combat?.status === 'active'
  const step = gameplay.campaign?.tutorial?.current_step
  const encounterPending = Boolean(step?.requires === 'combat_ended' && !gameplay.campaign?.tutorial?.requirement_met)
  const phase = combatActive ? 'active' : encounterPending || gameplay.encounter_request?.status === 'pending' ? 'pending' : ''
  if (phase && phase !== previousEncounterPhase) activeRulesetTool.value = 'combat'
  previousEncounterPhase = phase
}, { flush: 'sync' })
const rulesetCombatActive = computed(() => hasAuthoritativeCombat.value && rulesetGameplay.value?.combat?.status === 'active')

const showGmThinking = computed(() => gmThinking.value || serverJudging.value)
const sceneTitle = computed(() => game.detail.value?.scene || t('unknownScene'))
const stateLabel = computed(() => {
  if (game.detail.value?.run_lifecycle?.status === 'preparing') return t('preparing')
  if (showGmThinking.value) return t('gmThinking')
  if (pendingCheckDecisions.value.length) return postCheckWaiting(locale.value)
  const state = game.detail.value?.state || 'unknown'
  const labels: Record<string, string> = {
    setup: t('preparing'),
    waiting: t('waitingActionState'),
    action: t('actionPhase'),
    active_action: t('actionPhase'),
    resolving: t('resolvingState'),
    active_judgment: t('gmThinking'),
    paused: t('statePaused'),
    ended: t('stateEnded'),
  }
  return labels[state] || state || t('stateUnknown')
})
const tableMode = computed(() => game.detail.value?.solo_mode ? t('soloAdventure') : t('multiplayerAdventure'))
const roleLabel = computed(() => game.isGm.value ? t('gmConsole') : isPlayer.value ? t('playerView') : t('spectatorView'))
const progressLabel = computed(() => {
  if (runReadOnly.value) return stateLabel.value
  if (showGmThinking.value) return t('generatingStory')
  const detail = game.detail.value
  if (!detail) return t('syncing')
  if (detail.solo_mode) return t('continuousAction')
  const ready = detail.multiplayer?.ready_count || 0
  const total = detail.multiplayer?.active_count ?? detail.multiplayer?.player_count ?? 0
  return t('actedProgress', { ready, total })
})
const tokenBudgetHint = computed(() => {
  if (!game.isGm.value) return ''
  const bump = game.detail.value?.token_budget_bump
  if (!bump || bump.to <= bump.from) return ''
  return t('tokenBudgetBumped', { from: bump.from, to: bump.to })
})
const tableNotice = computed(() => {
  if (runReadOnly.value) return ''
  if (showGmThinking.value) return t('gmProcessingNotice')
  if (pendingCheckDecisions.value.some(check => check.push)) return postCheckWaiting(locale.value)
  if (pendingCheckDecisions.value.length) {
    const own = pendingCheckDecisions.value.some(check => check.actor_uid === actorId.value)
    const others = pendingCheckDecisions.value.filter(check => check.actor_uid !== actorId.value)
    if (own && others.length) {
      const names = joinNames(others.map(check => String(check.actor_name || check.actor_uid || '')))
      return t('luckDecisionOwnAndWaitingNotice', { count: others.length, names })
    }
    if (own) return t('luckDecisionOwnNotice')
    const names = joinNames(others.map(check => String(check.actor_name || check.actor_uid || '')))
    return t('luckDecisionWaitingNotice', { count: others.length, names })
  }
  const detail = game.detail.value
  if (!detail) return ''
  if (detail.state === 'paused') return game.isGm.value ? t('pausedNoticeGm') : t('pausedNoticePlayer')
  const waiting = detail.multiplayer?.waiting_players || []
  if (!detail.solo_mode && waiting.length) {
    const names = joinNames(waiting.map((p: Player) => p.character_name || p.user_id))
    return names ? t('waitingPlayersNotice', { names }) : t('waitingOthersNotice')
  }
  const away = detail.multiplayer?.away_players || []
  if (!detail.solo_mode && away.length) {
    const names = joinNames(away.map((p: Player) => p.character_name || p.user_id))
    return names ? t('awayPlayersNotice', { names }) : t('awayGenericNotice')
  }
  const submitted = detail.multiplayer?.submitted_actions?.some((a: PublicAction) => a.user_id === actorId.value)
  if (!detail.solo_mode && submitted) return t('submittedNotice')
  return ''
})

function openSidebar() {
  characterSidebarCollapsed.value = false
  if (characterDocked.value) return
  mobileDrawer.value = 'character'; railCollapsed.value = true
}
function closeSidebar() { if (!characterDocked.value && mobileDrawer.value === 'character') mobileDrawer.value = '' }
function toggleCharacterSidebar() {
  if (characterDocked.value) { characterSidebarCollapsed.value = !characterSidebarCollapsed.value; return }
  if (mobileDrawer.value === 'character') mobileDrawer.value = ''
  else openSidebar()
}
function togglePartyRail() { partyRailCollapsed.value = !partyRailCollapsed.value }
function toggleCharacterEntry() {
  if (characterDocked.value) {
    desktopDock.value = desktopDock.value === 'character' ? '' : 'character'
    if (desktopDock.value) lastDesktopDock.value = desktopDock.value
  } else if (mobileDrawer.value === 'character') mobileDrawer.value = ''
  else openSidebar()
}
function togglePartyEntry() {
  if (characterDocked.value) {
    desktopDock.value = desktopDock.value === 'party' ? '' : 'party'
    if (desktopDock.value) lastDesktopDock.value = desktopDock.value
  } else toggleMobileDrawer('party')
}
function closeControls() {
  mobileDrawer.value = ''
  if (desktopDock.value === 'gm') desktopDock.value = ''
  void nextTick(() => gmToggle.value?.focus())
}
function focusActionRecovery() {
  closeControls()
  void nextTick(() => actionComposer.value?.focusRecovery())
}
async function refreshActionRecovery(token?: string) {
  const key = game.currentGame.value
  const run = game.detail.value?.run_id
  const actor = actorId.value
  const refreshed = await game.refresh(false)
  if (refreshed && key === game.currentGame.value && run === game.detail.value?.run_id && actor === actorId.value) {
    if (token) recoveryRefreshToken.value = token
  }
}
function toggleRail() {
  desktopDock.value = desktopDock.value === 'gm' ? '' : 'gm'
  if (desktopDock.value) lastDesktopDock.value = desktopDock.value
}
function toggleRailPanel() { if (!characterDocked.value) toggleMobileDrawer('gm'); else toggleRail() }
function openMobileDrawer(drawer: 'character' | 'party' | 'gm') {
  if (drawer === 'character') { openSidebar(); return }
  mobileDrawer.value = drawer; railCollapsed.value = drawer !== 'gm'
}
function toggleMobileDrawer(drawer: 'character' | 'party' | 'gm') {
  if (mobileDrawer.value !== drawer) { openMobileDrawer(drawer); return }
  mobileDrawer.value = ''
  if (drawer === 'gm') railCollapsed.value = true
}
function openMap() {
  mobileDrawer.value = ''
  showMap.value = true
}
function openScenePanel() {
  if (characterDocked.value) {
    exitCinemaAnd(() => {
      desktopDock.value = desktopDock.value === 'scene' ? '' : 'scene'
      if (desktopDock.value) lastDesktopDock.value = desktopDock.value
    })
    return
  }
  mobileDrawer.value = ''
  showScenePanel.value = true
}
const {
  tokenId: boardTokenId,
  board,
  active: boardActive,
  manageHref: tacticalManageHref,
  openBoard: openBoardScene,
  closeBoard,
} = usePlayBoardStage(game.currentGame, () => { showScenePanel.value = false })
function refreshMapAfterBackground() { void game.refresh(true) }
function openMapBackgroundEditor() { showMapBackgroundEditor.value = true }
async function onMapBackgroundSaved() { await game.refresh(true) }
function onLoreClick(name: string) { toast.info(t('sceneToast', { name })) }
function focusStoryDecision() {
  const timeline = document.querySelector<HTMLElement>('[data-testid="timeline"]')
  timeline?.scrollTo({ top: timeline.scrollHeight, behavior: 'smooth' })
}
async function onCharacterCenterSaved(_character?: CharacterSheet, reason?: 'profile' | 'rest') {
  showCharacterCenter.value = false
  await game.refresh(true)
  toast.success(reason === 'rest' ? t('restCompleted') : t('characterProfileSaved'))
}
async function onCharacterCenterRestPending() { await game.refresh(true) }
function openCharacterRest() {
  characterCenterFocus.value = 'rest'
  showCharacterCenter.value = true
  if (!characterDocked.value) mobileDrawer.value = ''
}
function openRestNotice(kind: RestActivity['kind']) {
  if (kind === 'short' || kind === 'long') openCharacterRest()
  else resourceRecoveryPanel.value?.open()
}
function openCharacterCenter() {
  characterCenterFocus.value = undefined
  showCharacterCenter.value = true
}

const checkReveal = useCheckReveal({
  api,
  gameKey: () => game.currentGame.value,
  runId: () => game.detail.value?.run_id || '',
  viewer: () => game.userId.value,
  applyRecord: (checkId, record) => {
    game.checkReveals.value = { ...game.checkReveals.value, [checkId]: record }
  },
  refresh: game.refresh,
  reportError: error => toast.error(errorMessage(error)),
})
function onCheckReveal(check: CheckResult) {
  return checkReveal.reveal(String(check.check_id || ''))
}

session.onSessionChange(() => {
  activeRulesetTool.value = ''
  showKpQuestion.value = false
  showFreeRoll.value = false
  showRoomPassword.value = false
  showCharacterCenter.value = false
  showMap.value = false
  showScenePanel.value = false
  showMapBackgroundEditor.value = false
  showGameLorebooks.value = false
  pendingAdventureChoice.value = null
  adventureChoiceError.value = ''
})

// 手势熵：玩家在这里按下，服务端才有"他的手"可参与。passive 监听，不拦事件。
//
// 监听挂在 window 上，采样器自己不认识页面边界；而游玩页是被 KeepAlive 保活的，
// 组件不会卸载。所以进入/离开必须成对调用——少了 `onDeactivated` 那一侧，
// 玩家在别的工作台里点鼠标也照样在采样。
// KeepAlive retains the story and drafts; temporary drawers belong to this visit.
onDeactivated(() => {
  deactivatedOnce = true
  suspended = true
  railCollapsed.value = true
  mobileDrawer.value = ''
  // Stop SSE/polling and abort in-flight session requests for a hidden table.
  session.pause()
  game.disconnect()
  setGestureTrackingActive(false)
})
onActivated(() => {
  // onActivated also fires on the first mount, after onMounted; only resume
  // when this instance really came back from a deactivated state.
  if (!deactivatedOnce) return
  deactivatedOnce = false
  suspended = false
  requestLoadPlayContext()
  setGestureTrackingActive(true)
})
onMounted(() => {
  requestLoadPlayContext()
  ensureSettingsLoaded()
  window.addEventListener('keydown', onPlayKeydown)
  setGestureTrackingActive(true)
})
watch(
  [() => game.detail.value, () => game.isGm.value, () => route.query.workbench, () => game.currentGame.value],
  async ([detail, isGm, workbench, currentGame]) => {
    if (workbench !== '1') { workbenchOpenedForGame.value = ''; return }
    const targetGame = String(currentGame || detail?.game_key || '')
    if (!detail || !isGm || !targetGame || workbenchOpenedForGame.value === targetGame) return
    workbenchOpenedForGame.value = targetGame
    railCollapsed.value = false
    const mobileWorkbench = typeof window.matchMedia === 'function' && window.matchMedia('(max-width: 800px)').matches
    if (mobileWorkbench) mobileDrawer.value = 'gm'
    await nextTick()
    if (String(game.currentGame.value || '') !== targetGame || route.query.workbench !== '1') return
    gmToolbar.value?.openSection('advance')
    if (mobileWorkbench) mobileDrawer.value = 'gm'
  },
  { immediate: true },
)
// Room OR same-room viewer (GM ↔ player preview) changes reload the session
// context. This is the only caller of refresh + connect for a switch: useGame's
// route watchers now publish identity without issuing their own parallel round.
watch(
  [() => game.currentGame.value, () => game.userId.value],
  ([nextGame, nextViewer], [prevGame, prevViewer]) => {
    if (nextGame === prevGame && nextViewer === prevViewer) return
    if (!nextGame) return
    requestLoadPlayContext()
  },
)
watch(() => game.rulesetStateSignal.value, () => {
  if (hasAuthoritativeCombat.value) rulesetRefreshKey.value += 1
})
watch(
  [() => game.currentGame.value, () => JSON.stringify(game.detail.value?.scene_image || {})],
  () => { refreshPlaySceneImage() },
  { immediate: true },
)
watch(() => game.detail.value?.solo_mode, (solo, prev) => {
  if (solo === undefined || solo === prev) return
  if (solo && route.query.workbench !== '1') {
    railCollapsed.value = true
  }
}, { immediate: true })
watch(showGmThinking, (thinking) => {
  if (!thinking && game.liveNarration.value) game.liveNarration.value = ''
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onPlayKeydown)
  setGestureTrackingActive(false)
})

function onPlayKeydown(event: KeyboardEvent) {
  if (event.defaultPrevented || document.querySelector('[role="dialog"][aria-modal="true"]')) return
  trapDrawerTab(event)
  if (event.key === 'Escape') {
    closeSidebar()
    if (gmToolsOpen.value) closeControls()
    else if (mobileDrawer.value) mobileDrawer.value = ''
  }
}
</script>

<template>
  <main
    v-if="game.currentGame.value"
    class="play-page play-page-immersive"
    :class="{ 'play-workbench-mode': route.query.workbench === '1', 'play-cinema': cinemaMode }"
    :style="sceneImageStyle(playSceneImageUrl)"
  >
    <PlayTopHud
      :detail="game.detail.value"
      :players="game.players.value"
      :rule-meta="ruleMeta"
      :gameplay="rulesetGameplay"
      :actor-id="actorId"
      :is-player="isPlayer"
      :is-gm="game.isGm.value"
      :loading="game.loading.value"
      :role-label="roleLabel"
      :table-mode="tableMode"
      :pending-economy-count="pendingEconomyCount"
      :has-pending-pay="Boolean(pendingPay)"
      :cinema-mode="cinemaMode"
      :cinema-label="cinemaModeCopy(locale).label"
      :cinema-toggle-title="cinemaModeCopy(locale).toggle"
      @back="goBack"
      @reopen-economy="reopenPendingEconomy"
      @create-character="createCharacterForCurrentGame"
      @locale-change="setLocale"
      @toggle-cinema="toggleCinemaMode"
      @open-help="help = true"
      @open-theme="openThemePanel"
    />

    <div v-if="game.error.value" class="error-banner" :role="game.accessClosed.value ? 'alert' : undefined">
      {{ game.error.value }}
      <button v-if="game.accessClosed.value" class="play-secondary-action" @click="game.retryAccess()">{{ t('retry') }}</button>
      <button v-else class="play-secondary-action" data-testid="play-error-refresh" @click="game.refresh()">{{ t('refresh') }}</button>
    </div>
    <div v-else-if="!game.detail.value" class="play-loading">
      <span class="spinner"></span>
      <h2>{{ t('enteringTable') }}</h2>
      <p>{{ t('syncingTable') }}</p>
    </div>

    <div
      v-if="game.detail.value"
      class="play-layout play-layout-rail-shell"
      :data-dock="playDockSide"
      :data-active-dock="characterDocked ? desktopDock : ''"
      :class="{
        'no-console': !game.isGm.value && game.detail.value.solo_mode !== false,
        'rail-collapsed': railCollapsed,
        'character-sidebar-collapsed': characterSidebarCollapsed,
        'party-rail-collapsed': partyRailCollapsed,
        'gm-tools-open': characterDocked && gmToolsOpen,
        'dock-open': characterDocked && Boolean(desktopDock),
      }"
    >
      <PlayVerticalRail
        :dock-side="playDockSide"
        :character-open="characterPanelOpen"
        :party-open="partyPanelOpen"
        :gm-open="gmToolsOpen"
        :scene-open="characterDocked ? (desktopDock === 'scene' || boardActive) : (showScenePanel || boardActive)"
        :is-gm="game.isGm.value"
        :gm-pending-count="gmPendingCount"
        :character-label="t('characters')"
        :party-label="workspaceCopy.party"
        :scene-label="scenesCopy.title"
        :gm-label="workspaceCopy.title"
        :show-collapse="characterDocked"
        :any-panel-open="Boolean(desktopDock)"
        :show-workspace-nav="!isPlayer"
        @toggle-character="exitCinemaAnd(toggleCharacterEntry)"
        @toggle-party="exitCinemaAnd(togglePartyEntry)"
        @open-scene="openScenePanel"
        @toggle-gm="exitCinemaAnd(toggleRailPanel)"
        @toggle-collapse="toggleDesktopCollapse"
        @toggle-dock-side="togglePlayDockSide"
        @navigate-workspace="navigateWorkspace"
      />
      <aside class="play-sidebar-drawer" data-testid="play-character-dock" :class="{ open: sidebarOpen, docked: characterDocked }" :aria-hidden="!characterDocked && !sidebarOpen" :inert="!characterDocked && !sidebarOpen || undefined">
        <GameSidebar
          :class="{ 'mobile-open': sidebarOpen }"
          :detail="game.detail.value"
          :player="game.player.value"
          :private-messages="game.privateMessages.value"
          :map="game.map.value"
          :rule-meta="ruleMeta"
          :collapsed="characterDocked && characterSidebarCollapsed"
          :docked="characterDocked"
          hide-map
          :portrait-editable="canEditOwnPortrait"
          :show-advanced-center="hasRulesAwareCharacters"
          @lore-click="onLoreClick"
          @open-map="openScenePanel"
          @toggle-sidebar="toggleCharacterSidebar"
          @portrait-click="openPortraitEditor"
          @allocate-level-up="allocateLevelUp"
          @open-character-center="openCharacterCenter"
        >
          <template #after-character>
            <ResourceRecoveryPanel
              ref="resourceRecoveryPanel"
              :game-key="game.currentGame.value"
              :actor-id="actorId"
              :is-gm="game.isGm.value"
              :readonly="preview && !delegate"
              :refresh-key="JSON.stringify([game.detail.value.run_id, game.detail.value.last_activity, game.detail.value.rest_activity])"
              @changed="game.refresh(true)"
            />
            <!-- 规则运行时自带的声明式面板：插件无法携带 Vue 组件，命刻/机会/冲突
                 步骤这类专属信息只能以节点形式下发，由统一渲染器呈现。这些是
                 「查看类」信息，放在角色栏折叠区，不占消息流顶部。 -->
            <details
              v-if="hasRulesetPanels"
              class="panel sidebar-disclosure"
              data-testid="ruleset-panels-disclosure"
            >
              <summary><strong>{{ t('rulesetPanelsTitle') }}</strong></summary>
              <div class="sidebar-disclosure-body">
                <RulesetPanels
                  :game-key="game.currentGame.value"
                  :panels="rulesetGameplay?.panels"
                  @refresh="refreshRulesetPanels"
                />
              </div>
            </details>
          </template>
        </GameSidebar>
      </aside>

      <aside
        v-if="characterDocked"
        class="play-scene-dock"
        data-testid="play-scene-dock"
        :aria-hidden="desktopDock !== 'scene'"
      >
        <ScenePanel
          v-if="desktopDock === 'scene'"
          docked
          :game-key="game.currentGame.value || ''"
          :map="game.map.value"
          :current-scene="game.detail.value?.scene"
          :is-gm="game.isGm.value"
          @close="desktopDock = ''"
          @open-map="openMap()"
          @open-background="openMapBackgroundEditor()"
          @open-board="openBoardScene"
          @background-saved="refreshMapAfterBackground"
          @lore-click="onLoreClick"
        />
      </aside>

      <KpQuestionDialog
        v-if="showKpQuestion && canAskKp"
        :game-key="game.currentGame.value"
        :gm-title="game.detail.value?.gm_title || 'GM'"
        @close="showKpQuestion = false"
        @shared="game.refresh(true)"
      />

      <FreeRollModal
        v-if="showFreeRoll && canFreeRoll"
        :game-key="game.currentGame.value"
        :run-id="String(game.detail.value.run_id || '')"
        :preview="preview"
        :delegate="delegate"
        @close="showFreeRoll = false"
        @rolled="game.refresh(true)"
      />

      <Modal
        v-if="showCharacterCenter && game.player.value && hasRulesAwareCharacters"
        :title="t('advancedCharacterCenter')"
        dialog-class="professional-character-dialog"
        @close="closeCharacterCenter"
      >
        <RulesetCharacterCenterHost
          ref="characterCenterHostRef"
          :runtime-id="String(game.detail.value.ruleset_runtime?.id || '')"
          :character="game.player.value.character_sheet || {}"
          target="game"
          :rule-id="String(ruleMeta.rule_id || game.detail.value.rule_id || '')"
          :language="String(locale)"
          :game-key="game.currentGame.value"
          :user-id="actorId"
          :rest-session="game.detail.value.rest_session"
          :is-gm="game.isGm.value"
          :gm-title="String((game.detail.value as Record<string, unknown>).gm_title || '')"
          :initial-focus="characterCenterFocus"
          @saved="onCharacterCenterSaved"
          @rest-pending="onCharacterCenterRestPending"
          @cancel="showCharacterCenter = false"
        />
      </Modal>

      <Modal v-if="showPortraitEditor && game.player.value" :title="t('changeAvatar')" @close="showPortraitEditor = false">
        <PortraitPicker
          v-model="portraitDraft"
          :rule-id="String(ruleMeta?.rule_id || '')"
          :seed="actorId"
          :name="game.player.value.character_name"
        />
        <template #actions>
          <button :disabled="portraitBusy" @click="showPortraitEditor = false">{{ t('cancel') }}</button>
          <button class="primary" :disabled="portraitBusy" @click="savePortrait">{{ portraitBusy ? t('savingAvatar') : t('saveAction') }}</button>
        </template>
      </Modal>

      <Modal v-if="showSceneImageEditor" :title="t('sceneImageManage')" @close="closeSceneImageEditor">
        <p class="muted">{{ t('sceneImageGmHint') }}</p>
        <AdventureSceneImagePicker v-model="sceneImageDraft" :default-url="sceneImageDefaultUrl" />
        <template #actions>
          <button :disabled="sceneImageBusy" @click="closeSceneImageEditor">{{ t('cancel') }}</button>
          <button class="primary" :disabled="sceneImageBusy" @click="saveSceneImage">{{ sceneImageBusy ? t('saving') : t('saveAction') }}</button>
        </template>
      </Modal>

      <MapBackgroundSettingsModal
        :open="showMapBackgroundEditor"
        :game-key="game.currentGame.value"
        :map="game.map.value"
        @close="showMapBackgroundEditor = false"
        @saved="onMapBackgroundSaved"
      />

      <RulesetPlayHost
        v-if="activeRulesetTool"
        :runtime-id="String(game.detail.value.ruleset_runtime?.id || '')"
        :active-tool="activeRulesetTool"
        :has-campaign="hasCampaignGuidance"
        :has-combat="hasAuthoritativeCombat"
        :game-key="game.currentGame.value"
        :actor-id="actorId"
        :character-name="game.player.value?.character_name || ''"
        :scene-name="sceneTitle"
        :world-name="game.detail.value.world_name || game.detail.value.world_id || ''"
        :map="game.map.value"
        :is-gm="game.isGm.value"
        :refresh-key="rulesetRefreshKey"
        @close="activeRulesetTool = ''"
        @refresh="refreshRulesetPanels"
        @navigate="navigateRulesetTool"
        @open-map="openScenePanel"
      />

      <section class="play-main" data-testid="play-chat">
        <CharacterQuickStatus :player="game.player.value" :rule-meta="ruleMeta" @open="openSidebar" />
        <PlayStageHeader v-show="!boardActive" compact-on-mobile table-layout :title="sceneTitle" :subtitle="`${tableMode} · ${stateLabel}`"
          :markers="[t('roundLabel', { round: game.detail.value.round_number || 0 }), progressLabel]">
          <template #trailing>
            <CheckModePanel ref="checkModeTool" :game-key="game.currentGame.value" :run-id="game.detail.value.run_id || ''"
              :actor-id="actorId" :is-gm="game.isGm.value" :preview="preview" :delegate="delegate" @status="checkModeStatus = $event" @changed="game.refresh(true)" />
            <AdventurePanel
              ref="adventurePanel"
              :game-key="game.currentGame.value"
              :is-gm="game.isGm.value"
              :refresh-key="adventureRefreshKey"
              @completed="refreshRulesetPanels"
              @pending-choice="pendingAdventureChoice = $event"
            />
          </template>
        </PlayStageHeader>

        <div
          v-if="game.connectionState?.value && game.connectionState.value !== 'connected' && !game.accessClosed.value"
          class="table-notice notice connection-status-bar"
          role="status"
          data-testid="connection-status-bar"
        >
          <span>{{ game.connectionState.value === 'polling' ? t('connectionPollingHint') : t('connectionReconnectingHint') }}</span>
          <button type="button" @click="game.connect()">{{ t('reconnectNow') }}</button>
        </div>

        <AdventureChoiceCard
          v-if="pendingAdventureChoice && game.isGm.value"
          :choice="pendingAdventureChoice"
          :is-gm="game.isGm.value"
          :busy="adventureChoiceBusy"
          :error="adventureChoiceError"
          @choose="chooseAdventureBranch"
          @open-panel="adventurePanel?.openPanel()"
        />

        <DirectorProposalCard
          v-if="directorProposal && !boardActive"
          :proposal="directorProposal"
          :is-gm="game.isGm.value"
          @open-campaign="openRulesetTool('campaign')"
          @open-combat="openRulesetTool('combat')"
        />

        <div class="play-stage-body" :class="{ 'board-mode': boardActive }">
          <div v-if="boardActive" class="play-board-area" data-testid="play-board-stage">
            <div class="play-board-head">
              <button type="button" data-testid="play-board-back" @click="closeBoard">{{ scenesCopy.backToStory }}</button>
              <a :href="tacticalManageHref" @click.prevent="router.push({ path: '/tactical-scene', query: { game: game.currentGame.value } })">{{ scenesCopy.manage }}</a>
              <span v-if="board.loading.value" class="muted">{{ scenesCopy.loading }}</span>
            </div>
            <CombatLiveBar
              v-if="rulesetCombatActive && rulesetGameplay"
              :gameplay="rulesetGameplay"
              :actor-id="actorId"
              embedded
              @open-combat="openRulesetTool('combat')"
            />
            <p v-if="board.error.value" class="table-notice notice" role="alert">
              {{ board.error.value }}
              <button type="button" @click="board.retry()">{{ scenesCopy.retry }}</button>
            </p>
            <Board
              v-if="board.scene.value"
              :scene="board.scene.value"
              :game-key="game.currentGame.value"
              :selected-token-id="boardTokenId"
              @select-token="boardTokenId = $event"
            />
          </div>
          <div class="play-story-column">
        <GameTimeline
          :log="game.log.value"
          :live="game.detail.value.multiplayer?.submitted_actions || []"
          :players="game.players.value"
          :npcs="detailNpcs"
          :round="game.detail.value.round_number || 0"
          :lore="game.lore.value"
          :game-key="game.currentGame.value"
          :rule-id="String(ruleMeta?.rule_id || '')"
          :processing="showGmThinking"
          :is-gm="game.isGm.value"
          :live-narration="game.liveNarration.value"
          :live-story="game.liveStory?.value"
          :pending-checks="pendingCheckDecisions"
          :decision-readonly="preview && !delegate"
          :reveal-checks="revealChecks"
          :current-user-id="actorId"
          :luck-busy-id="luckBusyId"
          :reveal-busy-ids="checkReveal.busyIds.value"
          :manual-rolls="game.detail.value.manual_rolls"
          :check-reveals="game.checkReveals.value"
          :dice-reveal-mode="game.diceRevealMode.value"
          @refresh="game.refresh"
          @luck="onLuckDecision"
          @reveal="onCheckReveal"
        />

        <EconomyProposalCard
          v-if="pendingPay"
          ref="economyCard"
          :proposal="pendingPay"
          :busy="payResolving"
          :currency="economyCurrencyName"
          :currency-system="economyCurrencySystem"
          :player-name="economyPlayerName"
          :dismiss-label="pendingEconomyDismissLabel(pendingPay)"
          :help="pendingEconomyHelp(pendingPay)"
          :solo="Boolean(game.detail.value?.solo_mode)"
          @dismiss="postponePendingPay"
          @reject="resolvePay(false)"
          @confirm="resolvePay(true)"
        />

        <section
          v-if="purchaseQuotes.length && (game.isGm.value || purchaseQuotes.some(quote => quote.payer_uid === actorId))"
          class="purchase-quote-panel"
          data-testid="purchase-quote-panel"
        >
          <p class="purchase-quote-title">{{ t('purchaseQuoteTitle') }}</p>
          <div
            v-for="(quote, index) in purchaseQuotes"
            :key="`${quote.payer_uid}:${quote.target}:${index}`"
            class="purchase-quote-row"
          >
            <span class="purchase-quote-body">
              {{ t('purchaseQuoteBody', { player: quotePlayerName(quote.payer_uid), item: quote.target, count: quote.quantity }) }}
            </span>
            <button
              v-if="game.isGm.value || quote.payer_uid === actorId"
              type="button"
              class="purchase-quote-action"
              @click="openQuoteComposer(quote)"
            >
              {{ game.isGm.value ? t('purchaseQuoteGmOpen') : t('purchaseQuoteSelfBid') }}
            </button>
          </div>
        </section>

        <div v-if="tableNotice" class="table-notice notice">{{ tableNotice }}</div>
        <p v-if="tokenBudgetHint" class="token-budget-hint" aria-live="polite">{{ tokenBudgetHint }}</p>

        <TableTalkFeed :exchanges="game.tableTalk.value" :gm-title="game.detail.value?.gm_title || 'GM'" />

        <RunFinalePanel v-if="runReadOnly"
          :game-key="game.currentGame.value" :revision="`${game.detail.value.run_lifecycle?.status}:${game.detail.value.run_lifecycle?.id}:${game.detail.value.run_lifecycle?.revision || 0}`" :lifecycle-status="game.detail.value.run_lifecycle?.status" :is-gm="false" />
          </div>
        </div>
        <CombatMessageComposer
          v-if="!runReadOnly && rulesetCombatActive && rulesetGameplay"
          :game-key="game.currentGame.value"
          :gameplay="rulesetGameplay"
          @refresh="refreshRulesetPanels"
          @open-combat="openRulesetTool('combat')"
        >
          <template #before-input>
            <div v-if="preview" :class="['host-preview-notice', { 'is-delegating': delegate }]" role="status" data-testid="host-preview-notice">
              <span class="host-preview-copy">{{ delegate ? t('hostPreviewDelegating') : t('hostPreviewHint') }}</span>
              <button type="button" class="host-preview-toggle" @click="toggleDelegate">
                {{ delegate ? t('disableDelegate') : t('enableDelegate') }}
              </button>
            </div>
          </template>
          <template #tools>
            <PlayComposerTools
              :visible="hasComposerTools"
              :menu-label="rulesetToolCopy.menu"
              :can-free-roll="canFreeRoll"
              :free-roll-label="freeRollLabel"
              :can-ask-kp="canAskKp"
              :detail="game.detail.value"
              :game-key="game.currentGame.value"
              :self-uid="game.actorId.value"
              :actor-id="actorId"
              :is-gm="game.isGm.value"
              :has-sequential-action-capability="hasSequentialActionCapability"
              :available-actions="rulesetAvailableActions"
              :has-campaign-guidance="hasCampaignGuidance"
              :campaign-label="rulesetToolCopy.campaign"
              :has-authoritative-combat="hasAuthoritativeCombat"
              :combat-label="rulesetToolCopy.combat"
              @open-free-roll="showFreeRoll = true"
              @open-kp-question="showKpQuestion = true"
              @refresh-game="game.refresh(true)"
              @refresh-ruleset="refreshRulesetPanels"
              @open-ruleset-tool="openRulesetTool"
            />
          </template>
        </CombatMessageComposer>

        <ActionComposer
          v-else-if="!runReadOnly"
          ref="actionComposer"
          :game-key="game.currentGame.value"
          :user-id="actorId"
          :detail="game.detail.value"
          :player="game.player.value || undefined"
          :disabled="(preview && !delegate) || !!pendingCheckDecisions.length"
          :recovery-refresh-token="recoveryRefreshToken"
          @recovery-status="actionRecoveryStatus = $event"
          @processing="gmThinking = $event"
          @refresh="refreshActionRecovery"
        >
          <template #before-input>
            <div v-if="preview" :class="['host-preview-notice', { 'is-delegating': delegate }]" role="status" data-testid="host-preview-notice">
              <span class="host-preview-copy">{{ delegate ? t('hostPreviewDelegating') : t('hostPreviewHint') }}</span>
              <button type="button" class="host-preview-toggle" @click="toggleDelegate">
                {{ delegate ? t('disableDelegate') : t('enableDelegate') }}
              </button>
            </div>
          </template>
          <template #tools>
            <PlayComposerTools
              :visible="hasComposerTools"
              :menu-label="rulesetToolCopy.menu"
              :can-free-roll="canFreeRoll"
              :free-roll-label="freeRollLabel"
              :can-ask-kp="canAskKp"
              :detail="game.detail.value"
              :game-key="game.currentGame.value"
              :self-uid="game.actorId.value"
              :actor-id="actorId"
              :is-gm="game.isGm.value"
              :has-sequential-action-capability="hasSequentialActionCapability"
              :available-actions="rulesetAvailableActions"
              :has-campaign-guidance="hasCampaignGuidance"
              :campaign-label="rulesetToolCopy.campaign"
              :has-authoritative-combat="hasAuthoritativeCombat"
              :combat-label="rulesetToolCopy.combat"
              @open-free-roll="showFreeRoll = true"
              @open-kp-question="showKpQuestion = true"
              @refresh-game="game.refresh(true)"
              @refresh-ruleset="refreshRulesetPanels"
              @open-ruleset-tool="openRulesetTool"
            />
          </template>
        </ActionComposer>
      </section>

      <PartyRail
        v-show="characterDocked || mobileDrawer === 'party'"
        class="play-party-dock"
        :aria-hidden="!characterDocked && mobileDrawer !== 'party'"
        :inert="(!characterDocked && mobileDrawer !== 'party') || undefined"
        :class="{ 'party-rail--collapsed': characterDocked && partyRailCollapsed, 'gm-tools-open': characterDocked && gmToolsOpen, 'mobile-open': mobileDrawer === 'party' }"
        :detail="game.detail.value"
        :players="game.players.value"
        :rule-meta="ruleMeta"
        :current-user-id="actorId"
        :is-gm="game.isGm.value"
        :link-busy-uid="controlLinkBusyUid"
        :hosting-uid="hostingUid"
        @copy-link="openMemberControlLink"
        @edit="onEdit" @kick="kick" @set-away="setAway" @set-control="setControl"
      >
        <template #toolbar>
          <button
            class="party-rail__toggle"
            type="button"
            :aria-expanded="characterDocked ? !partyRailCollapsed : true"
            :title="!characterDocked ? t('close') : partyRailCollapsed ? t('expandSidebar') : t('collapseSidebar')"
            :aria-label="!characterDocked ? t('close') : partyRailCollapsed ? t('expandSidebar') : t('collapseSidebar')"
            @click="characterDocked ? togglePartyRail() : mobileDrawer = ''"
          >
            <NIcon :component="characterDocked && partyRailCollapsed ? ChevronBack : ChevronForward" size="16" />
          </button>
        </template>
        <template #membersActions>
          <div class="party-rail__access-actions" :class="{ 'is-gm': game.isGm.value }">
            <button v-if="game.isGm.value" class="party-rail__invite" data-testid="play-invite-player" type="button" @click="invite">
              <NIcon :component="ShareOutline" size="15" />
              <span>{{ t('invitePlayer') }}</span>
            </button>
            <button v-if="game.isGm.value" data-testid="play-room-password" type="button" @click="showRoomPassword = true">
              <NIcon :component="KeyOutline" size="15" />
              <span>{{ t('roomPassword') }}</span>
            </button>
            <button class="party-rail__library" data-testid="play-character-library" type="button" @click="openCards">
              <span>{{ t('sharedCharacterLibrary') }}</span>
            </button>
          </div>
        </template>
        <template #actions>
          <div class="party-rail__coop-stack" data-testid="play-party-coop">
            <PartyActions
              :game-key="game.currentGame.value" :detail="game.detail.value" :players="game.players.value" :player="game.player.value"
              :actor-id="actorId" :is-gm="game.isGm.value" :preview="preview" :delegate="delegate"
              @rest="openCharacterRest"
            >
              <template #rest-notices="{ restAvailable }">
                <RestNotifications
                  :game-key="game.currentGame.value" :run-id="String(game.detail.value.run_id || '')"
                  :actor-id="actorId" :activity="game.detail.value.rest_activity || []"
                  :hide-when-empty="!restAvailable"
                  @open-rest="openRestNotice"
                />
              </template>
            </PartyActions>
            <TableClocksAndClues
              v-if="game.currentGame.value"
              :game-key="game.currentGame.value"
              :readonly="preview && !delegate"
            />
          </div>
        </template>
      </PartyRail>

      <aside
        v-if="game.isGm.value"
        ref="gmDrawer"
        class="play-control-rail"
        data-testid="play-gm-drawer"
        :aria-hidden="!gmToolsOpen"
        :inert="!gmToolsOpen || undefined"
        tabindex="-1"
        :class="{ collapsed: railCollapsed, 'mobile-open': mobileDrawer === 'gm' }"
      >
        <button class="rail-toggle" @click="exitCinemaAnd(toggleRailPanel)" :title="mobileDrawer === 'gm' ? t('close') : railCollapsed ? t('expandGmControls') : t('collapseGmControls')">
          <NIcon :component="railCollapsed ? ChevronBack : ChevronForward" size="16" />
        </button>

        <GmToolbar
          ref="gmToolbar"
          v-if="game.isGm.value"
          :detail="game.detail.value"
          :players="game.players.value"
          :is-gm="game.isGm.value"
          :recap-busy="storyRecapBusy"
          :manual-image-enabled="Boolean(settings.config.imagegen_manual_scene)"
          :manual-image-busy="currentRoundImageBusy"
          :needs-attention="Boolean(checkModeStatus.error) || roundJudgmentStuck"
          :game-key="game.currentGame.value"
          :log="game.log.value"
          :rule-id="String(game.detail.value.rule_id || '')"
          @advance="command('advance', { force: true })"
          @force-advance="onForceAdvance"
          @rollback="command('rollback')"
          @recap="generateStoryRecap"
          @invite="invite"
          @bot-bind="copyBotBind"
          @mode="onMode"
          @narrative-perspective="onNarrativePerspective"
          @story-mode="onStoryMode"
          @gm-style="onGmStyle"
          @advancement-control="onAdvancementControl"
          @access="onAccess"
          @command="onCommand"
          @perception="onPerception"
          @export="exportSave"
          @reset="lifecycle('reset')"
          @restart="lifecycle('restart')"
          @world-switch="openWorldSwitch"
          @lorebooks="showGameLorebooks = true"
          @game-settings="openGameSettings"
          @scene-image="openSceneImageEditor"
          @map-background="openMapBackgroundEditor"
          @payment="openPaymentComposer"
          @generate-current-round="showCurrentRoundImage = true"
          @refresh="game.refresh"
        >
          <template #advance>
            <button v-if="aiAttentionCount" type="button" class="gm-task-link" data-testid="gm-open-ai-attention" @click="gmToolbar?.openSection('party')">
              {{ workspaceCopy.aiRecovery }}<strong>{{ aiAttentionCount }}</strong>
            </button>
            <button v-if="actionRecoveryStatus.count" type="button" class="gm-task-link" data-testid="gm-open-action-recovery" @click="focusActionRecovery">
              {{ workspaceCopy.actionRecovery }}<strong>{{ actionRecoveryStatus.count }}</strong>
            </button>
            <button v-if="checkModeStatus.pendingCount || checkModeStatus.error" type="button" class="gm-task-link"
              data-testid="gm-open-check-requests" @click="checkModeTool?.open()">
              {{ checkModeStatus.error ? workspaceCopy.retry : workspaceCopy.requests }}
              <strong v-if="checkModeStatus.pendingCount">{{ checkModeStatus.pendingCount }}</strong>
            </button>
            <button v-if="pendingCheckDecisions.length" type="button" class="gm-task-link gm-task-story-link" @click="focusStoryDecision">
              {{ workspaceCopy.decisions }} · {{ pendingCheckDecisions.length }}
            </button>
            <button v-if="pendingEconomyCount && !pendingPay" type="button" class="gm-task-link" @click="reopenPendingEconomy">
              {{ workspaceCopy.economy }}<strong>{{ pendingEconomyCount }}</strong>
            </button>
            <button v-if="pendingPay" type="button" class="gm-task-link" @click="reopenPendingEconomy">
              {{ workspaceCopy.economy }}<strong>1</strong>
            </button>
            <button v-if="unresolvedHealthCount" type="button" class="gm-task-link" @click="gmToolbar?.openSection('settings')">
              {{ workspaceCopy.health }}<strong>{{ unresolvedHealthCount }}</strong>
            </button>
            <p v-if="!gmPendingCount && !checkModeStatus.error && !roundJudgmentStuck" class="muted gm-task-notice">{{ workspaceCopy.quiet }}</p>
            <section
              v-if="roundJudgmentStuck"
              class="gm-force-advance panel"
            >
              <button
                type="button"
                class="primary gm-force-advance-trigger"
                data-testid="gm-force-advance"
                :disabled="gmThinking"
                @click="onForceAdvance"
              ><NIcon :component="PlayForwardOutline" size="14" /> {{ t(continueAsFailure ? 'gmContinueAsFailure' : 'gmForceAdvance') }}</button>
              <p class="muted">{{ t(continueAsFailure ? 'gmContinueAsFailureHint' : 'gmForceAdvanceHint') }}</p>
            </section>
          </template>
          <template #party="{ active }">
            <MultiplayerPanel
              v-if="game.detail.value.solo_mode === false"
              :players="game.players.value"
              :detail="game.detail.value"
              :current-user-id="actorId"
              :hosting-uid="hostingUid"
              @open-character-center="openCharacterRest"
            />

            <!-- 关闭工作区或切到其它 tab 时保留已加载的席位状态：仅暂停轮询，
                 仍按 refresh-signal 更新顶栏注意力角标。 -->
            <AISeatsPanel
              :active="active"
              :refresh-signal="aiSeatsRefreshSignal"
              :game-key="game.currentGame.value" :run-id="String(game.detail.value.run_id || '')"
              :round="game.detail.value.round_number"
              @attention="aiAttentionCount = $event"
              :players="game.players.value" :is-gm="game.isGm.value" :preview="preview"
              @changed="game.refresh(true)" @set-control="setControl"
            />
          </template>
          <template #settings>
            <HealthPanel v-if="game.isGm.value" :health="health" :detail="game.detail.value" :is-gm="game.isGm.value" @resolve="resolveHealth" />
          </template>
        </GmToolbar>
      </aside>
      <button
        v-if="!characterDocked && mobileDrawer"
        type="button"
        class="play-drawer-backdrop"
        :aria-label="t('close')"
        @click="closeSidebar(); closeControls()"
      />
    </div>
    <GmChargeComposer
      v-if="showPaymentComposer"
      :players="game.players.value"
      :payer-uid="composerPayerUid"
      :recipient-uid="composerRecipientUid"
      :busy="paymentBusy"
      :currency-system="economyCurrencySystem"
      :initial-items="composerInitialItems"
      :self-checkout="composerSelfCheckout"
      @close="showPaymentComposer = false"
      @submit="createPaymentProposal"
    />
    <MapWorkspace
      v-if="showMap" :map="game.map.value" :current-scene="game.detail.value?.scene"
      :game-key="game.currentGame.value || ''" :is-gm="game.isGm.value"
      @close="showMap = false"
    />
    <ScenePanel
      v-if="!characterDocked && showScenePanel"
      :game-key="game.currentGame.value || ''"
      :map="game.map.value"
      :current-scene="game.detail.value?.scene"
      :is-gm="game.isGm.value"
      @close="showScenePanel = false"
      @open-map="showScenePanel = false; openMap()"
      @open-background="showScenePanel = false; openMapBackgroundEditor()"
      @open-board="openBoardScene"
      @background-saved="refreshMapAfterBackground"
      @lore-click="onLoreClick"
    />
    <CurrentRoundImageModal
      v-if="game.currentGame.value && game.detail.value"
      :open="showCurrentRoundImage" :game-key="game.currentGame.value" :detail="game.detail.value" :log="game.log.value" :players="game.players.value"
      :auto-storyboard="!!settings.config.imagegen_auto_storyboard"
      @close="showCurrentRoundImage = false" @generate="generateCurrentRoundImageRequest"
    />
    <PlayHelpCenter
      v-if="help"
      :meta="ruleMeta"
      :is-dnd="hasProfessionalTools"
      :scene="sceneTitle"
      :combat-status="rulesetCombatStatus"
      :campaign-status="rulesetCampaignStatus"
      :multiplayer="game.detail.value?.solo_mode === false"
      @close="help = false"
    />

    <PlayRoomModals
      :show-cards="showCards"
      :cards="cards"
      :adopt-locked="adoptLocked"
      :show-world-switch="showWorldSwitch"
      :current-world-id="game.detail.value?.world_id || ''"
      :world-candidates="worldCandidates"
      :show-game-settings="showGameSettings"
      :is-gm="game.isGm.value"
      :reward-policy-mode="rewardPolicyMode"
      :reward-policy-cap="rewardPolicyCap"
      :economy-editable-unit-suffix="economyEditableUnitSuffix"
      :away-policy-input="awayPolicyInput"
      @close-cards="showCards = false"
      @select-card="selectCard"
      @close-world-switch="showWorldSwitch = false"
      @switch-world="switchWorld"
      @close-game-settings="showGameSettings = false"
      @update:reward-policy-mode="rewardPolicyMode = $event"
      @update:reward-policy-cap="rewardPolicyCap = $event"
      @update:away-policy-input="awayPolicyInput = $event"
      @touch-reward-policy="rewardPolicyTouched = true"
      @touch-away-policy="awayPolicyTouched = true"
      @save-game-settings="saveGameSettings"
    />

    <InviteQrModal
      v-if="inviteTitle"
      :game-key="game.currentGame.value"
      :seat-token="inviteSeatToken || undefined"
      :title="inviteTitle"
      :hint="inviteHint"
      @close="inviteTitle = ''"
    />

    <GameLorebookSelectionDialog
      v-if="showGameLorebooks && game.isGm.value"
      :open="showGameLorebooks"
      :game-key="game.currentGame.value"
      @close="showGameLorebooks = false"
      @changed="game.refresh(true)"
    />

    <RoomPasswordDialog
      v-if="game.isGm.value && showRoomPassword"
      :key="game.currentGame.value"
      :game-key="game.currentGame.value"
      :has-password="Boolean(game.detail.value?.has_room_password)"
      @close="showRoomPassword = false"
      @changed="game.refresh()"
    />
  </main>

  <main v-else class="empty empty-game">
    <section>
      <h1>{{ t('chooseAdventure') }}</h1>
      <p class="muted">{{ t('chooseAdventureHint') }}</p>
      <div class="actions">
        <button class="primary" @click="goBack">{{ t('viewSaves') }}</button>
        <button @click="router.push({ name: 'create' })">{{ t('createAdventure') }}</button>
      </div>
    </section>
  </main>
</template>

<style scoped>
.purchase-quote-panel { display: grid; gap: 6px; margin: 0 0 8px; padding: 10px 12px; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md); background: color-mix(in srgb, var(--df-surface-1) 92%, transparent); }
.purchase-quote-title { margin: 0; font-weight: 600; }
.purchase-quote-row { display: flex; align-items: center; gap: 8px; justify-content: space-between; }
.purchase-quote-body { min-width: 0; }
.purchase-quote-action { flex-shrink: 0; }
/* 房主预览提示条：贴在行动输入框上方，替代原先藏在顶部工具栏的入口 */
.host-preview-notice { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 8px; padding: 8px 12px; border-radius: 8px; border: 1px solid color-mix(in srgb, var(--df-warning, #d9a441) 55%, transparent); background: color-mix(in srgb, var(--df-warning, #d9a441) 12%, transparent); font-size: 13px; line-height: 1.5; }
.host-preview-notice.is-delegating { border-color: color-mix(in srgb, var(--df-interactive, #6fa8dc) 55%, transparent); background: color-mix(in srgb, var(--df-interactive, #6fa8dc) 12%, transparent); }
.host-preview-copy { min-width: 0; }
.host-preview-toggle { flex-shrink: 0; padding: 4px 12px; border-radius: 6px; cursor: pointer; border: 1px solid var(--df-interactive, #6fa8dc); background: var(--df-interactive, #6fa8dc); color: #0d1520; font-weight: 600; }
.host-preview-toggle:hover { filter: brightness(1.08); }
</style>
