<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { NIcon } from 'naive-ui'
import { BookOutline, ChatbubbleEllipsesOutline, ChevronBack, ChevronForward, DiceOutline, KeyOutline, PlayForwardOutline, ShareOutline, ShieldOutline, StatsChartOutline, TerminalOutline } from '@vicons/ionicons5'
import { useRoute, useRouter } from 'vue-router'
import { api, apiBlob, errorMessage as apiErrorMessage, hasAccessToken, isNotFoundError, retryOnRateLimit } from '@/api/client'
import type { BotBindTokenResponse, CharacterCard, CharacterCardsResponse, CharacterListResponse, CharacterPortrait, CharacterSheet, CheckResult, CommandResponse, GameDetail, GmStyle, HealthResponse, JsonObject, LuckDecisionResponse, PendingPayment, Player, PlayerContextResponse, PublicAction, RestActivity, RuleMeta, StoryMode, WorldCandidate, WorldListResponse, WorldTemplatesResponse } from '@/api/types'
import { queryString } from '@/stores/gameContext'
import { isStoredPlayerMember } from '@/utils/joinIdentity'
import { readSeatToken, storeSeatToken } from '@/utils/seatToken'
import { activePeerGameClient } from '@/peer/game/bridge'
import { useGame } from '@/composables/useGame'
import { usePlayReactions } from '@/features/play/usePlayReactions'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useLocale, type Locale } from '@/composables/useLocale'
import { UI_LOCALES, uiLocaleLabel } from '@/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import InviteQrModal from '@/features/play/InviteQrModal.vue'
import RoomPasswordDialog from '@/features/play/RoomPasswordDialog.vue'
import { copyToClipboard } from '@/utils/clipboard'
import { contentLanguageOf, filterByContentLanguage } from '@/utils/contentLanguage'
import { cardAdoptionLocked, characterCardNeedsConversion, characterCardRuleName } from '@/utils/characterCards'
import GameTimeline from '@/components/GameTimeline.vue'
import ThemeToggle from '@/components/ThemeToggle.vue'
import ActionComposer from '@/components/ActionComposer.vue'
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
import PlayStageHeader from '@/features/play/surface/PlayStageHeader.vue'
import PlayUtilityMenu from '@/features/play/surface/PlayUtilityMenu.vue'
import { gameToolsLabel } from '@/features/play/surface/copy'
import CharacterQuickStatus from '@/features/play/surface/CharacterQuickStatus.vue'
import PartyRail from '@/features/play/surface/PartyRail.vue'
import { useDesktopDock } from '@/features/play/surface/useDesktopDock'
import { usePlayDrawerFocus } from '@/features/play/surface/usePlayDrawerFocus'
import { workbenchCopy } from '@/features/play/workbench/copy'
import CombatActionsTool from '@/components/play/CombatActionsTool.vue'
import SequentialActionComposer from './SequentialActionComposer.vue'
import MultiplayerPanel from '@/components/play/MultiplayerPanel.vue'
import MapWorkspace from '@/components/play/MapWorkspace.vue'
import SceneGalleryModal from '@/components/play/SceneGalleryModal.vue'
import CurrentRoundImageModal from '@/components/play/CurrentRoundImageModal.vue'
import { generateCurrentRoundImage } from '@/api/generatedImages'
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
import { resolveRulesetPlayExtension } from '@/features/rulesets/registry'
import { ruleSceneUrl } from '@/composables/useBackgroundImages'
import { fileToBase64, resolveGameSceneImageUrl, revokeSceneImageUrl, sceneImageStyle } from '@/api/sceneImages'
import { useRulesetGameplay } from '@/features/play/useRulesetGameplay'
import { currencyLabel } from '@/utils/ruleSchema'
import { currencyAmountToInputText, currencyEditableUnitLabel } from '@/utils/currency'
import type { CurrencySystem } from '@/utils/currency'
import { buildRewardPolicySave, isEconomyProposalActionable, isNonBlockingPersonalPurchase, nextEconomyProposal } from '@/features/play/economyPrompts'

defineOptions({ name: 'PlayView' })

const BOT_BIND_COMMAND = '\u7ed1\u5b9a'

const route = useRoute(), router = useRouter()
const isPlayer = computed(() => !!(route.query.user || route.query.share))
function goBack() { router.push({ name: 'overview' }) }

const game = useGame()
usePlayReactions(game)
const settings = useSettingsStore()
const toast = useToast()
const { confirm } = useConfirm()
const { locale, setLocale, t } = useLocale()
const help = ref(false), ruleMeta = ref<RuleMeta>({}), preview = ref(false), delegate = ref(false), cards = ref<CharacterCard[]>([]), showCards = ref(false), health = ref<HealthResponse>({ events: [] })
const showKpQuestion = ref(false)
const checkModeTool = ref<{ open: () => void } | null>(null)
const gmToolbar = ref<{ openSection: (section: 'todo' | 'party' | 'scene' | 'rules' | 'settings') => void } | null>(null)
const checkModeStatus = ref({ pendingCount: 0, error: '' })
const aiAttentionCount = ref(0)
const actionRecoveryStatus = ref({ count: 0, message: '' })
const actionComposer = ref<{ focusRecovery: () => void } | null>(null)
const recoveryRefreshToken = ref('')
const resourceRecoveryPanel = ref<{ open: () => void } | null>(null)
const gmToggle = ref<HTMLButtonElement | null>(null)
const utilityMenu = ref<InstanceType<typeof PlayUtilityMenu> | null>(null)
const unresolvedHealthCount = computed(() => (health.value.events || []).filter(event => !event.resolved && !event.ignored).length)
const gmPendingCount = computed(() => (
  checkModeStatus.value.pendingCount
  + pendingCheckDecisions.value.length
  + pendingEconomyCount.value
  + unresolvedHealthCount.value
  + aiAttentionCount.value
  + actionRecoveryStatus.value.count
))
const workspaceCopy = computed(() => workbenchCopy(locale.value))
const worldCandidates = ref<WorldCandidate[]>([]), showWorldSwitch = ref(false)
const showGameSettings = ref(false), showRoomPassword = ref(false)
// 邀请/接管二维码弹窗：title 非空即展示，关闭时置空。链接由弹窗自己按选中的
// 可达地址算（见 InviteQrModal），这里只交代给谁开、开哪一局。
const inviteTitle = ref(''), inviteHint = ref(''), inviteSeatToken = ref('')
const rewardPolicyMode = ref(''), rewardPolicyCap = ref(''), rewardPolicyTouched = ref(false)
const sidebarOpen = ref(false)
const characterDocked = useDesktopDock()
const mobilePanel = ref<'sidebar' | 'controls' | 'party' | ''>('')
const railCollapsed = ref(true)
// Desktop keeps the character and party rails in the three-column layout, but
// both rails still need an explicit collapse affordance.  Mobile uses the
// drawer state instead, so these flags only affect the docked presentation.
const characterSidebarCollapsed = ref(false)
const partyRailCollapsed = ref(false)
// On every docked layout the GM entry belongs above the party rail.  Keeping
// this tied to the reactive dock breakpoint also avoids a stale placement
// when the browser is resized across desktop widths.
const partyRailInline = computed(() => characterDocked.value)
const gmToolsOpen = computed(() => characterDocked.value ? !railCollapsed.value : mobilePanel.value === 'controls')
const gmDrawer = ref<HTMLElement | null>(null)
const { trapTab: trapDrawerTab } = usePlayDrawerFocus(gmToolsOpen, gmDrawer)
const showMap = ref(false)
const showSceneGallery = ref(false)
const showCurrentRoundImage = ref(false)
const currentRoundImageBusy = ref(false)
const economyCard = ref<InstanceType<typeof EconomyProposalCard> | null>(null)
const workbenchOpenedForGame = ref('')
const gmThinking = ref(false)
const storyRecapBusy = ref(false)
const luckBusyId = ref('')
/** 正在把某个席位交给 AI：服务器可能正在为它生成探索行动。 */
const hostingUid = ref('')
const showPortraitEditor = ref(false)
const showCharacterCenter = ref(false)
const characterCenterFocus = ref<'rest'>()
const portraitDraft = ref<CharacterPortrait | null>()
const portraitBusy = ref(false)
const playSceneImageUrl = ref(ruleSceneUrl())
const showSceneImageEditor = ref(false)
const sceneImageDraft = ref<File | null>(null)
const sceneImageDefaultUrl = ref(ruleSceneUrl())
const sceneImageBusy = ref(false)
const showMapBackgroundEditor = ref(false)
const showGameLorebooks = ref(false)
const showPaymentComposer = ref(false)
const composerPayerUid = ref('')
const composerInitialItems = ref<string[]>([])
const composerSelfCheckout = ref(false)
const composerRecipientUid = ref('')
const paymentBusy = ref(false)
function openSidebar() {
  sidebarOpen.value = true
  characterSidebarCollapsed.value = false
  mobilePanel.value = ''
  // The mobile GM rail uses its own expanded flag in addition to the drawer
  // selector.  Close it before opening character status so two fixed panels
  // cannot remain stacked over the story.
  if (!characterDocked.value) railCollapsed.value = true
}
function closeSidebar() { sidebarOpen.value = false }
function toggleCharacterSidebar() {
  if (!characterDocked.value) {
    closeSidebar()
    return
  }
  characterSidebarCollapsed.value = !characterSidebarCollapsed.value
}
function togglePartyRail() { partyRailCollapsed.value = !partyRailCollapsed.value }
function closeControls() {
  mobilePanel.value = ''
  railCollapsed.value = true
  void nextTick(() => {
    if (gmToggle.value) gmToggle.value.focus()
    else utilityMenu.value?.focusTrigger()
  })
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
function toggleRail() { railCollapsed.value = !railCollapsed.value }
// KeepAlive retains the story and drafts; temporary drawers belong to this visit.
onDeactivated(() => {
  railCollapsed.value = true
  mobilePanel.value = ''
  sidebarOpen.value = false
})
function toggleRailPanel() {
  // On phones the drawer is shown by both `mobilePanel` and the expanded
  // rail state.  Clear both pieces of state when the close affordance is
  // pressed; leaving railCollapsed=false would keep the `:not(.collapsed)`
  // drawer visible after mobilePanel is cleared.
  if (mobilePanel.value === 'controls') {
    mobilePanel.value = ''
    if (!characterDocked.value) railCollapsed.value = true
    return
  }
  if (!characterDocked.value) { openMobilePanel('controls'); return }
  toggleRail()
}
function openMobilePanel(panel: 'sidebar' | 'controls' | 'party') {
  if (panel === 'sidebar') { openSidebar(); return }
  sidebarOpen.value = false
  if (panel !== 'controls' && !characterDocked.value) railCollapsed.value = true
  if (panel === 'controls' && railCollapsed.value) toggleRail()
  mobilePanel.value = panel
}
function toggleMobilePanel(panel: 'sidebar' | 'controls' | 'party') {
  if (panel === 'sidebar') {
    if (sidebarOpen.value) closeSidebar()
    else openSidebar()
    return
  }
  if (mobilePanel.value === panel) {
    mobilePanel.value = ''
    if (panel === 'controls' && !characterDocked.value) railCollapsed.value = true
    return
  }
  openMobilePanel(panel)
}
function openMap() {
  mobilePanel.value = ''
  showMap.value = true
}
function refreshMapAfterBackground() {
  void game.refresh(true)
}
function errorMessage(error: unknown): string { return error instanceof Error ? error.message : String(error || t('operationFailed')) }
function openPaymentComposer() {
  const first = game.players.value[0]?.user_id || ''
  composerPayerUid.value = first
  composerRecipientUid.value = first
  composerInitialItems.value = []
  composerSelfCheckout.value = false
  showPaymentComposer.value = true
}
const purchaseQuotes = computed(() => game.detail.value?.pending_purchase_quotes || [])
function quotePlayerName(uid?: string): string {
  return game.players.value.find(player => player.user_id === uid)?.character_name || uid || '—'
}
function openQuoteComposer(quote: { payer_uid: string; target: string; quantity: number }) {
  composerPayerUid.value = quote.payer_uid
  composerRecipientUid.value = quote.payer_uid
  composerInitialItems.value = Array.from(
    { length: Math.max(1, Math.min(8, quote.quantity)) },
    () => quote.target,
  )
  // 玩家只能给自己出价（服务端同样强制）；GM 代开时保持 gm_manual。
  composerSelfCheckout.value = !game.isGm.value && quote.payer_uid === actorId.value
  showPaymentComposer.value = true
}
async function createPaymentProposal(payload: {
  payer_uid: string; recipient_uid: string; amount: number; reason: string; items: string[]
}) {
  if (!game.currentGame.value || !payload.payer_uid || payload.amount < 1) return
  paymentBusy.value = true
  try {
    await api(`/games/${encodeURIComponent(game.currentGame.value)}/payments`, {
      method: 'POST',
      body: JSON.stringify(composerSelfCheckout.value
        ? { ...payload, source: 'player_self' }
        : payload),
    })
    showPaymentComposer.value = false
    await game.refresh(true)
    toast.success(t('paymentProposalCreated'))
  } catch (e: unknown) {
    toast.error(errorMessage(e))
  } finally {
    paymentBusy.value = false
  }
}
function joinNames(names: string[]) { return names.filter(Boolean).join(t('listSeparator')) }
function onLocaleChange(event: Event) { setLocale((event.target as HTMLSelectElement).value as Locale) }

const actorId = computed(() => game.actorId.value || game.player.value?.user_id || '')
const adoptLocked = computed(() => cardAdoptionLocked(
  game.players.value.find(player => player.user_id === actorId.value),
  { isGm: game.isGm.value, delegate: delegate.value },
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
async function refreshRulesetPanels(): Promise<void> {
  rulesetRefreshKey.value += 1
  await game.refresh(true)
  await refreshRulesetGameplay()
}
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
type RulesetTool = 'campaign' | 'combat'
const activeRulesetTool = ref<RulesetTool | ''>('')
const { gameplay: rulesetGameplay, availableActions: rulesetAvailableActions, refresh: refreshRulesetGameplay } = useRulesetGameplay({
  gameKey: game.currentGame,
  viewer: game.userId,
  isGm: game.isGm,
  detail: game.detail,
  stateSignal: game.rulesetStateSignal,
})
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
const showFreeRoll = ref(false)
const canFreeRoll = computed(() => Boolean(game.currentGame.value && game.detail.value?.run_id && actorId.value && !runReadOnly.value))
const freeRollLabel = computed(() => String(locale.value).startsWith('zh') ? '自由掷骰' : 'Free roll')
// 自由规则可能只开启 combat_extension：此时 tools 栏也必须出现，否则「战斗动作」没有入口。
// 同理，仅声明顺序检定/组合技能的非战斗规则（SK-01）与全员可用的自由掷骰也需要工具栏承载入口。
const hasComposerTools = computed(() => hasProfessionalTools.value || canAskKp.value || canFreeRoll.value || hasCombatExtension.value || hasRulesetActionCapability.value)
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
const rulesetToolCopy = computed(() => (
  resolveRulesetPlayExtension(String(game.detail.value?.ruleset_runtime?.id || ''))
    ?.copy(String(locale.value))
  || { menu: 'Ruleset tools', campaign: 'Campaign', combat: 'Combat', title: 'Ruleset tools' }
))
function openRulesetTool(tool: RulesetTool): void {
  activeRulesetTool.value = tool
}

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
const canEditOwnPortrait = computed(() => Boolean(
  actorId.value
  && game.player.value?.user_id === actorId.value
  && (!preview.value || delegate.value),
))
const pendingCheckDecisions = computed(() => pendingPostChecks(game.detail.value))
const revealChecks = computed(() => game.detail.value?.round_check_results || pendingCheckDecisions.value)
const serverJudging = computed(() => game.detail.value?.state === 'active_judgment' && !pendingCheckDecisions.value.length)
const roundJudgmentStuck = computed(() => game.detail.value?.state === 'active_judgment')
// While Luck/Push choices are open, the same GM override closes them with the
// original results (backend: advance force=True) — say so instead of "stuck".
const continueAsFailure = computed(() => roundJudgmentStuck.value && pendingCheckDecisions.value.length > 0)
const showGmThinking = computed(() => gmThinking.value || serverJudging.value)
const runReadOnly = computed(() => game.detail.value?.state === 'ended' || ['preparing', 'ended'].includes(game.detail.value?.run_lifecycle?.status || ''))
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
const gameCode = computed(() => game.currentGame.value ? game.currentGame.value.slice(0, 8) : '')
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

function openPortraitEditor() {
  if (!canEditOwnPortrait.value || !game.player.value) return
  const current = game.player.value.character_sheet?.portrait
  portraitDraft.value = current ? { ...current } : null
  showPortraitEditor.value = true
}

async function savePortrait() {
  if (!canEditOwnPortrait.value || !game.currentGame.value || !actorId.value) return
  portraitBusy.value = true
  try {
    const suffix = hasRulesAwareCharacters.value ? '/profile' : ''
    await api(`/games/${encodeURIComponent(game.currentGame.value)}/character/${encodeURIComponent(actorId.value)}${suffix}`, {
      method: hasRulesAwareCharacters.value ? 'PATCH' : 'PUT',
      body: JSON.stringify({ portrait: portraitDraft.value ? { ...portraitDraft.value } : null }),
    })
    await game.refresh(true)
    showPortraitEditor.value = false
    toast.success(t('avatarSaved'))
  } catch (error: unknown) {
    toast.error(errorMessage(error))
  } finally { portraitBusy.value = false }
}

async function onCharacterCenterSaved(_character?: CharacterSheet, reason?: 'profile' | 'rest') {
  showCharacterCenter.value = false
  await game.refresh(true)
  toast.success(reason === 'rest' ? t('restCompleted') : t('characterProfileSaved'))
}
async function onCharacterCenterRestPending() {
  await game.refresh(true)
}

function openCharacterRest() {
  characterCenterFocus.value = 'rest'
  showCharacterCenter.value = true
  if (!characterDocked.value) mobilePanel.value = ''
}

function openRestNotice(kind: RestActivity['kind']) {
  if (kind === 'short' || kind === 'long') openCharacterRest()
  else resourceRecoveryPanel.value?.open()
}

function openCharacterCenter() {
  characterCenterFocus.value = undefined
  showCharacterCenter.value = true
}

let sceneImageSequence = 0
async function refreshPlaySceneImage() {
  const gameKey = game.currentGame.value
  const fallbackRule = String(game.detail.value?.rule_id || ruleMeta.value.rule_id || '')
  if (!gameKey) return
  const sequence = ++sceneImageSequence
  const resolved = await resolveGameSceneImageUrl(gameKey, fallbackRule)
  if (sequence !== sceneImageSequence) {
    revokeSceneImageUrl(resolved)
    return
  }
  const previous = playSceneImageUrl.value
  playSceneImageUrl.value = resolved
  if (previous !== resolved) revokeSceneImageUrl(previous)
}

async function openSceneImageEditor() {
  if (!game.currentGame.value) return
  sceneImageDraft.value = null
  showSceneImageEditor.value = true
  const previous = sceneImageDefaultUrl.value
  sceneImageDefaultUrl.value = await resolveGameSceneImageUrl(
    game.currentGame.value,
    String(game.detail.value?.rule_id || ruleMeta.value.rule_id || ''),
    true,
  )
  if (previous !== sceneImageDefaultUrl.value) revokeSceneImageUrl(previous)
}

function closeSceneImageEditor() {
  showSceneImageEditor.value = false
  sceneImageDraft.value = null
}

async function saveSceneImage() {
  if (!game.currentGame.value) return
  sceneImageBusy.value = true
  try {
    const payload: Record<string, unknown> = sceneImageDraft.value
      ? { file_data: await fileToBase64(sceneImageDraft.value), file_name: sceneImageDraft.value.name }
      : { use_default: true }
    const result = await api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(game.currentGame.value)}/scene-image`,
      { method: 'POST', body: JSON.stringify(payload) },
    )
    if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
    await game.refresh(true)
    await refreshPlaySceneImage()
    closeSceneImageEditor()
    toast.success(t('sceneImageSaved'))
  } catch (error: unknown) {
    toast.error(errorMessage(error))
  } finally {
    sceneImageBusy.value = false
  }
}

function openMapBackgroundEditor() {
  showMapBackgroundEditor.value = true
}

async function onMapBackgroundSaved() {
  await game.refresh(true)
}

async function onLuckDecision(check: CheckResult, spend: boolean) {
  const checkId = String(check.check_id || '')
  if (!checkId || luckBusyId.value) return
  const accepted = await confirm({
    title: spend ? t('luckSpendConfirmTitle') : t('luckDeclineConfirmTitle'),
    content: spend
      ? t('luckSpendConfirm', { cost: check.luck_cost || 0 })
      : t('luckDeclineConfirm'),
    positiveText: spend ? t('spendLuckForSuccess', { cost: check.luck_cost || 0 }) : t('keepFailure'),
    type: spend ? 'warning' : 'info',
  })
  if (!accepted) return
  luckBusyId.value = checkId
  const resolvingRound = pendingCheckDecisions.value.length === 1
  if (resolvingRound) gmThinking.value = true
  try {
    const result = await api<LuckDecisionResponse>(`/games/${encodeURIComponent(game.currentGame.value)}/checks/${encodeURIComponent(checkId)}/luck`, {
      method: 'POST',
      body: JSON.stringify({ spend }),
    })
    if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
    toast.success(t('luckDecisionSaved'))
    await game.refresh()
  } catch (error: unknown) {
    toast.error(errorMessage(error))
  } finally {
    luckBusyId.value = ''
    if (resolvingRound) gmThinking.value = false
  }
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
async function command(path: string, body: JsonObject = {}) {
  const thinkingCommand = path === 'advance'
  if (thinkingCommand) gmThinking.value = true
  try {
    const r = await api<CommandResponse>(`/games/${encodeURIComponent(game.currentGame.value)}/${path}`, { method: 'POST', body: JSON.stringify(body) })
    if (r.error) { toast.error(r.error); return }
    if (r.forced_waiting?.length) toast.info(t('forcedWaitingToast', { names: r.forced_waiting.join(t('listSeparator')) }))
    // 剧情正文已在时间线/对话区展示，不再用 toast 重复弹出全文
    if (path !== 'advance' && r.narration) toast.success(r.narration)
    else toast.success(t('operationDone'))
    await game.refresh()
  } catch (e: unknown) {
    toast.error(errorMessage(e))
    // 判定失败时后端可能已回滚到行动阶段，立即刷新让"生成中"横幅消失。
    await game.refresh()
  } finally { if (thinkingCommand) gmThinking.value = false }
}

async function onForceAdvance() {
  const failure = continueAsFailure.value
  const accepted = await confirm({
    title: t(failure ? 'gmContinueAsFailureConfirmTitle' : 'gmForceAdvanceConfirmTitle'),
    content: t(failure ? 'gmContinueAsFailureConfirm' : 'gmForceAdvanceConfirm'),
    positiveText: t(failure ? 'gmContinueAsFailure' : 'gmForceAdvance'),
    type: 'warning',
  })
  if (!accepted) return
  await command('advance', { force: true })
}

async function generateStoryRecap() {
  if (storyRecapBusy.value || !game.currentGame.value) return
  storyRecapBusy.value = true
  try {
    const result = await api<{ ok?: boolean; error?: string }>(`/games/${encodeURIComponent(game.currentGame.value)}/story-recap`, {
      method: 'POST',
      body: '{}',
    })
    if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
    toast.success(t('storyRecapGenerated'))
    await game.refresh()
  } catch (error: unknown) {
    toast.error(errorMessage(error))
  } finally {
    storyRecapBusy.value = false
  }
}

async function generateCurrentRoundImageRequest(payload: { prompt: string; round: number; panels: unknown[]; panel_count?: number; use_avatar_references: boolean; combine_avatar_references: boolean }) {
  if (!game.currentGame.value || currentRoundImageBusy.value) return
  currentRoundImageBusy.value = true
  showCurrentRoundImage.value = false
  try {
    const result = await generateCurrentRoundImage(game.currentGame.value, { prompt: payload.prompt, round: payload.round, panels: payload.panels, panelCount: payload.panel_count, useAvatarReferences: payload.use_avatar_references, combineAvatarReferences: payload.combine_avatar_references })
    await game.refresh(true)
    toast.success(t('imageGenerated'))
    if (result.prompt_budget?.adjusted) toast.warning(t('imagePromptAdjusted'))
  } catch (error: unknown) { toast.error(errorMessage(error)) } finally { currentRoundImageBusy.value = false }
}

function onCommand(text: string) { command('gm-command', { command: text }) }
function onPerception(uid: string, text: string) { command('private-message', { user_id: uid, text }) }
function onMode() { command('mode', { solo: !game.detail.value?.solo_mode }) }
function onNarrativePerspective(perspective: 'auto' | 'immersive' | 'third_person') {
  command('settings/narrative-perspective', { perspective })
}
async function onStoryMode(payload: { mode: StoryMode }) {
  if (!game.currentGame.value) return
  try {
    const result = await api<{ ok?: boolean; error?: string }>(`/games/${encodeURIComponent(game.currentGame.value)}/settings/story-mode`, {
      method: 'POST', body: JSON.stringify({ mode: payload.mode }),
    })
    if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
    await game.refresh(true)
    toast.success(t('storyModeSaved'))
  } catch (cause: unknown) { toast.error(errorMessage(cause)) }
}
function onGmStyle(payload: { gm_style: GmStyle | null }) {
  command('settings/gm-style', payload)
}
async function onAdvancementControl(payload: Record<string, string | number>) {
  if (!game.currentGame.value) return
  try {
    const result = await api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(game.currentGame.value)}/advancement/control`,
      { method: 'POST', body: JSON.stringify(payload) },
    )
    if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
    await game.refresh(true)
    toast.success(t('advancementSaved'))
  } catch (cause: unknown) {
    toast.error(errorMessage(cause))
  }
}
async function onAccess() {
  const opening = game.detail.value?.player_access_open === false
  // Reopening a room without a password (e.g. right after an import dropped
  // it) lets anyone holding the link in: make that an explicit choice.
  if (opening && !game.detail.value?.has_room_password && !game.detail.value?.solo_mode) {
    const ok = await confirm({
      title: t('openWithoutPasswordTitle'), content: t('openWithoutPasswordContent'),
      positiveText: t('openWithoutPasswordConfirm'), negativeText: t('cancel'), type: 'warning',
    })
    if (!ok) return
  }
  command('player-access', { open: opening })
}

// 房间级暂离语义：只有 GM 真正改过才提交，避免保存其它设置时把它一并覆盖掉。
const awayPolicyInput = ref<'pause' | 'ai_takeover'>('pause')
const awayPolicyTouched = ref(false)
function openGameSettings() {
  awayPolicyInput.value = game.detail.value?.away_control_policy === 'ai_takeover' ? 'ai_takeover' : 'pause'
  awayPolicyTouched.value = false
  const policy = game.detail.value?.economy_reward_policy || {}
  rewardPolicyMode.value = policy.mode || ''
  rewardPolicyCap.value = policy.auto_reward_cap
    ? currencyAmountToInputText(policy.auto_reward_cap, economyCurrencySystem.value)
    : ''
  // 只有 GM 真正改动了奖励策略字段才提交：detail 未加载或未触碰时提交
  // 会把空 mode 当作“清除本局覆盖”，修改暂离设置就会误重置奖励策略。
  rewardPolicyTouched.value = false
  showGameSettings.value = true
}
async function saveGameSettings() {
  try {
    // 奖励策略仅在 GM 实际改动过时提交；显式选“跟随默认”仍会清除覆盖。
    const rewardSave = buildRewardPolicySave(
      rewardPolicyTouched.value, rewardPolicyMode.value, rewardPolicyCap.value,
      economyCurrencySystem.value,
    )
    if (rewardSave) {
      const rpR = await api<{ ok?: boolean; error?: string }>(`/games/${encodeURIComponent(game.currentGame.value)}/settings/reward-policy`, { method: 'POST', body: JSON.stringify(rewardSave) })
      if (rpR.error || rpR.ok === false) throw new Error(rpR.error || t('settingFailed'))
      if (rewardPolicyMode.value !== '') toast.success(t('rewardPolicySaved'))
    }
    // 暂离语义仅在 GM 实际改动过时提交，理由同上。
    if (awayPolicyTouched.value) {
      const apR = await api<{ ok?: boolean; error?: string }>(`/games/${encodeURIComponent(game.currentGame.value)}/settings/away-control-policy`, { method: 'POST', body: JSON.stringify({ away_control_policy: awayPolicyInput.value }) })
      if (apR.error || apR.ok === false) throw new Error(apR.error || t('settingFailed'))
      toast.success(t('awayPolicySaved'))
    }
    showGameSettings.value = false
    await game.refresh()
  } catch (e: unknown) { toast.error(errorMessage(e)) }
}

async function ensureSettingsLoaded() {
  if (!Object.keys(settings.config).length && !settings.loading) {
    await settings.load().catch(() => undefined)
  }
}

/** 出示加入二维码（含可复制原文）；玩家掏手机扫一下就进，不用转发链接 */
async function invite() {
  await ensureSettingsLoaded()
  inviteSeatToken.value = ''
  inviteHint.value = t('inviteNewCharacterQrHint')
  inviteTitle.value = t('inviteLink')
}

async function copyBotBind() {
  try {
    const r = await api<BotBindTokenResponse & { ok?: boolean; error?: string }>(`/games/${encodeURIComponent(game.currentGame.value)}/bot-bind-token`, { method: 'POST', body: JSON.stringify({ rotate: true }) })
    if (r?.ok === false || !r?.bind_token) throw new Error(r?.error || t('botBindFailed'))
    await copyToClipboard(`${BOT_BIND_COMMAND} ${game.currentGame.value} ${r.bind_token}`)
    toast.success(t('botBindCopied'))
  } catch (e: unknown) { toast.error(errorMessage(e)) }
}

async function openWorldSwitch() {
  try {
    const [templateData, worldData] = await Promise.all([api<WorldTemplatesResponse>('/world-templates'), api<WorldListResponse>('/worlds')])
    const gameLanguage = contentLanguageOf({ language: game.detail.value?.language || locale.value })
    const templates = filterByContentLanguage(templateData.templates || [], gameLanguage)
    const loreWorlds = filterByContentLanguage(worldData.worlds || [], gameLanguage)
    const seen = new Set<string>()
    const candidates: WorldCandidate[] = []
    for (const template of templates) {
      const id = template.world_id || template.id
      if (!id) continue
      seen.add(id)
      candidates.push({ id, name: template.world_name || template.name || id, description: template.description || '', source: t('templateSource'), default_rule: template.default_rule || '', entry_count: undefined })
    }
    for (const w of loreWorlds) {
      const id = w.id || w.world_id
      if (!id || seen.has(id)) continue
      candidates.push({ id, name: w.name || w.world_name || id, description: w.description || '', source: t('lorebookSourceShort'), default_rule: '', entry_count: w.entry_count || 0 })
    }
    worldCandidates.value = candidates
    showWorldSwitch.value = true
  } catch (e: unknown) { toast.error(errorMessage(e)) }
}

async function switchWorld(worldId: string) {
  try {
    const r = await api<{ ok?: boolean; error?: string; world_display_name?: string }>(`/games/${encodeURIComponent(game.currentGame.value)}/switch-world`, { method: 'POST', body: JSON.stringify({ world_id: worldId }) })
    if (r.error || r.ok === false) throw new Error(r.error || t('switchFailed'))
    showWorldSwitch.value = false
    toast.success(t('switchedWorld', { name: r.world_display_name || worldId }))
    await loadPlayContext()
  } catch (e: unknown) { toast.error(errorMessage(e)) }
}

function toggleDelegate() {
  delegate.value = !delegate.value
  router.replace({ query: { ...route.query, delegate: delegate.value ? '1' : undefined } })
}

async function openCards() {
  try {
    const r = await api<CharacterCardsResponse>(`/games/${encodeURIComponent(game.currentGame.value)}/character-cards`)
    cards.value = r.cards || []
    showCards.value = true
  } catch (e: unknown) { toast.error(errorMessage(e)) }
}

// Reset clears the player roster.  Give the GM a direct way back to the
// normal join flow instead of requiring them to copy an invite link first.
function createCharacterForCurrentGame() {
  router.push({ name: 'join', query: { game: game.currentGame.value, share: '1' } })
}

async function selectCard(card: CharacterCard) {
  if (adoptLocked.value) {
    toast.error(t('adoptRequiresGmHint'))
    return
  }
  if (characterCardNeedsConversion(card, ruleMeta.value.rule_id)) {
    toast.error(t('cardRuleMismatchManage'))
    return
  }
  try {
    // The server reads the card from the library by id (classic and rules-aware
    // alike); a player cannot push its own HP / gold / attributes as a "card".
    await api(`/games/${encodeURIComponent(game.currentGame.value)}/character/${encodeURIComponent(actorId.value)}/adopt-card`, {
      method: 'POST',
      body: JSON.stringify({ card_id: String(card.card_id || card.id || '') }),
    })
    showCards.value = false
    await game.refresh()
  } catch (e: unknown) { toast.error(apiErrorMessage(e)) }
}

async function allocateLevelUp(attrs: Record<string, number>) {
  try {
    await api(`/games/${encodeURIComponent(game.currentGame.value)}/character/${encodeURIComponent(actorId.value)}`, { method: 'PUT', body: JSON.stringify({ attributes: attrs }) })
    toast.success(t('attributePointsAllocated'))
    await game.refresh()
  } catch (e: unknown) { toast.error(errorMessage(e)) }
}

async function kick(uid: string) {
  const ok = await confirm({ title: t('kickPlayerTitle'), content: t('kickPlayerContent'), positiveText: t('kickPlayerTitle'), negativeText: t('cancel'), type: 'error' })
  if (!ok) return
  try {
    await api(`/games/${encodeURIComponent(game.currentGame.value)}/character/${encodeURIComponent(uid)}`, { method: 'DELETE' })
    toast.success(t('kicked'))
    await game.refresh()
  } catch (e: unknown) { toast.error(errorMessage(e)) }
}

async function setAway(uid: string, away: boolean) {
  // ai_takeover 房间里"暂离"也会把席位交给 AI：服务器可能立刻替这个角色行动。
  const handsOverToAi = away && String(game.detail.value?.away_control_policy || '') === 'ai_takeover'
  if (handsOverToAi) hostingUid.value = uid
  try {
    const r = await api<{ ok?: boolean; error?: string; character_name?: string }>(
      `/games/${encodeURIComponent(game.currentGame.value)}/players/${encodeURIComponent(uid)}/away`,
      { method: 'POST', body: JSON.stringify({ away }) },
    )
    if (r.error || r.ok === false) throw new Error(r.error || t('statusSwitchFailed'))
    toast.success(t('playerAwayChanged', { name: r.character_name || uid, state: away ? t('away') : t('returned') }))
    await game.refresh()
  } catch (e: unknown) { toast.error(errorMessage(e)) } finally { hostingUid.value = '' }
}

async function setControl(uid: string, mode: 'ai' | 'human') {
  // 交给 AI 时服务器会立刻接管：探索回合会先补行动再推进，权威战斗会直接
  // 走完这个席位的回合，所以请求期间先把"AI 正在接管"显示出来。
  if (mode === 'ai') hostingUid.value = uid
  try {
    const r = await api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(game.currentGame.value)}/players/${encodeURIComponent(uid)}/control`,
      { method: 'POST', body: JSON.stringify({ mode }) },
    )
    if (r.error || r.ok === false) throw new Error(r.error || t('statusSwitchFailed'))
    toast.success(mode === 'ai'
      ? t('controlNowAi')
      : t('controlNowHuman'))
    await game.refresh()
  } catch (e: unknown) { toast.error(errorMessage(e)) } finally { hostingUid.value = '' }
}

// 本次会话里 GM 已拿到的接管凭证（只在内存里）：再次打开同一席位的链接直接复用，
// 不会因为多点一次就把玩家踢下线。
const takeoverTokens = new Map<string, string>()
const controlLinkBusyUid = ref('')

async function openMemberControlLink(uid: string) {
  if (!game.isGm.value || controlLinkBusyUid.value) return
  controlLinkBusyUid.value = uid
  try { await copyLink(uid) }
  finally { controlLinkBusyUid.value = '' }
}

async function issueTakeoverToken(uid: string, rotate: boolean, check = ''): Promise<string> {
  const r = await api<{ seat_token: string }>(
    `/games/${encodeURIComponent(game.currentGame.value)}/players/${encodeURIComponent(uid)}/seat-token`,
    { method: 'POST', body: JSON.stringify(check ? { rotate, check } : { rotate }) },
  )
  return r.seat_token
}

/**
 * 单个玩家的接管链接：同样走二维码弹窗。链接带的是该席位的凭证，不是公开 uid。
 * 席位还没有凭证时直接签发；已有凭证（链接在别的设备上）时，重新生成会让那台
 * 设备下线，所以必须由 GM 明确确认。
 */
async function copyLink(uid: string) {
  await ensureSettingsLoaded()
  const cacheKey = `${game.currentGame.value}\u0000${uid}`
  // The cached link is re-validated on every open: another GM device may have
  // reissued it since. A current one comes back unchanged; a stale one is
  // treated like any seat in use and only reissued after confirmation.
  const cached = takeoverTokens.get(cacheKey) || ''
  let token = ''
  try {
    token = await issueTakeoverToken(uid, false, cached)
  } catch (e: unknown) {
    if ((e as { code?: string })?.code !== 'SEAT_TOKEN_EXISTS') {
      toast.error(errorMessage(e))
      return
    }
    takeoverTokens.delete(cacheKey)
    if (cached) toast.warning(t('seatLinkStale'))
    const ok = await confirm({
      title: t('seatLinkReissueTitle'),
      content: t('seatLinkReissueContent'),
      positiveText: t('seatLinkReissueConfirm'),
      negativeText: t('cancel'),
      type: 'warning',
    })
    if (!ok) return
    try {
      token = await issueTakeoverToken(uid, true)
    } catch (rotateError: unknown) {
      toast.error(errorMessage(rotateError))
      return
    }
  }
  takeoverTokens.set(cacheKey, token)
  inviteSeatToken.value = token
  inviteHint.value = t('controlLinkQrHint')
  inviteTitle.value = t('controlLink')
}

function onEdit(uid: string) {
  router.push({ name: 'characters', query: { edit_user: uid, game: game.currentGame.value } })
}

async function resolveHealth(id: string, action: string) {
  await api(`/games/${encodeURIComponent(game.currentGame.value)}/health/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: '{}' })
  health.value = await api(`/games/${encodeURIComponent(game.currentGame.value)}/health`)
}

const pendingPay = ref<PendingPayment | null>(null)
const payResolving = ref(false)
const dismissedPaymentIds = ref<Set<string>>(new Set())
const economyCurrencyName = computed(() => currencyLabel(ruleMeta.value))
const economyCurrencySystem = computed<CurrencySystem | null>(() => ruleMeta.value.currency_system || null)
const economyEditableUnitSuffix = computed(() => {
  // 奖励上限输入按可编辑单位解析（rate=3 等结构回退 base unit），标签必须一致。
  const name = currencyEditableUnitLabel(economyCurrencySystem.value)
  return name ? `（${name}）` : ''
})
const economyProposalList = computed(() => game.detail.value?.economy_proposals || [])
const actionableEconomyProposals = computed(() => economyProposalList.value.filter(proposal => (
  isEconomyProposalActionable(
    proposal,
    actorId.value,
    String(game.detail.value?.gm_uid || ''),
  )
)))
const pendingEconomyCount = computed(() => actionableEconomyProposals.value.length)

watch(actionableEconomyProposals, (list) => {
  const activeIds = new Set(list.map(item => String(item.id || item.payment_id || '')).filter(Boolean))
  const currentId = String(pendingPay.value?.id || pendingPay.value?.payment_id || '')
  if (currentId && !activeIds.has(currentId)) pendingPay.value = null
  dismissedPaymentIds.value = new Set(
    [...dismissedPaymentIds.value].filter(id => activeIds.has(id)),
  )
  const mine = nextEconomyProposal(
    list,
    actorId.value,
    String(game.detail.value?.gm_uid || ''),
    dismissedPaymentIds.value,
  )
  const mineId = String(mine?.id || mine?.payment_id || '')
  if (mine && (!pendingPay.value || currentId !== mineId)) pendingPay.value = mine
}, { immediate: true, deep: true })

function economyPlayerName(uid?: string): string {
  if (!uid) return '—'
  return game.players.value.find(player => player.user_id === uid)?.character_name || uid
}

function postponePendingPay() {
  const id = String(pendingPay.value?.id || pendingPay.value?.payment_id || '')
  if (id) dismissedPaymentIds.value = new Set([...dismissedPaymentIds.value, id])
  pendingPay.value = null
}

function pendingEconomyDismissLabel(proposal: PendingPayment): string {
  return isNonBlockingPersonalPurchase(proposal) ? t('economyPostpone') : t('economyViewLater')
}

function pendingEconomyHelp(proposal: PendingPayment): string {
  if (isNonBlockingPersonalPurchase(proposal)) return t('economyPersonalPurchaseHelp')
  return proposal.kind === 'reward'
    ? t('economyRewardHelp')
    : t('gmPaymentHelp')
}

function reopenPendingEconomy() {
  const proposal = actionableEconomyProposals.value[0]
  if (!proposal) return
  const id = String(proposal.id || proposal.payment_id || '')
  if (id) {
    const next = new Set(dismissedPaymentIds.value)
    next.delete(id)
    dismissedPaymentIds.value = next
  }
  pendingPay.value = proposal
  void nextTick(() => economyCard.value?.focus())
}

function focusStoryDecision() {
  const timeline = document.querySelector<HTMLElement>('[data-testid="timeline"]')
  timeline?.scrollTo({ top: timeline.scrollHeight, behavior: 'smooth' })
}

async function resolvePay(accepted: boolean) {
  const p = pendingPay.value
  if (!p || !p.id || payResolving.value) return
  payResolving.value = true
  try {
    const result = await api<{ committed?: boolean; awaiting_uids?: string[] }>(`/games/${encodeURIComponent(game.currentGame.value)}/payments/${encodeURIComponent(p.id)}`, { method: 'POST', body: JSON.stringify({ accepted }) })
    const resolvedId = String(p.id || p.payment_id || '')
    if (resolvedId) {
      const next = new Set(dismissedPaymentIds.value)
      next.delete(resolvedId)
      dismissedPaymentIds.value = next
    }
    pendingPay.value = null
    await game.refresh()
    toast.success(accepted && result.committed === false
      ? t('economyApprovalRecorded')
      : accepted
      ? (p.kind === 'reward' ? t('economyRewardApproved') : t('paid'))
      : (p.kind === 'reward' ? t('economyRewardRejected') : t('paymentRejected')))
  } catch (e: unknown) {
    toast.error(errorMessage(e))
    // 刷新 detail：若后端已自动取消该支付（如金币不足），pending 消失后 watch 不再重弹
    pendingPay.value = null
    await game.refresh().catch(() => undefined)
  } finally {
    payResolving.value = false
  }
}

async function lifecycle(action: string) {
  const ok = await confirm({
    title: action === 'reset' ? t('resetCurrentProgress') : t('restartCurrentGame'),
    content: action === 'reset' ? t('resetCurrentContent') : t('restartCurrentContent'),
    positiveText: action === 'reset' ? t('resetProgress') : t('restartGameAction'), negativeText: t('cancel'), type: 'warning',
  })
  if (!ok) return
  await command(action)
}

async function exportSave() {
  try {
    const response = await apiBlob(`/games/${encodeURIComponent(game.currentGame.value)}/export`)
    const blob = await response.blob(), url = URL.createObjectURL(blob), link = document.createElement('a')
    link.href = url; link.download = `${game.detail.value?.world_name || 'save'}.json`; link.click()
    URL.revokeObjectURL(url)
    toast.success(t('saveExported'))
  } catch (e: unknown) { toast.error(errorMessage(e)) }
}

function onLoreClick(name: string) {
  toast.info(t('sceneToast', { name }))
}

function syncPlayRoute() {
  if (route.name === 'play' && game.currentGame.value && !route.query.game) {
    router.replace({ name: 'play', query: { ...route.query, game: game.currentGame.value } })
  }
}

/**
 * A share-link player acts through its seat token. A player who joined before
 * seat tokens existed still has a session bound to the seat: claim that seat's
 * first token once. If the seat already has a credential elsewhere (or this
 * session is not bound), only a GM link can bring this device back in.
 */
async function ensureSeatToken(): Promise<boolean> {
  const gk = game.currentGame.value
  if (!gk || hasAccessToken() || activePeerGameClient()) return true
  if (!route.query.user && !route.query.share) return true
  if (readSeatToken(gk)) return true
  try {
    const r = await retryOnRateLimit(() => api<{ seat_token: string }>(
      `/games/${encodeURIComponent(gk)}/seat-token/claim`,
      { method: 'POST', body: '{}' },
    ))
    storeSeatToken(gk, r.seat_token)
    return true
  } catch {
    localStorage.removeItem('trpg_play_user_' + gk)
    router.replace({ name: 'join', query: { game: gk, share: '1', notice: 'seat' } })
    return false
  }
}

async function loadPlayContext() {
  if (!game.currentGame.value) return
  syncPlayRoute()
  // Shared player links without a user query belong on the character creation flow.
  if (route.query.share && !route.query.user && !hasAccessToken()) {
    router.replace({ name: 'join', query: { game: game.currentGame.value, share: '1' } })
    return
  }
  // A player may return to a previously bookmarked /play URL after joining
  // through the connection flow.  Restore the local player identity before
  // loading actions; otherwise requests have no user query and the backend
  // correctly rejects them as "not joined".
  let memberValidated = false
  if (!route.query.user && !hasAccessToken()) {
    const storedUid = localStorage.getItem('trpg_play_user_' + game.currentGame.value) || ''
    if (storedUid) {
      try {
        const d = await api<GameDetail>(`/games/${encodeURIComponent(game.currentGame.value)}`)
        if (isStoredPlayerMember(d, storedUid)) {
          memberValidated = true
          // Fall through to the normal load below instead of returning, so
          // ruleMeta / player-context / health load with the restored identity.
          await router.replace({ name: 'play', query: { ...route.query, game: game.currentGame.value, user: storedUid, share: '1' } })
        }
      } catch {
        // Keep the existing page if the identity check is temporarily unavailable.
      }
    }
  }
  // 被踢/身份过期的玩家直连 play 链接时，SSE 与私聊接口会持续 403「未加入本局」。
  // 先独立校验一次成员资格（不依赖 refresh，因其 private-log 403 会中断整组请求），
  // 失效则清掉本地身份缓存，送回加入页走重新加入（GM 有 access_token，不受影响）。
  const linkUid = queryString(route.query.user)
  if (linkUid && !hasAccessToken() && !memberValidated) {
    try {
      const d = await api<GameDetail>(`/games/${encodeURIComponent(game.currentGame.value)}`)
      if (!isStoredPlayerMember(d, linkUid)) {
        localStorage.removeItem('trpg_play_user_' + game.currentGame.value)
        router.replace({ name: 'join', query: { game: game.currentGame.value, share: '1' } })
        return
      }
    } catch {
      // 校验请求本身失败（网络抖动/后端重启）：保持旧行为留在本页，下次刷新重试。
    }
  }
  if (!(await ensureSeatToken())) return
  if (!route.query.user) {
    try {
      await retryOnRateLimit(() => api(`/games/${encodeURIComponent(game.currentGame.value)}/claim-gm`, { method: 'POST', body: '{}' }))
    } catch (e: unknown) {
      if (!isNotFoundError(e)) game.error.value = errorMessage(e)
    }
  }
  await game.refresh()
  if (!game.currentGame.value) return
  game.connect()
  try {
    const healthRequest: Promise<HealthResponse> = game.isGm.value ? api<HealthResponse>(`/games/${encodeURIComponent(game.currentGame.value)}/health?include_resolved=true`) : Promise.resolve({ events: [] })
    const [chars, context, h] = await Promise.all([
      api<CharacterListResponse>(`/games/${encodeURIComponent(game.currentGame.value)}/characters`),
      api<PlayerContextResponse>(`/games/${encodeURIComponent(game.currentGame.value)}/player-context`).catch(() => ({ preview: false })),
      healthRequest,
    ])
    ruleMeta.value = {
      ...(chars.rule_meta || {}),
      attributes: (chars.rule_attrs || []).map(a => ({ key: a.key, name: a.name, name_en: a.name_en, min: a.min, max: a.max })),
      rule_special_stats: chars.rule_special_stats || [],
    }
    health.value = h
    preview.value = !!context.preview
    delegate.value = route.query.delegate === '1'
  } catch (e: unknown) {
    toast.error(errorMessage(e))
  }
}

onMounted(() => {
  loadPlayContext()
  ensureSettingsLoaded()
  window.addEventListener('keydown', onPlayKeydown)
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
    if (mobileWorkbench) mobilePanel.value = 'controls'
    await nextTick()
    if (String(game.currentGame.value || '') !== targetGame || route.query.workbench !== '1') return
    gmToolbar.value?.openSection('todo')
    if (mobileWorkbench) mobilePanel.value = 'controls'
  },
  { immediate: true },
)
watch(() => game.currentGame.value, (next, prev) => {
  if (next && next !== prev) loadPlayContext()
})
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
  sceneImageSequence += 1
  revokeSceneImageUrl(playSceneImageUrl.value)
  revokeSceneImageUrl(sceneImageDefaultUrl.value)
})

function onPlayKeydown(event: KeyboardEvent) {
  if (event.defaultPrevented || document.querySelector('[role="dialog"][aria-modal="true"]')) return
  trapDrawerTab(event)
  if (event.key === 'Escape') {
    closeSidebar()
    if (gmToolsOpen.value) closeControls()
    else if (mobilePanel.value) mobilePanel.value = ''
  }
}
</script>

<template>
  <main
    v-if="game.currentGame.value"
    class="play-page play-page-immersive"
    :class="{ 'play-workbench-mode': route.query.workbench === '1' }"
    :style="sceneImageStyle(playSceneImageUrl)"
  >
    <header class="topbar play-hud">
      <div class="play-hud-main">
        <button v-if="!isPlayer" class="icon play-back" :title="t('backToOverview')" @click="goBack">←</button>
        <div class="play-titleblock">
          <span class="play-eyebrow">{{ roleLabel }} · {{ tableMode }}</span>
          <h1>{{ game.detail.value?.world_name || 'DiceFrame' }}</h1>
        </div>
      </div>
      <div class="play-hud-stats" :aria-label="t('gameStatus')">
        <span class="hud-stat"><strong>{{ stateLabel }}</strong><small>{{ t('status') }}</small></span>
        <span class="hud-stat"><strong>{{ progressLabel }}</strong><small>{{ t('progress') }}</small></span>
        <span v-if="gameCode" class="hud-stat"><strong>{{ gameCode }}</strong><small>{{ t('save') }}</small></span>
      </div>
      <div class="toolbar play-toolbar">
        <span v-if="game.loading.value" class="busy">{{ t('updating') }}</span>
        <button
          v-if="pendingEconomyCount && !pendingPay"
          class="play-economy-pending"
          @click="reopenPendingEconomy"
        >{{ t('economyPendingAction', { count: pendingEconomyCount }) }}</button>
        <button
          v-if="game.isGm.value && !game.players.value.length"
          class="play-economy-pending"
          @click="createCharacterForCurrentGame"
        >{{ t('createCharacterAndEnter') }}</button>
        <label v-if="isPlayer" class="locale-select play-locale-select">
          <span>{{ t('language') }}</span>
          <select :value="locale" @change="onLocaleChange">
            <option v-for="code in UI_LOCALES" :key="code" :value="code">{{ uiLocaleLabel(code) }}</option>
          </select>
        </label>
        <button class="play-secondary-action" @click="openSidebar">{{ t('characters') }}</button>
        <button v-if="(!characterDocked || !partyRailInline) && game.isGm.value" ref="gmToggle" class="play-gm-toggle" data-testid="play-gm-toggle" :aria-expanded="gmToolsOpen" @click="toggleRailPanel">
          {{ workspaceCopy.title }}<span v-if="gmPendingCount" class="gm-task-count">{{ gmPendingCount }}</span>
        </button>
        <button class="play-secondary-action play-map-action" @click="openMap">{{ t('mapTitle') }}</button>
        <PlayUtilityMenu ref="utilityMenu" :key="game.currentGame.value" :label="gameToolsLabel(locale)">
          <button v-if="!characterDocked" @click="openSidebar">{{ t('characters') }}</button>
          <button v-if="!characterDocked" @click="openMap">{{ t('mapTitle') }}</button>
          <button v-if="!characterDocked" @click="toggleMobilePanel('party')">{{ workspaceCopy.party }}</button>
          <button class="play-secondary-action play-character-cards-action" @click="openCards">{{ t('sharedCharacterLibrary') }}</button>
          <button class="play-secondary-action" @click="showSceneGallery = true">{{ t('sceneGallery') }}</button>
          <button class="play-secondary-action" @click="help = true">{{ t('help') }}</button>
          <button class="play-secondary-action play-refresh" @click="game.refresh()">{{ t('refresh') }}</button>
        </PlayUtilityMenu>
        <ThemeToggle v-if="isPlayer" />
      </div>
    </header>

    <div v-if="game.error.value" class="error-banner" :role="game.accessClosed.value ? 'alert' : undefined">
      {{ game.error.value }}
      <button v-if="game.accessClosed.value" class="play-secondary-action" @click="game.retryAccess()">{{ t('retry') }}</button>
    </div>
    <div v-else-if="!game.detail.value" class="play-loading">
      <span class="spinner"></span>
      <h2>{{ t('enteringTable') }}</h2>
      <p>{{ t('syncingTable') }}</p>
    </div>

    <div
      v-if="game.detail.value"
      class="play-layout"
      :class="{
        'no-console': !game.isGm.value && game.detail.value.solo_mode !== false,
        'rail-collapsed': railCollapsed,
        'character-sidebar-collapsed': characterSidebarCollapsed,
        'party-rail-collapsed': partyRailCollapsed,
      }"
    >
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
          :portrait-editable="canEditOwnPortrait"
          :show-advanced-center="hasRulesAwareCharacters"
          @lore-click="onLoreClick"
          @open-map="openMap"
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

      <KpQuestionDialog
        v-if="showKpQuestion && canAskKp"
        :game-key="game.currentGame.value"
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
        @close="showCharacterCenter = false"
      >
        <RulesetCharacterCenterHost
          :runtime-id="String(game.detail.value.ruleset_runtime?.id || '')"
          :character="game.player.value.character_sheet || {}"
          target="game"
          :rule-id="String(ruleMeta.rule_id || game.detail.value.rule_id || '')"
          :language="String(locale)"
          :game-key="game.currentGame.value"
          :user-id="actorId"
          :rest-session="game.detail.value.rest_session"
          :is-gm="game.isGm.value"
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
        @open-map="openMap"
      />

      <section class="play-main" data-testid="play-chat">
        <CharacterQuickStatus :player="game.player.value" :rule-meta="ruleMeta" @open="openSidebar" />
        <PlayStageHeader compact-on-mobile table-layout :title="sceneTitle" :subtitle="`${tableMode} · ${stateLabel}`"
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
          v-if="directorProposal"
          :proposal="directorProposal"
          :is-gm="game.isGm.value"
          @open-campaign="openRulesetTool('campaign')"
          @open-combat="openRulesetTool('combat')"
        />

        <!-- 规则运行时自带的声明式面板：插件无法携带 Vue 组件，命刻/机会/冲突
             步骤这类专属信息只能以节点形式下发，由统一渲染器呈现。 -->
        <RulesetPanels
          :game-key="game.currentGame.value"
          :panels="rulesetGameplay?.panels"
          @refresh="refreshRulesetPanels"
        />

        <GameTimeline
          :log="game.log.value"
          :live="game.detail.value.multiplayer?.submitted_actions || []"
          :players="game.players.value"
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

        <div v-if="tableNotice" class="table-notice notice">{{ tableNotice }}</div>
        <p v-if="tokenBudgetHint" class="token-budget-hint" aria-live="polite">{{ tokenBudgetHint }}</p>

        <TableTalkFeed :exchanges="game.tableTalk.value" />

        <RunFinalePanel v-if="runReadOnly"
          :game-key="game.currentGame.value" :revision="`${game.detail.value.run_lifecycle?.status}:${game.detail.value.run_lifecycle?.id}:${game.detail.value.run_lifecycle?.revision || 0}`" :lifecycle-status="game.detail.value.run_lifecycle?.status" :is-gm="false" />
        <CombatMessageComposer
          v-else-if="rulesetCombatActive && rulesetGameplay"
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
            <div v-if="hasComposerTools" class="ruleset-context-tools" :aria-label="rulesetToolCopy.menu">
              <button
                v-if="canFreeRoll"
                class="free-roll-tool-trigger"
                data-testid="free-roll-trigger"
                type="button"
                :title="freeRollLabel"
                :aria-label="freeRollLabel"
                @click="showFreeRoll = true"
              ><NIcon :component="DiceOutline" /><span>{{ freeRollLabel }}</span></button>
              <button
                v-if="canAskKp"
                class="kp-question-tool-trigger"
                type="button"
                :title="t('kpQuestionHint')"
                :aria-label="t('kpQuestionAction')"
                @click="showKpQuestion = true"
              ><NIcon :component="ChatbubbleEllipsesOutline" /><span>{{ t('kpQuestionAction') }}</span></button>
              <CombatActionsTool
                :detail="game.detail.value"
                :game-key="game.currentGame.value"
                :self-uid="game.actorId.value"
                :is-gm="game.isGm.value"
                @changed="game.refresh(true)"
              />
              <SequentialActionComposer
                v-if="hasSequentialActionCapability"
                :game-key="game.currentGame.value"
                :actor-id="actorId"
                :actions="rulesetAvailableActions"
                :sequential-checks="Boolean(game.detail.value?.ruleset_runtime?.capabilities?.sequential_checks)"
                :composite-action="Boolean(game.detail.value?.ruleset_runtime?.capabilities?.composite_action)"
                @changed="refreshRulesetPanels"
              />
              <button
                v-if="hasCampaignGuidance"
                class="campaign-tool-trigger"
                data-testid="dnd5e-campaign-tool"
                type="button"
                :title="rulesetToolCopy.campaign"
                :aria-label="rulesetToolCopy.campaign"
                @click="openRulesetTool('campaign')"
              ><NIcon :component="BookOutline" /><span>{{ rulesetToolCopy.campaign }}</span></button>
              <button
                v-if="hasAuthoritativeCombat"
                class="combat-tool-trigger"
                data-testid="dnd5e-combat-tool"
                type="button"
                :title="rulesetToolCopy.combat"
                :aria-label="rulesetToolCopy.combat"
                @click="openRulesetTool('combat')"
              ><NIcon :component="ShieldOutline" /><span>{{ rulesetToolCopy.combat }}</span></button>
            </div>
          </template>
        </CombatMessageComposer>

        <ActionComposer
          v-else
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
            <div v-if="hasComposerTools" class="ruleset-context-tools" :aria-label="rulesetToolCopy.menu">
              <button
                v-if="canFreeRoll"
                class="free-roll-tool-trigger"
                data-testid="free-roll-trigger"
                type="button"
                :title="freeRollLabel"
                :aria-label="freeRollLabel"
                @click="showFreeRoll = true"
              ><NIcon :component="DiceOutline" /><span>{{ freeRollLabel }}</span></button>
              <button
                v-if="canAskKp"
                class="kp-question-tool-trigger"
                type="button"
                :title="t('kpQuestionHint')"
                :aria-label="t('kpQuestionAction')"
                @click="showKpQuestion = true"
              ><NIcon :component="ChatbubbleEllipsesOutline" /><span>{{ t('kpQuestionAction') }}</span></button>
              <CombatActionsTool
                :detail="game.detail.value"
                :game-key="game.currentGame.value"
                :self-uid="game.actorId.value"
                :is-gm="game.isGm.value"
                @changed="game.refresh(true)"
              />
              <SequentialActionComposer
                v-if="hasSequentialActionCapability"
                :game-key="game.currentGame.value"
                :actor-id="actorId"
                :actions="rulesetAvailableActions"
                :sequential-checks="Boolean(game.detail.value?.ruleset_runtime?.capabilities?.sequential_checks)"
                :composite-action="Boolean(game.detail.value?.ruleset_runtime?.capabilities?.composite_action)"
                @changed="refreshRulesetPanels"
              />
              <button
                v-if="hasCampaignGuidance"
                class="campaign-tool-trigger"
                data-testid="dnd5e-campaign-tool"
                type="button"
                :title="rulesetToolCopy.campaign"
                :aria-label="rulesetToolCopy.campaign"
                @click="openRulesetTool('campaign')"
              ><NIcon :component="BookOutline" /><span>{{ rulesetToolCopy.campaign }}</span></button>
              <button
                v-if="hasAuthoritativeCombat"
                class="combat-tool-trigger"
                data-testid="dnd5e-combat-tool"
                type="button"
                :title="rulesetToolCopy.combat"
                :aria-label="rulesetToolCopy.combat"
                @click="openRulesetTool('combat')"
              ><NIcon :component="ShieldOutline" /><span>{{ rulesetToolCopy.combat }}</span></button>
            </div>
          </template>
        </ActionComposer>
      </section>

      <PartyRail
        v-show="characterDocked || mobilePanel === 'party'"
        class="play-party-dock"
        :aria-hidden="!characterDocked && mobilePanel !== 'party'"
        :inert="(!characterDocked && mobilePanel !== 'party') || undefined"
        :class="{ 'party-rail--collapsed': characterDocked && partyRailCollapsed, 'gm-tools-open': characterDocked && gmToolsOpen, 'mobile-open': mobilePanel === 'party' }"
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
            v-if="partyRailInline && game.isGm.value"
            ref="gmToggle"
            class="play-gm-toggle party-rail__gm-toggle"
            data-testid="play-gm-toggle"
            :aria-expanded="gmToolsOpen"
            type="button"
            @click="toggleRailPanel"
          >
            <NIcon :component="TerminalOutline" size="15" />
            <span class="party-rail__gm-label">{{ workspaceCopy.title }}</span>
            <span v-if="gmPendingCount" class="gm-task-count">{{ gmPendingCount }}</span>
          </button>
          <button
            class="party-rail__toggle"
            type="button"
            :aria-expanded="characterDocked ? !partyRailCollapsed : true"
            :title="!characterDocked ? t('close') : partyRailCollapsed ? t('expandSidebar') : t('collapseSidebar')"
            :aria-label="!characterDocked ? t('close') : partyRailCollapsed ? t('expandSidebar') : t('collapseSidebar')"
            @click="characterDocked ? togglePartyRail() : mobilePanel = ''"
          >
            <NIcon :component="characterDocked && partyRailCollapsed ? ChevronBack : ChevronForward" size="16" />
          </button>
        </template>
        <template #membersActions>
          <div v-if="game.isGm.value" class="party-rail__access-actions">
            <button class="party-rail__invite" data-testid="play-invite-player" type="button" @click="invite">
              <NIcon :component="ShareOutline" size="15" />
              <span>{{ t('invitePlayer') }}</span>
            </button>
            <button data-testid="play-room-password" type="button" @click="showRoomPassword = true">
              <NIcon :component="KeyOutline" size="15" />
              <span>{{ t('roomPassword') }}</span>
            </button>
          </div>
        </template>
        <template #actions>
          <PartyActions
            :game-key="game.currentGame.value" :detail="game.detail.value" :players="game.players.value" :player="game.player.value"
            :actor-id="actorId" :is-gm="game.isGm.value" :preview="preview" :delegate="delegate"
            @rest="openCharacterRest"
          />
          <RestNotifications
            :game-key="game.currentGame.value" :run-id="String(game.detail.value.run_id || '')"
            :actor-id="actorId" :activity="game.detail.value.rest_activity || []"
            @open-rest="openRestNotice"
          />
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
        :class="{ collapsed: railCollapsed, 'mobile-open': mobilePanel === 'controls' }"
      >
        <button class="rail-toggle" @click="toggleRailPanel" :title="mobilePanel === 'controls' ? t('close') : railCollapsed ? t('expandGmControls') : t('collapseGmControls')">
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
          :pending-count="gmPendingCount"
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
          @cards="openCards"
          @world-switch="openWorldSwitch"
          @lorebooks="showGameLorebooks = true"
          @game-settings="openGameSettings"
          @scene-image="openSceneImageEditor"
          @map-background="openMapBackgroundEditor"
          @payment="openPaymentComposer"
          @generate-current-round="showCurrentRoundImage = true"
          @refresh="game.refresh"
        >
          <template #todo>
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
            <button v-if="unresolvedHealthCount" type="button" class="gm-task-link" @click="gmToolbar?.openSection('rules')">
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
          <template #party>
            <MultiplayerPanel
              v-if="game.detail.value.solo_mode === false"
              :players="game.players.value"
              :detail="game.detail.value"
              :current-user-id="actorId"
              :hosting-uid="hostingUid"
              @open-character-center="openCharacterRest"
            />

            <AISeatsPanel
              :game-key="game.currentGame.value" :run-id="String(game.detail.value.run_id || '')"
              :round="game.detail.value.round_number"
              @attention="aiAttentionCount = $event"
              :players="game.players.value" :is-gm="game.isGm.value" :preview="preview"
              @changed="game.refresh(true)" @set-control="setControl"
            />
          </template>
          <template #rules>
            <HealthPanel v-if="game.isGm.value" :health="health" :detail="game.detail.value" :is-gm="game.isGm.value" @resolve="resolveHealth" />
          </template>
        </GmToolbar>
      <section
        v-if="purchaseQuotes.length"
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

      </aside>
      <button
        v-if="!characterDocked && !sidebarOpen && !mobilePanel"
        type="button"
        class="mobile-drawer-trigger mobile-drawer-trigger-left"
        data-testid="play-character-toggle"
        :aria-label="t('mobileStatusLabel')"
        :title="t('mobileStatusLabel')"
        @click="openSidebar"
      ><NIcon :component="StatsChartOutline" /></button>
      <div
        v-if="!characterDocked && mobilePanel === 'controls'"
        class="play-drawer-backdrop"
        aria-hidden="true"
      />
      <button
        v-else-if="!characterDocked && (mobilePanel || sidebarOpen)"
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
      v-if="showMap"
      :map="game.map.value"
      :current-scene="game.detail.value?.scene"
      @close="showMap = false"
    />
    <SceneGalleryModal
      v-if="showSceneGallery"
      open
      :game-key="game.currentGame.value || ''"
      :is-gm="game.isGm.value"
      @close="showSceneGallery = false"
      @background-saved="refreshMapAfterBackground"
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

    <div v-if="showCards" class="modal" @click.self="showCards = false">
      <section class="dialog">
        <header><h2>{{ t('sharedCharacterLibrary') }}</h2><button @click="showCards = false">×</button></header>
        <p v-if="adoptLocked" class="muted adopt-locked-hint">{{ t('adoptRequiresGmHint') }}</p>
        <p v-else>{{ t('replaceCharacterHint') }}</p>
        <button v-for="c in cards" :key="c.character_name" class="card-choice" :disabled="adoptLocked" @click="selectCard(c)">
          <strong>{{ c.character_name }}</strong><span>{{ characterCardRuleName(c, t('unboundRule')) }} · {{ c.race }} · {{ c.class }}</span>
        </button>
        <p v-if="!cards.length" class="muted">{{ t('emptyCharacterLibrary') }}</p>
      </section>
    </div>

    <div v-if="showWorldSwitch" class="modal" @click.self="showWorldSwitch = false">
      <section class="dialog world-switch-dialog">
        <header><h2>{{ t('switchWorldTitle') }}</h2><button @click="showWorldSwitch = false">×</button></header>
        <p>{{ t('currentWorldBinding', { id: game.detail.value?.world_id || t('notBound') }) }}</p>
        <div class="world-switch-list">
          <button
            v-for="w in worldCandidates"
            :key="w.id"
            class="world-choice"
            :class="{ active: w.id === game.detail.value?.world_id }"
            @click="switchWorld(w.id)"
          >
            <strong>{{ w.name }}</strong>
            <span>{{ w.source }}<template v-if="w.default_rule"> · {{ w.default_rule }}</template><template v-if="w.entry_count !== undefined"> · {{ t('entriesCount', { count: w.entry_count }) }}</template></span>
            <small>{{ w.description || w.id }}</small>
          </button>
          <p v-if="!worldCandidates.length" class="muted">{{ t('noWorldCandidates') }}</p>
        </div>
      </section>
    </div>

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

    <Modal v-if="game.isGm.value && showGameSettings" :title="t('gameSettings')" @close="showGameSettings = false">
        <label>{{ t('rewardPolicyMode') }}
          <select v-model="rewardPolicyMode" @change="rewardPolicyTouched = true">
            <option value="">{{ t('rewardPolicyFollowDefault') }}</option>
            <option value="auto_small_cash">{{ t('rewardPolicyAutoSmallCash') }}</option>
            <option value="gm_confirm">{{ t('rewardPolicyGmConfirm') }}</option>
          </select>
        </label>
        <label v-if="rewardPolicyMode === 'auto_small_cash'">{{ t('rewardPolicyCap') }}{{ economyEditableUnitSuffix }}<input type="text" inputmode="decimal" v-model="rewardPolicyCap" :placeholder="t('rewardPolicyCapPlaceholder')" @input="rewardPolicyTouched = true"></label>
        <label>{{ t('awayPolicy') }}
          <select v-model="awayPolicyInput" @change="awayPolicyTouched = true">
            <option value="pause">{{ t('awayPolicyPause') }}</option>
            <option value="ai_takeover">{{ t('awayPolicyAiTakeover') }}</option>
          </select>
        </label>
        <p class="muted">{{ t('awayPolicyHelp') }}</p>
        <div class="actions">
          <button @click="showGameSettings = false">{{ t('cancel') }}</button>
          <button class="primary" @click="saveGameSettings">{{ t('saveAction') }}</button>
        </div>
    </Modal>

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
.purchase-quote-panel {
  display: grid;
  gap: 6px;
  margin: 0 0 8px;
  padding: 10px 12px;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md);
  background: color-mix(in srgb, var(--df-surface-1) 92%, transparent);
}
.purchase-quote-title { margin: 0; font-weight: 600; }
.purchase-quote-row { display: flex; align-items: center; gap: 8px; justify-content: space-between; }
.purchase-quote-body { min-width: 0; }
.purchase-quote-action { flex-shrink: 0; }
/* 房主预览提示条：贴在行动输入框上方，替代原先藏在顶部工具栏的入口 */
.host-preview-notice {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  margin: 0 0 8px; padding: 8px 12px; border-radius: 8px;
  border: 1px solid color-mix(in srgb, var(--df-warning, #d9a441) 55%, transparent);
  background: color-mix(in srgb, var(--df-warning, #d9a441) 12%, transparent);
  font-size: 13px; line-height: 1.5;
}
.host-preview-notice.is-delegating {
  border-color: color-mix(in srgb, var(--df-interactive, #6fa8dc) 55%, transparent);
  background: color-mix(in srgb, var(--df-interactive, #6fa8dc) 12%, transparent);
}
.host-preview-copy { min-width: 0; }
.host-preview-toggle {
  flex-shrink: 0; padding: 4px 12px; border-radius: 6px; cursor: pointer;
  border: 1px solid var(--df-interactive, #6fa8dc);
  background: var(--df-interactive, #6fa8dc); color: #0d1520; font-weight: 600;
}
.host-preview-toggle:hover { filter: brightness(1.08); }
</style>
