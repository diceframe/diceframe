<script setup lang="ts">
import { computed, inject, nextTick, onMounted, ref, watch } from 'vue'
import { ArrowDown } from 'lucide-vue-next'
import PortraitImage from '@/components/PortraitImage.vue'
import DfImageLightbox from '@/components/common/DfImageLightbox.vue'
import CheckRevealCard from '@/features/play/dice/CheckRevealCard.vue'
import PlayInlineProposals, { type PendingQuoteAction } from './PlayInlineProposals.vue'
import PlayLiveStreamCard from './PlayLiveStreamCard.vue'
import PlayManualRollCard, { type ManualRollTimelineRecord } from './PlayManualRollCard.vue'
import PlayerRollPrompt from '@/features/play/dice/PlayerRollPrompt.vue'
import PlayChronicleRoundEntry from './PlayChronicleRoundEntry.vue'
import LedgerCards from '@/features/views/game/LedgerCards.vue'
import ChoiceDialogs from '@/features/views/game/ChoiceDialogs.vue'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { CheckResult, GameDetail, LogEntry, PlayerSeat, StorySequence } from '@/api/types'
import { playEvidenceKey } from '@/features/play/usePlayInvestigation'
import { useInvestigationEvidence } from '@/features/play/useInvestigationEvidence'
import type { JsonRecord } from '@/features/rulesets/api'
import type { CurrencySystem } from '@/lib/currency'
import {
  extractGmText,
  mergePendingRoundActions,
  normalizeChronicleActions,
  resolveActiveRoundChecks,
  resolveRevealRecord,
  usePlayChronicleMotion,
} from './usePlayChronicleMotion'
import { chronicleRoundNumber, resolveChroniclePortrait } from './playChronicleHelpers'
import { resolveActiveRoundNumber } from './playLoadSync'
import './playChronicle.css'
import { useImageLightbox } from '@/composables/useImageLightbox'
import { useAppLocale } from '@/lib/i18n'
import { playerColorStyle } from '@/utils/playerColor'

const props = withDefaults(defineProps<{
  gameKey?: string
  game?: GameDetail | null
  log: LogEntry[]
  logTotal?: number
  loadingOlderLog?: boolean
  players?: PlayerSeat[]
  npcs?: Array<Record<string, unknown>>
  ruleId?: string
  actorId?: string
  viewerQuery?: PlayViewerQuery
  isGm?: boolean
  pushQuickConfirm?: boolean
  readonly?: boolean
  optimisticAction?: { user_id: string; character_name?: string; text: string; round_number?: number } | null
  submittedActions?: Array<{ user_id: string; character_name?: string; text: string; revision_count?: number }>
  gmTitle: string
  compact?: boolean
  busy?: boolean
  speakingKey?: string
  diceRevealMode?: string
  checkReveals?: Record<string, unknown>
  manualRolls?: ManualRollTimelineRecord[]
  liveNarration?: string
  liveStory?: StorySequence | null
  streamResetReason?: string
  roundImages?: Record<number, string[]>
  adventureChoices?: {
    nodeId: string
    nodeName: string
    reason?: string
    options: Array<{ choice_id: string; choice_label?: string }>
  } | null
  directorProposal?: JsonRecord | null
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
}>(), {
  isGm: false,
  pushQuickConfirm: true,
  readonly: false,
})

const emit = defineEmits<{
  reroll: [round: number, guidance?: string, tempOffset?: number]
  'select-swipe': [round: number, swipeIndex: number]
  continue: [round: number]
  edit: [round: number, text: string]
  pin: [content: string, round: number]
  fact: [content: string, round: number]
  speak: [key: string, text: string]
  'reveal-check': [checkId: string]
  'luck-decision': [check: CheckResult, spend: boolean]
  'clear-live': []
  refresh: []
  'load-older': []
  'open-combat': []
  'open-adventure': []
  'open-payment-quote': [quote: PendingQuoteAction]
}>()

const { t } = useAppLocale()
const { src: lightboxSrc, alt: lightboxAlt, openImage: openLightbox, closeImage: closeLightbox, openClickedImage } = useImageLightbox()

const scroller = ref<HTMLElement | null>(null)
const showBackToBottom = ref(false)
const visibleCount = ref(20)
const guidedRound = ref<number | null>(null)
const guidanceText = ref('')
const tempOffset = ref(0)
const editingRound = ref<number | null>(null)
const editingText = ref('')
let capturedSelection = ''

const guidedPresets = computed(() => [
  t('guidedPresetTense'),
  t('guidedPresetDialogue'),
  t('guidedPresetConcise'),
  t('guidedPresetSensory'),
])

const hiddenCount = computed(() => Math.max(0, props.log.length - visibleCount.value))
const serverRemainingCount = computed(() => Math.max(0, Number(props.logTotal || 0) - props.log.length))
const totalHiddenCount = computed(() => hiddenCount.value + serverRemainingCount.value)
const visibleLog = computed(() => (hiddenCount.value > 0 ? props.log.slice(-visibleCount.value) : props.log))

const standaloneManualRolls = computed(() => {
  const committedRounds = new Set(props.log.map((e, i) => chronicleRoundNumber(e, i, 0)))
  const oldestLoadedRound = props.log.length ? chronicleRoundNumber(props.log[0]!, 0, 0) : null
  return (props.manualRolls || []).filter((item) => {
    const rn = Number(item.round_number || 0)
    if (committedRounds.has(rn)) return false
    if (oldestLoadedRound !== null && rn > 0 && rn < oldestLoadedRound) return false
    return true
  })
})

const { items: investigationItems } = inject(playEvidenceKey, null) ?? useInvestigationEvidence({
  gameKey: computed(() => props.gameKey || ''),
  activeUserId: computed(() => props.actorId),
  viewerQuery: computed(() => props.viewerQuery),
  refreshVersion: computed(() => props.log.length),
})
const investigationItemsForRound = (round: number) =>
  investigationItems.value.filter(item => Number(item.source_round || 0) === round)

const activeRoundNumber = computed(() => resolveActiveRoundNumber(props.game, props.log))
const activeRoundChecks = computed(() => resolveActiveRoundChecks(props.game, props.log))
const {
  effectiveLiveNarration, effectiveLiveStory, showLiveThinking,
  smoothLiveNarration, isLiveProseTyping, flushLiveProse,
  smoothLiveSegText, isLiveSegTyping, flushLiveSeg,
  freshRevealRound, smoothFreshText, isFreshTyping, flushFreshRound,
  isLiveCheckAnimated, isCheckAnimated, isRoundSettledFromLive, activeGmBodyFor,
} = usePlayChronicleMotion({
  gameKey: computed(() => props.gameKey),
  log: computed(() => props.log),
  activeChecks: activeRoundChecks,
  activeRound: activeRoundNumber,
  busy: computed(() => props.busy),
  gameState: computed(() => props.game?.state),
  liveNarration: computed(() => props.liveNarration),
  liveStory: computed(() => props.liveStory),
  gmTextOf: extractGmText,
  onDropTrailingLive: () => emit('clear-live'),
})

const revealRecordFor = (chk: CheckResult) => resolveRevealRecord(props.checkReveals, chk)

const pendingRoundActions = computed(() =>
  mergePendingRoundActions(
    props.submittedActions,
    props.optimisticAction,
    props.log,
    activeRoundNumber.value,
    entry => normalizedActions(entry).map(a => a.text.trim()),
  ),
)

function roundNum(entry: LogEntry, idx: number): number {
  return chronicleRoundNumber(entry, idx, hiddenCount.value)
}

function portraitOf(rawKey: string) {
  return resolveChroniclePortrait(props.players, rawKey)
}

const normalizedActions = (entry: LogEntry) => normalizeChronicleActions(entry, props.players, t('player'))

function loadEarlier() {
  if (props.loadingOlderLog) return
  const el = scroller.value
  const prevHeight = el?.scrollHeight || 0
  const prevTop = el?.scrollTop || 0
  if (hiddenCount.value > 0) {
    visibleCount.value += 20
    void nextTick(() => {
      if (el) el.scrollTop = prevTop + (el.scrollHeight - prevHeight)
    })
    return
  }
  if (serverRemainingCount.value > 0) {
    visibleCount.value += 50
    emit('load-older')
  }
}

watch(
  () => props.log[0]?.round,
  (_nextFirst, prevFirst) => {
    if (prevFirst === undefined || !scroller.value) return
    const el = scroller.value
    const prevHeight = el.scrollHeight
    const prevTop = el.scrollTop
    void nextTick(() => {
      if (el.scrollHeight > prevHeight) {
        el.scrollTop = prevTop + (el.scrollHeight - prevHeight)
      }
    })
  },
)

function onScroll() {
  const el = scroller.value
  if (!el) return
  showBackToBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight > 140
}

function scrollToBottom(smooth = true) {
  const el = scroller.value
  if (!el) return
  el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
}

function scrollToRound(round: number) {
  const idx = props.log.findIndex((e, i) => Number(e.round ?? i + 1) === round)
  if (idx >= 0 && idx < hiddenCount.value) {
    visibleCount.value = props.log.length - idx + 2
  }
  void nextTick(() => {
    const node = scroller.value?.querySelector(`[data-round="${round}"]`)
    if (node) node.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
}

defineExpose({ scrollToRound, scrollToBottom })

function captureWindowSelection() {
  try { capturedSelection = String(window.getSelection()?.toString() || '').trim() } catch { capturedSelection = '' }
}

function pinPassage(fullText: string, round: number) {
  const chosen = capturedSelection ? capturedSelection.slice(0, 1200) : fullText.slice(0, 320)
  capturedSelection = ''
  emit('pin', chosen, round)
}

function factPassage(fullText: string, round: number) {
  const chosen = capturedSelection ? capturedSelection.slice(0, 400) : fullText.slice(0, 260)
  capturedSelection = ''
  emit('fact', chosen, round)
}

async function autoScrollIfNearBottom(smooth = true) {
  await nextTick()
  if (!showBackToBottom.value) scrollToBottom(smooth)
}

onMounted(() => { void nextTick(() => scrollToBottom(false)) })

watch(
  () => [props.log.length, pendingRoundActions.value.length, activeRoundChecks.value.length, (props.manualRolls || []).length, effectiveLiveStory.value?.segments?.length || 0, showLiveThinking.value],
  () => { void autoScrollIfNearBottom(true) },
)
watch(
  () => [smoothLiveNarration.value.length, smoothLiveSegText.value.length, smoothFreshText.value.length],
  () => { void autoScrollIfNearBottom(false) },
)
</script>

<template>
  <div data-guide-target="play-chronicle" class="relative flex-1 min-h-0 flex flex-col">
    <div
      ref="scroller"
      class="flex-1 min-h-0 overflow-y-auto px-4 md:px-7 py-6 space-y-6"
      @scroll="onScroll"
    >
      <!-- Load Earlier Rounds Pagination -->
      <div v-if="totalHiddenCount > 0" class="flex justify-center">
        <button
          type="button"
          data-testid="chronicle-load-earlier"
          :disabled="loadingOlderLog"
          class="h-8 px-4 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs font-medium text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] disabled:opacity-50 cursor-pointer"
          @click="loadEarlier"
        >
          {{ loadingOlderLog ? `${t('loading')}…` : t('loadEarlierRounds', { count: totalHiddenCount }) }}
        </button>
      </div>

      <div
        v-if="!visibleLog.length && !pendingRoundActions.length && !standaloneManualRolls.length && !effectiveLiveNarration && !effectiveLiveStory"
        class="h-full min-h-[280px] flex flex-col items-center justify-center text-center gap-2.5 text-[var(--text-muted)]"
      >
        <p class="df-display text-lg font-bold text-[var(--text-primary)]">{{ t('storyBeginsHere') }}</p>
        <p class="text-xs max-w-sm">{{ t('actionInputPlaceholder') }}</p>
      </div>

      <!-- Round-by-Round Real Backend Log Projection -->
      <PlayChronicleRoundEntry
        v-for="(entry, idx) in visibleLog"
        :key="`${hiddenCount + idx}-${roundNum(entry, idx)}`"
        v-model:guided-round="guidedRound"
        v-model:guidance-text="guidanceText"
        v-model:temp-offset="tempOffset"
        v-model:editing-round="editingRound"
        v-model:editing-text="editingText"
        :entry="entry"
        :round="roundNum(entry, idx)"
        :is-last="idx === visibleLog.length - 1"
        :compact="compact"
        :game-key="gameKey"
        :game="game"
        :players="players"
        :npcs="npcs"
        :rule-id="ruleId"
        :actor-id="actorId"
        :is-gm="isGm"
        :push-quick-confirm="pushQuickConfirm"
        :readonly="readonly"
        :busy="busy"
        :speaking-key="speakingKey"
        :dice-reveal-mode="diceRevealMode"
        :check-reveals="checkReveals"
        :manual-rolls="manualRolls"
        :investigation-items="investigationItemsForRound(roundNum(entry, idx))"
        :round-images="roundImages"
        :gm-title="gmTitle"
        :guided-presets="guidedPresets"
        :is-fresh-typing="isFreshTyping"
        :fresh-reveal-round="freshRevealRound"
        :settled-from-live="isRoundSettledFromLive(roundNum(entry, idx))"
        :active-gm-body="activeGmBodyFor"
        :is-check-animated="isCheckAnimated"
        :flush-fresh-round="flushFreshRound"
        :open-clicked-image="openClickedImage"
        @speak="(key, text) => emit('speak', key, text)"
        @reveal-check="emit('reveal-check', $event)"
        @luck-decision="(c, spend) => emit('luck-decision', c, spend)"
        @refresh="emit('refresh')"
        @reroll="(round, guidance, offset) => guidance === undefined && offset === undefined ? emit('reroll', round) : emit('reroll', round, guidance, offset)"
        @continue="emit('continue', $event)"
        @edit="(round, text) => emit('edit', round, text)"
        @pin="pinPassage"
        @fact="factPassage"
        @select-swipe="(round, idx) => emit('select-swipe', round, idx)"
        @capture-selection="captureWindowSelection"
        @open-image="openLightbox"
      />

      <!-- Active Round Player Bubbles (STRICTLY ABOVE GM Thinking & Live Streaming!) -->
      <div v-if="pendingRoundActions.length" class="mx-auto w-full space-y-2" :class="compact ? 'max-w-full' : 'max-w-[820px]'">
        <div
          v-for="(sa, sIdx) in pendingRoundActions"
          :key="`${sa.user_id}-${sIdx}`"
          :style="playerColorStyle(sa.user_id || sa.character_name || '', players)"
          class="df-chronicle-enter df-action-card rounded-2xl border bg-[var(--bg-surface-2)]/85 backdrop-blur-md px-4 py-3.5 shadow-sm flex items-start gap-3"
        >
          <PortraitImage :portrait="portraitOf(sa.user_id || sa.character_name || '')" :rule-id="ruleId" :seed="sa.user_id || sa.character_name" :name="sa.character_name || sa.user_id" :size="40" class="mt-0.5 df-player-avatar-ring" />
          <div class="min-w-0 flex-1 space-y-1">
            <div class="flex items-center justify-between gap-2 text-[11.5px] text-[var(--text-muted)]">
              <strong class="df-player-name-pill font-semibold truncate inline-flex items-center gap-1.5">
                <span class="truncate">{{ sa.character_name || sa.user_id }}</span>
              </strong>
              <span v-if="sa.revision_count" class="font-mono shrink-0">{{ sa.revision_count }}/3</span>
            </div>
            <p class="text-[14px] text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ sa.text }}</p>
          </div>
        </div>
      </div>

      <PlayerRollPrompt
        v-if="game?.pending_player_roll && !readonly"
        :pending="game.pending_player_roll" :busy="busy"
      />

      <!-- Active Round Dice Checks (STRICTLY AFTER Player Action & BEFORE GM Narration!) -->
      <div v-if="activeRoundChecks.length" class="mx-auto w-full space-y-2 df-chronicle-enter" :class="compact ? 'max-w-full' : 'max-w-[820px]'">
        <CheckRevealCard
          v-for="(chk, cIdx) in activeRoundChecks" :key="chk.check_id || `live-${cIdx}`"
          :check="chk" :game-key="gameKey" :run-id="game?.run_id" :round-number="activeRoundNumber"
          :actor-id="actorId" :is-gm="isGm" :push-quick-confirm="pushQuickConfirm" :scene="String(game?.scene || '')" :readonly="readonly" :busy="busy"
          :animate="(chk.actor_control !== 'ai' || Boolean(chk.player_roll_batch) || game?.player_roll_mode === 'party') && isLiveCheckAnimated(chk, cIdx)"
          :click-mode="!chk.player_roll_batch && diceRevealMode === 'click'" :reveal="revealRecordFor(chk)"
          :can-reveal="Boolean(chk.check_id && (!chk.actor_uid || chk.actor_uid === actorId || isGm))"
          :can-decide-luck="Boolean(!chk.actor_uid || chk.actor_uid === actorId || isGm)"
          @reveal="(c) => { if (c.check_id) emit('reveal-check', String(c.check_id)) }"
          @luck="(c, spend) => emit('luck-decision', c, spend)" @refresh="emit('refresh')"
        />
      </div>

      <PlayLiveStreamCard
        v-if="!game?.pending_player_roll"
        :gm-title="gmTitle"
        :game="game"
        :players="players"
        :rule-id="ruleId"
        :npcs="npcs"
        :compact="compact"
        :busy="showLiveThinking"
        :live-story="effectiveLiveStory"
        :live-narration="effectiveLiveNarration"
        :stream-reset-reason="streamResetReason"
        :smooth-live-narration="smoothLiveNarration"
        :is-live-prose-typing="isLiveProseTyping"
        :smooth-live-seg-text="smoothLiveSegText"
        :is-live-seg-typing="isLiveSegTyping"
        @flush="flushLiveProse(); flushLiveSeg()"
        @open-image="openLightbox"
      />

      <!-- Standalone Active-Round Manual & Free Rolls (Self & Teammates via SSE) -->
      <div v-if="standaloneManualRolls.length" class="mx-auto w-full space-y-2" :class="compact ? 'max-w-full' : 'max-w-[820px]'">
        <PlayManualRollCard
          v-for="roll in standaloneManualRolls"
          :key="roll.id || `standalone-${roll.created_at}`"
          :roll="roll"
          :players="players"
          :rule-id="ruleId"
        />
      </div>

      <!-- Inline Economy, Adventure Choice, & Director Proposals (P1-09) -->
      <div v-if="gameKey" class="mx-auto w-full" :class="compact ? 'max-w-full' : 'max-w-[820px]'">
        <PlayInlineProposals
          :game-key="gameKey"
          :game="game || null"
          :players="players || []"
          :actor-id="actorId"
          :is-gm="isGm"
          :adventure-choices="adventureChoices"
          :director-proposal="directorProposal"
          :currency-system="currencySystem"
          :currency-fallback-label="currencyFallbackLabel"
          @refresh="emit('refresh')"
          @open-combat="emit('open-combat')"
          @open-adventure="emit('open-adventure')"
          @open-payment-quote="emit('open-payment-quote', $event)"
        />
        <LedgerCards :game-key="gameKey" @updated="emit('refresh')" />
        <ChoiceDialogs :game-key="gameKey" @updated="emit('refresh')" />
      </div>
    </div>

    <!-- Floating Liquid Glass Back-to-Bottom Pill -->
    <button
      v-if="showBackToBottom"
      type="button"
      class="df-liquid-pill absolute bottom-4 right-5 z-20 inline-flex items-center gap-1.5 h-9 px-4 rounded-full text-xs font-semibold text-[var(--accent-strong)] hover:brightness-115 cursor-pointer"
      @click="scrollToBottom(true)"
    >
      <ArrowDown class="h-3.5 w-3.5" />
      <span>{{ t('backToBottom') }}</span>
    </button>
    <DfImageLightbox :src="lightboxSrc" :alt="lightboxAlt" @close="closeLightbox" />
  </div>
</template>
