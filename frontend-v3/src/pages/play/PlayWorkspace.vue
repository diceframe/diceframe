<script setup lang="ts">
import { computed, ref, watch, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronDown, Compass, MessageSquare, Sliders, User, Users, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import PlayChronicle from './PlayChronicle.vue'
import PlayCombatSplitPane from './PlayCombatSplitPane.vue'
import PlayComposer, { type ActionSubmitResult } from './PlayComposer.vue'
import type { PendingQuoteAction } from './PlayInlineProposals.vue'
import PlayLifecycleBanner from './PlayLifecycleBanner.vue'
import PlayOppositePartyDock from './PlayOppositePartyDock.vue'
import type { CurrencySystem } from '@/lib/currency'
import { rollRoundChecks } from '@/features/play/dice/rollRoundChecks'
import PlayerRollPrompt from '@/features/play/dice/PlayerRollPrompt.vue'
import PlayPendingBanner from './PlayPendingBanner.vue'
import PlayRoundFailureBanner from './PlayRoundFailureBanner.vue'
import PlaySidebar from './PlaySidebar.vue'
import TacticalBoardPanel from './TacticalBoardPanel.vue'
import PlayCombatLiveBar from '@/features/rulesets/PlayCombatLiveBar.vue'
import SceneCard from '@/features/rulesets/SceneCard.vue'
import { playDeepApi, type JsonRecord } from '@/features/rulesets/api'
import { gamesApi } from '@/api/endpoints'
import type { CheckResult, GameDetail, LogEntry, PlayerSeat, PrivateMessage, StorySequence, TacticalSceneProjection } from '@/api/types'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { GameplayResponse } from '@/api/modules/rulesetGameplay'
import type { RulesetCombatActor, RulesetGameplayScene, RulesetPendingDecision } from '@/features/rulesets/contracts/playContract'
import type { useTacticalSceneState } from '@/composables'
import type { usePlaySeatOps } from './usePlaySeatOps'
import type { InlineAdventureChoice } from './playAdventureHelpers'
import { useAppLocale } from '@/lib/i18n'
import { usePlayMobileDrawerA11y } from './usePlayMobileDrawerA11y'

type TacticalOps = ReturnType<typeof useTacticalSceneState>
type SeatOps = ReturnType<typeof usePlaySeatOps>

const props = defineProps<{
  game: GameDetail | null
  gameKey: string
  players: PlayerSeat[]
  npcs: Array<Record<string, unknown>>
  ruleAttrs: Array<Record<string, unknown>>
  privateMessages: PrivateMessage[]
  gameLog: LogEntry[]
  logTotal?: number; loadingOlderLog?: boolean
  activeUserId: string; authenticatedActorId?: string; viewingUserId?: string
  viewerQuery: PlayViewerQuery
  scenesList: TacticalSceneProjection[]
  activeScene: TacticalSceneProjection | null
  activeSceneRevision?: number
  playBackdropUrl: string
  isGm: boolean; viewerReadonly: boolean; lifecycleLocked?: boolean; submitting: boolean
  currencySystem?: CurrencySystem | null; currencyFallbackLabel?: string
  optimisticAction: { user_id: string; character_name: string; text: string; round_number?: number } | null
  tableTalkVersion: number
  openScene: RulesetGameplayScene | null
  combatActive: boolean
  combatStateVersion: number
  encounterPending: boolean
  combatSplitActive: boolean
  combatFullscreen: boolean
  rulesetRuntimeId: string
  rulesetGameplay: JsonRecord | null
  gameplayRes: GameplayResponse | null
  rulesetBusy: boolean
  hasAuthoritativeCombat: boolean
  pendingDecisions: RulesetPendingDecision[]
  combatActors: RulesetCombatActor[]
  decisionBanner: Component | null
  gmTitle: string
  activePlayerSkills: Array<{ name: string; value?: number }>
  checkReveals: Record<string, unknown>
  logDiceRevealMode: string
  roundImages: Record<number, string[]>
  adventureChoice: InlineAdventureChoice | null
  directorProposal: JsonRecord | null
  liveNarration: string
  liveStory: StorySequence | null
  streamResetReason: string
  speakingKey: string
  isPreview: boolean
  delegate: boolean
  cinemaMode: boolean
  dockSide: 'left' | 'right'
  dockWidth: number
  isMdUp: boolean
  startResize: (e: PointerEvent) => void
  creatingBoard: boolean
  selectPlayUser: (uid: string) => void
  toggleBoard: () => Promise<void>
  onSceneCombatStarted: () => Promise<void>
  createQuickBattle: TacticalOps['createQuickBattle']
  handleSelectScene: TacticalOps['selectScene']
  handleImportScene: TacticalOps['importScene']
  handleDeleteScene: TacticalOps['deleteScene']
  handleMoveToken: TacticalOps['moveToken']
  handleUpdateToken: TacticalOps['updateToken']
  handleAddWall: TacticalOps['addWall']
  handleAddLight: TacticalOps['addLight']
  handleUpdateScene: TacticalOps['updateScene']
  handleAddToken: TacticalOps['addToken']
  handleDeleteToken: TacticalOps['deleteToken']
  handleAddEncounter: TacticalOps['addEncounter']
  setTurn: TacticalOps['setTurn']
  copySeatLink: SeatOps['copySeatLink']
  setPlayerAway: SeatOps['setPlayerAway']
  setPlayerControl: SeatOps['setPlayerControl']
  kickPlayer: SeatOps['kickPlayer']
  runGmAction: (fn: () => Promise<unknown>, successKey?: string) => Promise<void>
  clearLiveNarration: () => void
  handleRollbackRound: () => Promise<void>
  handleForceAdvance: () => Promise<void>
  handleEndCombat: () => Promise<void>
  handleLuckDecision: (check: CheckResult, spend: boolean) => Promise<void>
  handleSpeak: (key: string, text: string) => Promise<void>
  submitAction: (text: string, selectedSkill?: string) => Promise<ActionSubmitResult>
  submitCombatMessage: (text: string) => Promise<ActionSubmitResult>
  toggleCombatSplit: () => void
  openCombatFullscreen: () => void
  toggleCombatFullscreen: () => void
  closeCombatStage: () => void
  submitRulesetIntent: (payload: JsonRecord) => Promise<void>
  resolveCombatDecision: (dec: RulesetPendingDecision, option: string, extra?: JsonRecord) => Promise<void>
  toggleDelegate: () => void
}>()

async function handlePlayerRoll(token: string) {
  if (props.submitting || props.viewerReadonly) return
  props.clearLiveNarration()
  await props.runGmAction(() => rollRoundChecks(props.gameKey, token))
}

const eligibleAiTeammates = computed(() => {
  if (!props.isGm || !props.game?.solo_mode) return []
  const mp = props.game?.multiplayer as Record<string, unknown> | undefined
  const awayIds = new Set(
    Array.isArray(mp?.away_players)
      ? mp.away_players.map((p: unknown) => String((p as Record<string, unknown>)?.user_id || ''))
      : [],
  )
  return props.players.filter((seat) => {
    if (seat.control?.mode !== 'ai' || seat.user_id === props.activeUserId) return false
    const rec = seat as unknown as Record<string, unknown>
    if (rec.away || rec.is_away || (seat.control as Record<string, unknown> | undefined)?.away || awayIds.has(seat.user_id)) return false
    const sheet = seat.character_sheet as Record<string, unknown> | undefined
    if (sheet?.deceased) return false
    const status = String(sheet?.status || seat.status || '')
    if (status === 'downed' || status === 'stable' || status === 'dead' || status === 'unconscious') return false
    if (typeof sheet?.hp === 'number' && Number.isFinite(sheet.hp) && sheet.hp <= 0) return false
    return true
  })
})

const emit = defineEmits<{
  refresh: []; 'load-older-log': []
  'open-edit-char': [player: PlayerSeat]
  'open-dossier': [player: PlayerSeat]
  'open-recap': []; 'open-invite': []; 'open-workbench': []; 'open-payment': []; 'open-finale': []
  'open-payment-quote': [quote: PendingQuoteAction]; 'open-preferences': []; 'open-room-password': []
  'open-lorebook-select': []; 'open-storyboard': []; 'open-manual-rolls': []; 'open-story-portraits': []
  'open-scene-image': []; 'open-combat': []; 'open-adventure': []; 'free-roll': []; 'ask-gm': []
  'open-director': []; 'open-ruleset': []
}>()

const sidebarOpen = defineModel<boolean>('sidebarOpen', { required: true })
const mobileDrawerOpen = defineModel<boolean>('mobileDrawerOpen', { required: true })
const activeTab = defineModel<'character' | 'party' | 'scene' | 'gm'>('activeTab', { required: true })
const unreadTableTalk = defineModel<number>('unreadTableTalk', { required: true })
const partySplitOpposite = defineModel<boolean>('partySplitOpposite', { required: true })
const boardOpen = defineModel<boolean>('boardOpen', { required: true })
const mobileStageTab = defineModel<'board' | 'chat'>('mobileStageTab', { required: true })

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const { drawerEl: mobileDrawerEl, dialogAttrs: mobileDrawerDialogAttrs } = usePlayMobileDrawerA11y(
  mobileDrawerOpen,
  computed(() => props.isMdUp),
  () => t('playRailAriaLabel'),
)

const chronicleRef = ref<{ scrollToRound?: (r: number) => void } | null>(null)

const navTabs = computed(() => {
  const base = [
    { id: 'character' as const, label: t('character'), icon: User },
    { id: 'party' as const, label: t('party'), icon: Users },
    { id: 'scene' as const, label: t('scene'), icon: Compass },
  ]
  return props.isGm ? [...base, { id: 'gm' as const, label: t('gmWorkbenchTab'), icon: Sliders }] : base
})
const drawerTabItems = computed<DfTabItem[]>(() => navTabs.value.map(tab => ({
  id: tab.id,
  label: tab.label,
  icon: tab.icon,
  count: tab.id === 'party' && unreadTableTalk.value > 0 ? unreadTableTalk.value : undefined,
})))
const drawerActiveTab = computed<string>({
  get: () => activeTab.value,
  set: (val) => {
    if (val === 'character' || val === 'party' || val === 'scene' || val === 'gm') {
      activeTab.value = val
      if (val === 'party') unreadTableTalk.value = 0
    }
  },
})
const mobileBoardComposerOpen = ref(false)
watch(() => [boardOpen.value, mobileStageTab.value], () => { mobileBoardComposerOpen.value = false })
const collapseMobileBoardComposer = computed(() => boardOpen.value && mobileStageTab.value === 'board' && !mobileBoardComposerOpen.value)
function onRailTabClick(tabId: 'character' | 'party' | 'scene' | 'gm') {
  if (!props.isMdUp) {
    if (mobileDrawerOpen.value && activeTab.value === tabId) mobileDrawerOpen.value = false
    else { activeTab.value = tabId; mobileDrawerOpen.value = true; if (tabId === 'party') unreadTableTalk.value = 0 }
    return
  }
  if (sidebarOpen.value && activeTab.value === tabId) sidebarOpen.value = false
  else { activeTab.value = tabId; sidebarOpen.value = true; if (tabId === 'party') unreadTableTalk.value = 0 }
}

const diceRevealMode = computed(() => props.logDiceRevealMode
  || String((props.game as unknown as Record<string, unknown>)?.dice_reveal_mode || ''))
</script>

<template>
  <div class="relative z-10 flex-1 min-h-0 flex overflow-hidden" :class="dockSide === 'right' ? 'flex-row-reverse' : 'flex-row'">
    <template v-if="!cinemaMode">
      <nav data-guide-target="play-rail" class="hidden md:flex w-14 shrink-0 border-x border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl flex-col items-center py-2.5 gap-1.5 select-none">
        <button
          v-for="tab in navTabs"
          :key="tab.id"
          type="button"
          :title="tab.label"
          class="relative w-12 py-1.5 px-0.5 rounded-xl flex flex-col items-center justify-center gap-0.5 transition-colors cursor-pointer border"
          :class="(isMdUp ? sidebarOpen : mobileDrawerOpen) && activeTab === tab.id
            ? 'bg-[var(--bg-active)] border-[var(--accent-border)] text-[var(--accent-strong)]'
            : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]'"
          @click="onRailTabClick(tab.id)"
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
          mobileDrawerOpen ? 'fixed inset-y-0 left-0 z-40 flex w-[84vw] max-w-[340px] bg-[var(--bg-surface-1)] border-r shadow-2xl pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)] md:pt-0 md:pb-0 md:static md:z-auto md:w-auto md:max-w-none md:shadow-none md:bg-[var(--glass-bg)]' : 'hidden md:flex',
          sidebarOpen ? 'md:flex' : 'md:hidden',
          dockSide === 'left' ? 'md:border-r' : 'md:border-l',
        ]"
        :style="isMdUp && sidebarOpen ? { width: `${dockWidth}px` } : undefined"
      >
        <div class="md:hidden shrink-0 border-b border-[var(--border-subtle)]">
          <div class="h-11 px-3.5 flex items-center justify-between gap-2">
            <strong class="text-xs font-bold text-[var(--accent-strong)] truncate">{{ game.world_name || gameKey }}</strong>
            <DfButton size="icon" variant="ghost" :title="t('close')" :aria-label="t('close')" @click="mobileDrawerOpen = false"><X class="h-4 w-4" /></DfButton>
          </div>
          <div class="px-2.5 pb-2">
            <DfTabs v-model="drawerActiveTab" :items="drawerTabItems" size="xs" class="w-full" />
          </div>
        </div>
        <PlaySidebar
          :game="game" :players="players" :npcs="npcs" :rule-attrs="ruleAttrs" :private-messages="privateMessages"
          :scenes="scenesList" :active-scene-id="activeScene?.canonical_id" :scene-backdrop-url="playBackdropUrl"
          :active-user-id="activeUserId" :viewing-user-id="viewingUserId" :viewer-query="viewerQuery"
          :game-key="gameKey" :active-tab="activeTab" :party-split-opposite="partySplitOpposite"
          :is-gm="isGm" :readonly="viewerReadonly" :busy="submitting" :table-talk-version="tableTalkVersion"
          :open-scene="openScene" :combat-active="combatActive" :combat-state-version="combatStateVersion"
          :encounter-pending="encounterPending" :currency-system="currencySystem" :currency-fallback-label="currencyFallbackLabel"
          @scene-combat-started="onSceneCombatStarted"
          @open-board="mobileDrawerOpen = false; toggleBoard()"
          @select-scene="mobileDrawerOpen = false; boardOpen = true; handleSelectScene($event)"
          @select-user="selectPlayUser"
          @open-map-page="router.push({ name: 'map', query: { game: gameKey, ...(route.query.share ? { share: String(route.query.share) } : {}), ...(route.query.user ? { user: String(route.query.user) } : {}), ...(route.query.delegate ? { delegate: String(route.query.delegate) } : {}) } })"
          @traveled="emit('refresh')"
          @open-edit-char="mobileDrawerOpen = false; emit('open-edit-char', $event)"
          @open-dossier="mobileDrawerOpen = false; emit('open-dossier', $event)"
          @toggle-party-split="partySplitOpposite = !partySplitOpposite"
          @toggle-pause="runGmAction(() => game?.state === 'paused' ? gamesApi.resume(gameKey) : gamesApi.pause(gameKey))"
          @advance-round="runGmAction(() => gamesApi.advance(gameKey))"
          @force-advance="handleForceAdvance" @rollback-round="handleRollbackRound"
          @open-recap="mobileDrawerOpen = false; emit('open-recap')" @open-invite="mobileDrawerOpen = false; emit('open-invite')"
          @open-workbench="mobileDrawerOpen = false; emit('open-workbench')" @open-payment="mobileDrawerOpen = false; emit('open-payment')"
          @open-preferences="mobileDrawerOpen = false; emit('open-preferences')" @open-room-password="mobileDrawerOpen = false; emit('open-room-password')"
          @open-lorebook-select="mobileDrawerOpen = false; emit('open-lorebook-select')" @open-storyboard="mobileDrawerOpen = false; emit('open-storyboard')"
          @open-manual-rolls="mobileDrawerOpen = false; emit('open-manual-rolls')" @open-story-portraits="mobileDrawerOpen = false; emit('open-story-portraits')"
          @generate-scene-art="runGmAction(() => gamesApi.generateSceneImage(gameKey, String(game?.scene || game?.world_name || '')), 'generateSceneArt')"
          @open-scene-image="mobileDrawerOpen = false; emit('open-scene-image')"
          @open-memory="router.push({ name: 'memory', query: { game: gameKey } })"
          @open-lorebook="router.push({ name: 'lorebook', query: { game: gameKey } })"
          @open-characters="router.push({ name: 'characters', query: { game: gameKey } })"
          @jump-round="mobileDrawerOpen = false; chronicleRef?.scrollToRound?.($event)"
          @add-pin="(txt, rn) => runGmAction(() => gamesApi.pinMemory(gameKey, txt, rn), 'pinned')"
          @delete-pin="(pid) => runGmAction(() => gamesApi.deletePin(gameKey, pid))"
          @copy-seat-link="copySeatLink" @set-player-away="setPlayerAway" @set-player-control="setPlayerControl"
          @kick-player="kickPlayer" @refresh="emit('refresh')"
        />
      </aside>

      <div v-if="sidebarOpen" class="hidden md:block w-1 shrink-0 cursor-col-resize hover:bg-[var(--accent)]/50 transition-colors" @pointerdown="startResize" />
    </template>

    <!-- Center Stage -->
    <div class="flex-1 min-w-0 min-h-0 flex flex-col">
      <PlayLifecycleBanner :game-key="gameKey" :game="game" @open-finale="emit('open-finale')" />
      <!-- Sticky Pending Authoritative Combat Decisions (P0-19) -->
      <div v-if="decisionBanner && pendingDecisions.length && !combatSplitActive" class="shrink-0 px-3 md:px-5 pt-2 space-y-2 z-20">
        <div class="mx-auto w-full max-w-[840px] space-y-2">
          <component
            :is="decisionBanner"
            v-for="(dec, idx) in pendingDecisions"
            :key="String(dec.decision_id || dec.id || idx)"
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
            :scene="activeScene" :revision="activeSceneRevision" :scenes="scenesList"
            :game-key="gameKey" :rule-id="String(game?.rule_id || '')" :scene-name="String(game?.scene || game?.world_name || '')"
            :creating="creatingBoard" :is-gm="isGm" :show-manual-turn="!hasAuthoritativeCombat" :show-encounter-cr="hasAuthoritativeCombat" :active-user-id="activeUserId"
            @quick-battle="createQuickBattle" @select-scene="handleSelectScene" @import-scene="handleImportScene"
            @delete-scene="handleDeleteScene" @move-token="handleMoveToken" @update-token="handleUpdateToken"
            @add-token="handleAddToken" @delete-token="handleDeleteToken" @add-wall="handleAddWall"
            @add-light="handleAddLight" @update-scene="handleUpdateScene"
            @add-encounter="handleAddEncounter" @set-turn="setTurn" @close="boardOpen = false"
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
            :game-key="gameKey" :game="game" :log="gameLog" :log-total="logTotal" :loading-older-log="loadingOlderLog"
            :players="players" :npcs="npcs" :rule-id="String(game?.rule_id || '')"
            :actor-id="authenticatedActorId || activeUserId" :viewer-query="viewerQuery" :is-gm="isGm"
            :push-quick-confirm="game?.push_quick_confirm !== false" :readonly="viewerReadonly"
            :optimistic-action="optimisticAction" :submitted-actions="game?.multiplayer?.submitted_actions || []"
            :gm-title="gmTitle" :compact="boardOpen || (combatSplitActive && combatActive)" :busy="submitting"
            :speaking-key="speakingKey" :dice-reveal-mode="diceRevealMode" :check-reveals="checkReveals"
            :manual-rolls="(game?.manual_rolls || []) as Array<Record<string, unknown>>"
            :live-narration="liveNarration" :live-story="liveStory" :stream-reset-reason="streamResetReason"
            :round-images="roundImages" :adventure-choices="adventureChoice" :director-proposal="directorProposal"
            :currency-system="currencySystem" :currency-fallback-label="currencyFallbackLabel"
            @reroll="(r, g, tOff) => { clearLiveNarration(); void runGmAction(() => gamesApi.rerollRound(gameKey, r, g || '', tOff || 0)) }"
            @select-swipe="(r, idx) => runGmAction(() => gamesApi.selectSwipe(gameKey, r, idx))"
            @continue="(r) => { clearLiveNarration(); void runGmAction(() => gamesApi.continueStory(gameKey, r)) }"
            @edit="(r, txt) => runGmAction(() => gamesApi.editNarration(gameKey, r, txt), 'saved')"
            @pin="(txt, r) => runGmAction(() => gamesApi.pinMemory(gameKey, txt, r), 'pinned')"
            @fact="(txt, r) => runGmAction(() => gamesApi.addFact(gameKey, txt, r), 'factRecorded')"
            @speak="handleSpeak" @reveal-check="(cid) => runGmAction(() => playDeepApi.revealCheck(gameKey, cid))"
            @luck-decision="handleLuckDecision" @clear-live="clearLiveNarration"
            @refresh="emit('refresh')" @load-older="emit('load-older-log')"
            @open-combat="emit('open-combat')" @open-adventure="emit('open-adventure')" @open-payment-quote="emit('open-payment-quote', $event)"
          />
        </div>
      </div>

      <div v-if="openScene && !combatActive && !(sidebarOpen && activeTab === 'scene')" class="shrink-0 px-4 md:px-6 pt-2">
        <div class="mx-auto w-full max-w-[840px]">
          <SceneCard
            :game-key="gameKey" :scene="openScene" :is-gm="isGm" :players="players"
            :run-id="game?.run_id || ''" :state-version="combatStateVersion" :encounter-pending="encounterPending"
            @started="onSceneCombatStarted" @requested="emit('refresh')" @resumed="emit('refresh')" @revoked="emit('refresh')" @replaced="emit('refresh')"
          />
        </div>
      </div>

      <PlayCombatLiveBar
        :gameplay="rulesetGameplay" :active-user-id="activeUserId" :split-active="combatSplitActive" :is-gm="isGm" :busy="rulesetBusy"
        @open-combat="emit('open-combat')" @toggle-split="toggleCombatSplit"
        @open-fullscreen="boardOpen = false; openCombatFullscreen()" @end-combat="handleEndCombat"
      />
      <PlayRoundFailureBanner
        :game-key="gameKey"
        :failure="game?.last_round_failure"
        :is-gm="isGm"
        :readonly="viewerReadonly"
        :submitting="submitting"
        :has-submitted-actions="Boolean(game?.multiplayer?.submitted_actions?.length && !(game?.multiplayer?.waiting_players?.length))"
        @retry-advance="clearLiveNarration(); void runGmAction(() => gamesApi.advance(gameKey))"
      />
      <PlayPendingBanner :game-key="gameKey" :game="game" :actor-id="authenticatedActorId || activeUserId" :is-gm="isGm" :readonly="viewerReadonly" :push-quick-confirm="game?.push_quick_confirm !== false" @refresh="emit('refresh')" />

      <PlayerRollPrompt v-if="game?.pending_player_roll && !viewerReadonly" :pending="game.pending_player_roll" :busy="submitting" dock @roll="handlePlayerRoll" />

      <div
        v-if="collapseMobileBoardComposer && (!game?.pending_player_roll || viewerReadonly)"
        data-testid="mobile-board-composer-bar"
        class="lg:hidden shrink-0 border-t border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl px-3 py-2 pb-[max(0.5rem,env(safe-area-inset-bottom))] flex items-center gap-2"
      >
        <DfButton variant="outline" size="sm" class="flex-1 justify-start text-[var(--text-muted)]" @click="mobileBoardComposerOpen = true">
          <MessageSquare class="h-3.5 w-3.5 shrink-0 text-[var(--accent-strong)]" />
          <span class="truncate">{{ t('mobileOpenComposer') }}</span>
        </DfButton>
        <DfButton variant="ghost" size="xs" @click="mobileStageTab = 'chat'">{{ t('navPlay') }}</DfButton>
      </div>
      <div
        v-if="boardOpen && mobileStageTab === 'board' && mobileBoardComposerOpen && (!game?.pending_player_roll || viewerReadonly)"
        class="lg:hidden shrink-0 px-3 pt-1.5 flex justify-end bg-[var(--glass-bg-strong)] border-t border-[var(--border-subtle)]"
      >
        <DfButton size="xs" variant="ghost" @click="mobileBoardComposerOpen = false"><ChevronDown class="h-3.5 w-3.5" /><span>{{ t('close') }}</span></DfButton>
      </div>
      <PlayComposer
        v-show="!game?.pending_player_roll || viewerReadonly"
        :class="collapseMobileBoardComposer ? 'hidden lg:block' : ''"
        :game-key="gameKey" :run-id="game?.run_id" :actor-id="activeUserId" :round-number="game?.round_number || 0"
        :quick-actions="game?.quick_actions || []" :action-deck="game?.table_surface?.action_deck || []"
        :skills="activePlayerSkills" :ai-teammates="eligibleAiTeammates" :game-language="game?.language || ''"
        :director-armed="Boolean(game?.table_chronicle?.director?.armed)" :director-text="game?.table_chronicle?.director?.text || ''"
        :gm-title="gmTitle" :is-gm="isGm" :is-preview="isPreview" :delegate="delegate"
        :paused="game?.state === 'paused'" :lifecycle-locked="lifecycleLocked" :submitting="submitting"
        :board-open="boardOpen" :show-combat-btn="hasAuthoritativeCombat" :combat-active="combatActive"
        :combat-state-version="combatStateVersion" :submit-handler="submitAction" :combat-submit-handler="submitCombatMessage"
        @refresh="emit('refresh')" @clear-director="runGmAction(() => gamesApi.directorClear(gameKey))"
        @free-roll="emit('free-roll')" @ask-gm="emit('ask-gm')" @open-director="emit('open-director')"
        @open-workbench="emit('open-workbench')" @open-payment="emit('open-payment')"
        @open-ruleset="emit('open-ruleset')" @open-preferences="emit('open-preferences')" @toggle-delegate="toggleDelegate"
      />
    </div>

    <PlayOppositePartyDock
      v-if="!cinemaMode && partySplitOpposite && game"
      :players="players"
      :dock-side="dockSide"
      @close="partySplitOpposite = false"
    />
  </div>
</template>
