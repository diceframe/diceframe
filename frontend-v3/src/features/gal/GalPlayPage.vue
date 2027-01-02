<script setup lang="ts">
import type { PlaySidebarTab } from '@/features/play/usePlayInvestigation'
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, BookOpen, ImagePlus, Loader2, Send, Smartphone, Sparkles, Wallpaper } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import { StageAssetGuideBar, VnBacklogDrawer, VnStageView, useStageAutoAssets, type StageAmbientPreset } from '@/features/vn-stage'
import type { JsonRecord } from '@/features/rulesets/api'
import type { GameDetail, LogEntry, PlayerSeat, PrivateMessage, RuleSummary } from '@/api/types'
import { getCurrentGameKey, peekApiCache } from '@/api/client'
import { useGameAudio, useGameStream } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import {
  extractActiveChapter,
  extractAdventureEnding,
  type ActiveChapterInfo,
  type AdventureEndingInfo,
  type InlineAdventureChoice,
} from '@/pages/play/playAdventureHelpers'
import { resolveActiveRoundNumber } from '@/pages/play/playLoadSync'
import { extractLatestVnRound } from '@/pages/play/playVnHelpers'
import { usePlayActions, type OptimisticPlayAction } from '@/pages/play/usePlayActions'
import { usePlayBackdrop } from '@/pages/play/usePlayBackdrop'
import { usePlayGameLoader } from '@/pages/play/usePlayGameLoader'
import PlayChronicle from '@/pages/play/PlayChronicle.vue'
import PlayNpcPortraitBridge from '@/pages/play/PlayNpcPortraitBridge.vue'
import PlaySceneImageModal from '@/pages/play/PlaySceneImageModal.vue'
import GalAffectionHud from './GalAffectionHud.vue'
import GalChapterCurtain from './GalChapterCurtain.vue'
import GalChoiceOverlay from './GalChoiceOverlay.vue'
import GalEndingOverlay from './GalEndingOverlay.vue'

const SocialPhoneDrawer = defineAsyncComponent(
  () => import('@/features/social-phone/SocialPhoneDrawer.vue'),
)

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const gameKey = computed(() => String(route.query.game || getCurrentGameKey() || ''))
const cachedGame = gameKey.value ? peekApiCache<GameDetail>(`/games/${encodeURIComponent(gameKey.value)}`) : undefined
const game = ref<GameDetail | null>(cachedGame || null)
const rulesList = ref<RuleSummary[]>(peekApiCache<{ rules?: RuleSummary[] }>('/rules')?.rules || [])
const players = ref<PlayerSeat[]>([]); const activeUserId = ref(''); const contextUserId = ref('')
const npcs = ref<Array<Record<string, unknown>>>([]); const ruleAttrs = ref<Array<Record<string, unknown>>>([])
const ruleMeta = ref<Record<string, unknown> | null>(null); const gameLog = ref<LogEntry[]>([])
const logTotal = ref(0); const logPage = ref(1); const loadingOlderLog = ref(false)
const checkReveals = ref<Record<string, unknown>>({}); const logDiceRevealMode = ref('')
const privateMessages = ref<PrivateMessage[]>([]); const sceneBackdropUrl = ref('')
const { playBackdropUrl } = usePlayBackdrop(game, sceneBackdropUrl)
const roundImages = ref<Record<number, string[]>>({})
const adventureChoice = ref<InlineAdventureChoice | null>(null)
const adventureEnding = ref<AdventureEndingInfo | null>(null)
const activeChapter = ref<ActiveChapterInfo | null>(null)
const loading = ref(!cachedGame && Boolean(gameKey.value)); const loadError = ref('')
const submitting = ref(false); const optimisticAction = ref<OptimisticPlayAction | null>(null)
const isPreview = ref(false); const delegate = ref(route.query.delegate === '1')
const activeTab = ref<PlaySidebarTab>('character'); const sidebarOpen = ref(false)
const mobileDrawerOpen = ref(false); const tableTalkVersion = ref(0); const unreadTableTalk = ref(0)
const roomPasswordMode = ref<'verify' | 'manage'>('verify'); const roomPasswordOpen = ref(false)
const phoneOpen = ref(false); const phoneUnread = ref(Number(cachedGame?.phone_unread || 0))
const portraitStudioOpen = ref(false); const sceneImageOpen = ref(false)
const backlogOpen = ref(false); const textLogMode = ref(false)
const ambientPreset = ref<StageAmbientPreset>('none'); const draftAction = ref(''); const isAtTail = ref(true)
const activeBeat = ref<{ speakerId?: string; emotion?: string } | null>(null)

const viewerQuery = computed(() => ({
  user: route.query.user ? String(route.query.user) : undefined,
  share: route.query.share ? String(route.query.share) : undefined,
  delegate: delegate.value || undefined,
}))
const activeRoundNumber = computed(() => resolveActiveRoundNumber(game.value, gameLog.value))
const isGm = computed(() => {
  const viewerKind = game.value?.viewer?.kind
  if (viewerKind === 'gm' || viewerKind === 'owner') return true
  if (game.value?.solo_mode) return true
  return false
})
const isEnded = computed(() => Boolean(adventureEnding.value?.ended || game.value?.state === 'ended'))
const effectiveEnding = computed<AdventureEndingInfo>(() =>
  adventureEnding.value?.ended
    ? adventureEnding.value
    : { ended: true, endingName: game.value?.world_name || '' },
)
const vnRound = computed(() => extractLatestVnRound(gameLog.value, liveStory.value, activeRoundNumber.value))
const showChoices = computed(() =>
  !isEnded.value && !submitting.value && isAtTail.value && Boolean(adventureChoice.value?.options.length),
)
const quickActions = computed(() => (game.value?.quick_actions || []).filter(Boolean).slice(0, 4))
const showQuickActions = computed(() => !isEnded.value && !submitting.value && !showChoices.value && isAtTail.value && quickActions.value.length > 0)
const showEnding = computed(() => isEnded.value && isAtTail.value)
const pendingActionText = computed(() => (submitting.value ? (optimisticAction.value?.text || t('vnStagePendingScene')) : ''))
const bonds = computed(() => game.value?.bonds || [])

const { speakingKey, autoSpeak, toggleAutoSpeak, speak: handleSpeak, stopAudio } = useGameAudio(gameKey, gameLog)
const { liveNarration, liveStory, streamResetReason, clearLiveNarration, connectStream } = useGameStream({
  gameKey,
  onRefresh: (scope) => { void loadGame(scope) },
  onRoomPasswordRequired: () => { roomPasswordMode.value = 'verify'; roomPasswordOpen.value = true },
})

function handleAdventurePayload(raw: JsonRecord | null) {
  adventureEnding.value = extractAdventureEnding(raw)
  activeChapter.value = extractActiveChapter(raw)
}

const { loadGame } = usePlayGameLoader({
  gameKey, viewerQuery, routeQuery: computed(() => route.query),
  game, rulesList, players, activeUserId, contextUserId, npcs, ruleAttrs, ruleMeta,
  gameLog, logTotal, logPage, loadingOlderLog, checkReveals, logDiceRevealMode,
  privateMessages, sceneBackdropUrl, roundImages, adventureChoice,
  onAdventurePayload: handleAdventurePayload, loading, loadError, submitting,
  optimisticAction, isPreview, delegate, activeTab, sidebarOpen, mobileDrawerOpen,
  tableTalkVersion, unreadTableTalk, roomPasswordMode, roomPasswordOpen,
  clearLiveNarration, loadGameplay: async () => {}, notifyError: msg => toast.error(msg),
})

const { submitAction, handleRollbackRound } = usePlayActions({
  gameKey, activeRoundNumber, players, activeUserId, viewerQuery, submitting,
  optimisticAction, isGm, rulesetBusy: ref(false), clearLiveNarration, loadGame,
  submitRulesetIntent: async () => {},
})
const hasCustomSceneBg = computed(() => Boolean(game.value?.scene_image?.kind && game.value.scene_image.kind !== 'builtin'))
const currentSceneName = computed(() => activeChapter.value?.nodeName || activeChapter.value?.chapterName || game.value?.world_name || '')
const stageAssets = useStageAutoAssets({
  gameKey, npcs, currentSceneName, hasCustomSceneBg, isGm,
  activeSpeakerId: computed(() => activeBeat.value?.speakerId || ''),
  activeEmotion: computed(() => activeBeat.value?.emotion || ''),
  onRefresh: (scope) => { void loadGame(scope) },
})

watch(() => game.value?.phone_unread, (val) => {
  if (typeof val === 'number' && Number.isFinite(val)) phoneUnread.value = val
})

watch(() => vnRound.value.segments.length, (len) => {
  if (len === 0) isAtTail.value = true
})

async function sendDraft() {
  const text = draftAction.value.trim()
  if (!text || submitting.value || isEnded.value) return
  draftAction.value = ''
  const res = await submitAction(text)
  if (!res.ok) draftAction.value = text
}

async function chooseQuickAction(act: unknown) {
  const text = String(act || '').trim()
  if (!text || submitting.value || isEnded.value) return
  draftAction.value = ''
  const res = await submitAction(text)
  if (!res.ok) draftAction.value = text
}

async function handleChoiceCompleted(choiceId: string, choiceLabel?: string) {
  await loadGame(['detail', 'log'])
  if (!isGm.value) {
    toast.success(t('galChoiceRequestSubmitted'))
    return
  }
  if (isEnded.value || adventureChoice.value?.options.length) return
  const continuation = String(choiceLabel || choiceId || '').trim()
  if (continuation) {
    await submitAction(continuation)
  }
}

async function handleMeetCharacter(payload: { npcKey: string; npcName: string; location: string; title: string }) {
  if (isEnded.value) return
  const text = t('playMeetActionPrompt', {
    location: payload.location,
    title: payload.title,
    name: payload.npcName,
  })
  await submitAction(text)
}

function handlePhoneSpeak(payload: { text: string; speakerName: string; npcKey: string; emotion?: string }) {
  void handleSpeak(`phone-${payload.npcKey}-${payload.text.slice(0, 12)}`, payload.text)
}

function handleReplayVoice(payload: { key: string; text: string; speakerId?: string; voiceProfile?: string }) {
  void handleSpeak(payload.key, payload.text, payload.voiceProfile ? { voice: payload.voiceProfile } : undefined)
}

function handleNewPlaythrough() {
  const query: Record<string, string> = {}
  if (game.value?.rule_id) query.rule = String(game.value.rule_id)
  if (game.value?.world_id) query.world = String(game.value.world_id)
  query.mode = 'gal'
  void router.push({ path: '/create', query })
}

function handleExitToOverview() {
  stopAudio()
  void router.push('/overview')
}

onMounted(() => {
  if (!gameKey.value) return
  void loadGame().then(() => {
    if (game.value) void connectStream()
  })
})
</script>

<template>
  <div
    class="relative h-full min-h-0 flex-1 w-full flex flex-col overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]"
    data-testid="gal-play-page"
  >
    <DfLoadingState
      v-if="!game && (loading || loadError)"
      :loading="loading"
      :loaded="false"
      :error="loadError"
      variant="play"
      @retry="loadGame()"
    />

    <template v-else-if="textLogMode">
      <header class="shrink-0 min-h-[54px] px-3 sm:px-5 border-b border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0">
          <DfButton size="xs" variant="outline" @click="textLogMode = false">
            <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
            <span>{{ t('playToggleStageView') }}</span>
          </DfButton>
          <strong class="text-sm font-semibold truncate">{{ game?.world_name || gameKey }}</strong>
        </div>
        <DfButton size="xs" variant="ghost" @click="handleExitToOverview">
          <ArrowLeft class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('galBackToOverview') }}</span>
        </DfButton>
      </header>
      <div class="flex-1 min-h-0 flex flex-col overflow-hidden">
        <PlayChronicle
          :game-key="gameKey"
          :game="game"
          :log="gameLog"
          :log-total="logTotal"
          :loading-older-log="loadingOlderLog"
          :players="players"
          :npcs="npcs"
          :rule-id="String(game?.rule_id || '')"
          :actor-id="activeUserId"
          :viewer-query="viewerQuery"
          :is-gm="isGm"
          :readonly="isPreview && !delegate"
          :optimistic-action="optimisticAction"
          :submitted-actions="game?.multiplayer?.submitted_actions || []"
          :gm-title="game?.gm_title || 'GM'"
          :busy="submitting"
          :speaking-key="speakingKey"
          :dice-reveal-mode="logDiceRevealMode"
          :check-reveals="checkReveals"
          :manual-rolls="[]"
          :live-narration="liveNarration"
          :live-story="liveStory"
          :stream-reset-reason="streamResetReason"
          :round-images="roundImages"
          :adventure-choices="adventureChoice"
          @speak="handleSpeak"
          @clear-live="clearLiveNarration"
          @refresh="loadGame()"
        />
      </div>
    </template>

    <VnStageView
      v-else
      :game-key="gameKey"
      :rule-id="String(game?.rule_id || '')"
      :background-url="playBackdropUrl"
      :ambient-preset="ambientPreset"
      :npcs="npcs"
      :players="players"
      :segments="vnRound.segments"
      :live-segments="vnRound.liveSegments"
      :log-entries="gameLog"
      :round="vnRound.round"
      :is-streaming="Boolean(submitting || liveStory || liveNarration)"
      :pending-action="pendingActionText"
      :tts-speaking="Boolean(speakingKey)"
      :speaking-key="speakingKey"
      :auto-speak="autoSpeak"
      :show-exit-button="false"
      @toggle-voice="toggleAutoSpeak"
      @replay-voice="handleReplayVoice"
      @update:ambient-preset="ambientPreset = $event"
      @tail-reached="isAtTail = true"
      @beat-change="(beat, idx) => { isAtTail = !beat || idx >= vnRound.segments.length - 1; activeBeat = beat }"
    >
      <template #top-bar>
        <div class="pointer-events-none flex flex-wrap items-start justify-between gap-2 px-3 sm:px-5 pt-[max(0.75rem,env(safe-area-inset-top))]">
          <div class="pointer-events-auto flex items-center gap-1.5 min-w-0 opacity-80 hover:opacity-100 transition-opacity">
            <DfButton size="xs" variant="ghost" class="df-liquid-pill text-[var(--text-primary)] shrink-0" data-testid="gal-back-btn" @click="handleExitToOverview">
              <ArrowLeft class="h-3.5 w-3.5" aria-hidden="true" />
              <span class="hidden sm:inline">{{ t('galBackToOverview') }}</span>
            </DfButton>
            <div class="df-liquid-pill rounded-full px-3 h-8 min-w-0 flex items-center gap-2">
              <span class="text-[12.5px] font-semibold text-[var(--text-primary)] truncate max-w-[180px] sm:max-w-xs">
                {{ activeChapter?.chapterName || game?.world_name || gameKey }}
              </span>
              <span v-if="activeChapter?.nodeName" class="hidden sm:inline text-[11.5px] text-[var(--text-secondary)] truncate max-w-[160px]">
                · {{ activeChapter.nodeName }}
              </span>
            </div>
          </div>

          <div class="pointer-events-auto flex items-start gap-1.5 shrink-0 opacity-75 hover:opacity-100 focus-within:opacity-100 transition-opacity">
            <DfButton size="xs" variant="ghost" class="df-liquid-pill text-[var(--text-secondary)] hover:text-[var(--text-primary)]" data-testid="gal-open-scene-image-btn" :aria-label="t('sceneImageManage')" :title="t('sceneImageManage')" @click="sceneImageOpen = true">
              <Wallpaper class="h-3.5 w-3.5" aria-hidden="true" />
              <span class="hidden lg:inline">{{ t('sceneImageManage') }}</span>
            </DfButton>
            <DfButton size="xs" variant="ghost" class="df-liquid-pill text-[var(--text-secondary)] hover:text-[var(--text-primary)]" data-testid="gal-open-portraits-btn" :aria-label="t('playOpenPortraitStudio')" :title="t('playOpenPortraitStudio')" @click="portraitStudioOpen = true">
              <ImagePlus class="h-3.5 w-3.5" aria-hidden="true" />
              <span class="hidden md:inline">{{ t('playOpenPortraitStudio') }}</span>
            </DfButton>
            <DfButton size="xs" variant="ghost" class="df-liquid-pill relative text-[var(--text-secondary)] hover:text-[var(--text-primary)]" data-testid="gal-open-phone-btn" :aria-label="t('playOpenSocialPhone')" :title="t('playOpenSocialPhone')" @click="phoneOpen = true">
              <Smartphone class="h-3.5 w-3.5" aria-hidden="true" />
              <span class="hidden md:inline">{{ t('playOpenSocialPhone') }}</span>
              <DfBadge v-if="phoneUnread > 0" variant="danger" size="sm" class="ml-0.5" data-testid="gal-phone-unread-badge">
                {{ phoneUnread > 9 ? '9+' : phoneUnread }}
              </DfBadge>
            </DfButton>
            <GalAffectionHud :bonds="bonds" />
            <DfButton size="xs" variant="ghost" class="df-liquid-pill text-[var(--text-secondary)] hover:text-[var(--text-primary)]" data-testid="gal-text-log-btn" :aria-label="t('galSwitchToChronicle')" :title="t('galSwitchToChronicle')" @click="textLogMode = true">
              <BookOpen class="h-3.5 w-3.5" aria-hidden="true" />
              <span class="hidden xl:inline">{{ t('galSwitchToChronicle') }}</span>
            </DfButton>
          </div>
        </div>
        <div v-if="stageAssets.autoProgressText.value && !stageAssets.busy.value" class="flex justify-end px-3 sm:px-5 pt-1.5">
          <span class="df-liquid-pill inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11.5px] text-[var(--accent-strong)]" data-testid="stage-auto-progress-pill">
            <Loader2 class="h-3 w-3 animate-spin shrink-0" aria-hidden="true" />
            <span>{{ stageAssets.autoProgressText.value }}</span>
          </span>
        </div>
        <div v-if="stageAssets.loaded.value && !stageAssets.dismissed.value && stageAssets.needsOnboarding.value" class="px-3 sm:px-5 pt-2">
          <StageAssetGuideBar
            mode="gal" :imagegen-available="stageAssets.imagegenAvailable.value" :policy="stageAssets.policy.value"
            :is-gm="isGm" :missing-scene-bg="!hasCustomSceneBg" :missing-portrait-count="stageAssets.missingPortraitNpcs.value.length"
            :busy="stageAssets.busy.value" :progress-text="stageAssets.progressText.value"
            @generate-starter="stageAssets.generateStarterPack()" @enable-auto="stageAssets.setPolicy('auto_full')"
            @open-portraits="portraitStudioOpen = true" @open-scene-image="sceneImageOpen = true"
            @open-settings="router.push('/settings')" @dismiss="stageAssets.dismissGuide()"
          />
        </div>
      </template>

      <template #center-overlay>
        <GalChoiceOverlay
          v-if="showChoices && adventureChoice"
          :game-key="gameKey"
          :choice="adventureChoice"
          :is-gm="isGm"
          :disabled="submitting"
          @completed="handleChoiceCompleted"
        />
        <div
          v-else-if="showQuickActions"
          class="pointer-events-auto mx-auto flex w-full max-w-lg flex-col items-stretch gap-2"
          role="group"
          :aria-label="t('quickActionsSuggestions')"
          data-testid="gal-quick-actions"
        >
          <DfButton
            v-for="(act, idx) in quickActions"
            :key="`qa-${idx}`"
            size="md"
            variant="ghost"
            class="gal-choice-strip df-liquid-pill w-full justify-center whitespace-normal text-center text-[14.5px] font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] transition-all"
            :disabled="submitting"
            @click="chooseQuickAction(act)"
          >
            {{ act }}
          </DfButton>
        </div>
      </template>

      <template #curtain>
        <GalChapterCurtain
          :chapter-key="activeChapter?.chapterId"
          :chapter-name="activeChapter?.chapterName"
          :node-name="activeChapter?.nodeName"
        />
      </template>

      <template #ending>
        <GalEndingOverlay
          v-if="showEnding"
          :ending="effectiveEnding"
          :bonds="bonds"
          :busy="submitting"
          :can-rewind="isGm"
          @review-backlog="backlogOpen = true"
          @rewind-branch="handleRollbackRound"
          @new-playthrough="handleNewPlaythrough"
        />
      </template>

      <template #composer>
        <div
          v-if="isEnded"
          class="rounded-full border border-[var(--accent-border)]/50 bg-[var(--accent-soft)]/25 px-3 py-1.5 text-xs text-[var(--text-secondary)] text-center"
          data-testid="gal-ending-locked-notice"
        >
          {{ t('galEndingInputLocked') }}
        </div>
        <div v-else-if="!showChoices" class="flex items-center gap-2">
          <DfInput
            v-model="draftAction"
            :disabled="submitting"
            :placeholder="t('galComposerPlaceholder')"
            class="gal-slim-input flex-1 h-9 rounded-full text-[13.5px] px-4"
            data-testid="gal-composer-input"
            @keydown.enter.prevent="sendDraft"
          />
          <DfButton
            size="sm"
            variant="primary"
            class="rounded-full h-9 px-4 shrink-0"
            :loading="submitting"
            :disabled="!draftAction.trim()"
            data-testid="gal-composer-send-btn"
            @click="sendDraft"
          >
            <Send class="h-3.5 w-3.5" aria-hidden="true" />
            <span class="hidden sm:inline">{{ t('galSendBtn') }}</span>
          </DfButton>
        </div>
      </template>
    </VnStageView>

    <PlaySceneImageModal
      :open="sceneImageOpen"
      :game="game"
      :preview-url="playBackdropUrl"
      @close="sceneImageOpen = false"
      @saved="loadGame(['detail'])"
    />

    <SocialPhoneDrawer
      v-if="phoneOpen"
      v-model:open="phoneOpen"
      :game-key="gameKey"
      :actor-uid="activeUserId"
      @unread-change="phoneUnread = $event"
      @speak="handlePhoneSpeak"
      @open-stage="textLogMode = false"
      @meet-character="handleMeetCharacter"
      @refresh-game="loadGame(['detail'])"
    />

    <PlayNpcPortraitBridge
      v-model:open="portraitStudioOpen"
      :game-key="gameKey"
      :players="players"
      :npcs="npcs"
      :language="game?.language || ''"
      :scene-name="currentSceneName"
      :is-gm="isGm"
      @saved="loadGame(['players', 'detail'])"
    />

    <VnBacklogDrawer
      v-model:open="backlogOpen"
      :entries="gameLog"
      :speaking-key="speakingKey"
      @replay="handleReplayVoice"
    />
  </div>
</template>

<style scoped>
.gal-choice-strip {
  min-height: 2.5rem;
  border-color: color-mix(in srgb, var(--border-strong) 75%, transparent);
}
.gal-choice-strip:hover:not(:disabled) {
  transform: translateY(-1px);
}
.gal-slim-input {
  background: color-mix(in srgb, var(--overlay-scrim-deep) 58%, transparent);
  border-color: color-mix(in srgb, var(--border-default) 85%, transparent);
  color: var(--text-primary);
}
</style>
