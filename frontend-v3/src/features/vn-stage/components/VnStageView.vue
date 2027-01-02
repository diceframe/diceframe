<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, toRef, watch } from 'vue'
import { Eye } from 'lucide-vue-next'
import type { LogEntry, PlayerSeat } from '@/api/types'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import { useVnPlaybackQueue } from '../composables/useVnPlaybackQueue'
import { useVnStageState } from '../composables/useVnStageState'
import { PixiStageController } from '../engine/PixiStageController'
import type { StageAmbientPreset, VnBeatItem, VnStorySegmentInput } from '../engine/types'
import VnBacklogDrawer from './VnBacklogDrawer.vue'
import VnControlBar from './VnControlBar.vue'
import VnDialogBox from './VnDialogBox.vue'

const props = withDefaults(defineProps<{
  gameKey: string
  ruleId?: string
  backgroundUrl?: string
  ambientPreset?: StageAmbientPreset
  npcs?: Array<Record<string, unknown>>
  players?: PlayerSeat[]
  segments?: VnStorySegmentInput[]
  liveSegments?: VnStorySegmentInput[] | null
  logEntries?: LogEntry[]
  round?: number
  isStreaming?: boolean
  pendingAction?: string
  ttsSpeaking?: boolean
  speakingKey?: string
  autoSpeak?: boolean
  showExitButton?: boolean
  compact?: boolean
  lipSyncActorId?: string
  lipSyncAmplitude?: number
}>(), {
  ruleId: '',
  backgroundUrl: '',
  ambientPreset: 'none',
  npcs: () => [],
  players: () => [],
  segments: () => [],
  liveSegments: null,
  logEntries: () => [],
  round: 1,
  isStreaming: false,
  pendingAction: '',
  ttsSpeaking: false,
  speakingKey: '',
  autoSpeak: false,
  showExitButton: true,
  compact: false,
  lipSyncActorId: '',
  lipSyncAmplitude: 0,
})

const emit = defineEmits<{
  exitStage: []
  toggleVoice: []
  replayVoice: [payload: { key: string; text: string; speakerId?: string; voiceProfile?: string }]
  beatChange: [beat: VnBeatItem | null, index: number]
  tailReached: []
  'update:ambientPreset': [preset: StageAmbientPreset]
}>()

const { t } = useAppLocale()
const hostRef = ref<HTMLElement | null>(null)
const backlogOpen = ref(false)
const localAmbient = ref<StageAmbientPreset>(props.ambientPreset)
const canvasFailed = ref(false)

watch(
  () => props.ambientPreset,
  (next) => {
    localAmbient.value = next
  },
)

const queue = useVnPlaybackQueue({
  segments: toRef(props, 'segments'),
  liveSegments: toRef(props, 'liveSegments'),
  isStreaming: toRef(props, 'isStreaming'),
  round: toRef(props, 'round'),
  ttsSpeaking: toRef(props, 'ttsSpeaking'),
  onBeatChange: (beat, index) => {
    emit('beatChange', beat, index)
  },
  onTailReached: () => {
    emit('tailReached')
  },
})

const stageState = useVnStageState({
  gameKey: toRef(props, 'gameKey'),
  ruleId: toRef(props, 'ruleId'),
  npcs: toRef(props, 'npcs'),
  players: toRef(props, 'players'),
  logEntries: toRef(props, 'logEntries'),
  beats: queue.beats,
  currentIndex: queue.currentIndex,
})

const controller = new PixiStageController()

const hasStandingPortrait = computed(() =>
  stageState.actors.value.some((actor) => actor.modelKind === 'standing_portrait'),
)

const currentBeatKey = computed(() => {
  const beat = queue.currentBeat.value
  return beat ? `vn-r${beat.round}-${beat.id}` : ''
})

function onReplayBeat(beat: VnBeatItem) {
  emit('replayVoice', {
    key: `vn-r${beat.round}-${beat.id}`,
    text: beat.text,
    speakerId: beat.speakerId,
    voiceProfile: beat.voiceProfile,
  })
}

function onUpdateAmbient(preset: StageAmbientPreset) {
  localAmbient.value = preset
  emit('update:ambientPreset', preset)
}

function onStageBackdropClick() {
  if (queue.hideUi.value) {
    queue.setHideUi(false)
    return
  }
  queue.advance()
}

function onStageWheel(event: WheelEvent) {
  if (backlogOpen.value || queue.hideUi.value) return
  if (event.deltaY >= -24) return
  const target = event.target as HTMLElement | null
  if (target && target.closest('input, textarea, select, [contenteditable="true"], [role="dialog"]')) {
    return
  }
  backlogOpen.value = true
}

onMounted(async () => {
  if (!hostRef.value) return
  try {
    await controller.init(hostRef.value)
    if (props.backgroundUrl) {
      await controller.setBackground(props.backgroundUrl)
    }
    controller.setAmbient(localAmbient.value)
    if (stageState.actors.value.length) {
      await controller.syncActors(stageState.actors.value)
    }
  } catch {
    canvasFailed.value = true
  }
})

watch(
  () => props.backgroundUrl,
  (nextUrl) => {
    if (!controller.isInitialized) return
    void controller.setBackground(nextUrl || '')
  },
)

watch(localAmbient, (preset) => {
  if (!controller.isInitialized) return
  controller.setAmbient(preset)
})

watch(
  stageState.actors,
  (nextActors) => {
    if (!controller.isInitialized) return
    void controller.syncActors(nextActors)
  },
  { deep: true },
)

watch(
  () => [props.lipSyncActorId, props.lipSyncAmplitude] as const,
  ([actorId, amp]) => {
    if (!controller.isInitialized || !actorId) return
    controller.setLipSync(actorId, amp)
  },
)

onBeforeUnmount(() => {
  controller.destroy()
})

defineExpose({
  queue,
  actors: stageState.actors,
  visibleSpeakers: stageState.visibleSpeakers,
  activeSpeakerNpcId: stageState.activeSpeakerNpcId,
  advance: queue.advance,
  jumpToEnd: queue.jumpToEnd,
  triggerEmotion: (actorId: string, emotion: Parameters<PixiStageController['triggerEmotion']>[1]) => {
    controller.triggerEmotion(actorId, emotion)
  },
  triggerFullBodySweep: (actorId?: string) => {
    controller.triggerFullBodySweep(actorId)
  },
  triggerFlash: (alpha?: number) => {
    controller.triggerFlash(alpha)
  },
})
</script>

<template>
  <div
    class="df-on-media relative w-full h-full overflow-hidden bg-[var(--overlay-scrim-deep)] select-none isolate"
    :class="compact ? 'min-h-[280px]' : 'min-h-[420px]'"
    role="region"
    :aria-label="t('vnStageAriaLabel')"
    @wheel.passive="onStageWheel"
  >
    <!-- Fallback backdrop image shown behind canvas or if WebGL init fails -->
    <img
      v-if="backgroundUrl"
      :src="backgroundUrl"
      alt=""
      aria-hidden="true"
      class="absolute inset-0 w-full h-full object-cover object-center pointer-events-none"
    />

    <!-- PixiJS v8 lazy-mounted canvas host -->
    <div ref="hostRef" class="absolute inset-0 w-full h-full pointer-events-none" />

    <!-- Seamless CSS radial edge vignette (zero stepped bands) -->
    <div class="vn-stage-vignette absolute inset-0 pointer-events-none" aria-hidden="true" />

    <!-- Full-stage click-to-advance catcher covering background/portrait blank area -->
    <DfButton
      variant="ghost"
      type="button"
      data-testid="vn-stage-advance-layer"
      class="absolute inset-0 w-full h-full rounded-none border-0 p-0 hover:bg-transparent active:bg-transparent focus-visible:ring-0"
      :aria-label="queue.hideUi.value ? t('vnStageShowUi') : t('vnStageAdvanceHint')"
      @click="onStageBackdropClick"
    />

    <div
      v-if="canvasFailed"
      class="pointer-events-none absolute top-16 left-1/2 -translate-x-1/2 rounded-full border border-[var(--border-default)] bg-[var(--glass-bg)] px-3.5 py-1 text-[12px] text-[var(--text-secondary)]"
    >
      {{ t('vnStageCanvasUnavailable') }}
    </div>

    <!-- Named slot: top bar (wrapper stays pointer-events-none so gaps advance dialogue) -->
    <div
      v-show="!queue.hideUi.value"
      class="absolute inset-x-0 top-0 z-[var(--z-overlay)] pointer-events-none"
    >
      <slot name="top-bar" />
    </div>

    <!-- Named slot: floating HUD -->
    <div
      v-show="!queue.hideUi.value"
      class="absolute inset-0 z-[var(--z-overlay)] pointer-events-none"
    >
      <slot name="hud" />
    </div>

    <!-- Named slot: center/lower-middle overlay (choices & floating quick actions) -->
    <div
      v-show="!queue.hideUi.value"
      class="absolute inset-x-0 top-14 bottom-[26%] z-[var(--z-overlay)] flex flex-col items-center justify-end pointer-events-none px-4 pb-3"
    >
      <div class="w-full max-w-2xl pointer-events-none">
        <slot name="center-overlay" />
      </div>
    </div>

    <!-- Named slot: chapter/scene curtain -->
    <div
      v-if="$slots.curtain"
      class="absolute inset-0 z-[var(--z-overlay)] pointer-events-none"
    >
      <slot name="curtain" />
    </div>

    <!-- Named slot: ending overlay -->
    <div
      v-if="$slots.ending"
      class="absolute inset-0 z-[var(--z-overlay)] pointer-events-none"
    >
      <slot name="ending" />
    </div>

    <!-- Full-width bottom cinema dialog curtain with integrated inline controls -->
    <div
      v-show="!queue.hideUi.value"
      class="absolute inset-x-0 bottom-0 z-[var(--z-overlay)] pointer-events-none"
    >
      <VnDialogBox
        :beat="queue.currentBeat.value"
        :visible-text="queue.visibleText.value"
        :is-typing="queue.isTyping.value"
        :is-streaming="queue.isStreaming.value"
        :pending-action="pendingAction"
        :is-at-tail="queue.isAtTail.value"
        :can-go-back="queue.currentIndex.value > 0"
        :beat-index="queue.currentIndex.value"
        :beat-count="queue.beats.value.length"
        :speaking="Boolean(speakingKey && speakingKey === currentBeatKey)"
        :compact="compact"
        @advance="queue.advance()"
        @back="queue.goBack()"
        @replay-voice="onReplayBeat"
      >
        <template #controls>
          <VnControlBar
            :auto-play="queue.autoPlay.value"
            :skip-typing="queue.skipTyping.value"
            :auto-speak="autoSpeak"
            :ambient-preset="localAmbient"
            :can-sweep="hasStandingPortrait"
            :show-exit-button="showExitButton"
            @toggle-auto="queue.toggleAutoPlay()"
            @toggle-skip="queue.toggleSkipTyping()"
            @open-backlog="backlogOpen = true"
            @hide-ui="queue.setHideUi(true)"
            @toggle-voice="emit('toggleVoice')"
            @sweep-portrait="controller.triggerFullBodySweep()"
            @update:ambient-preset="onUpdateAmbient"
            @exit-stage="emit('exitStage')"
          />
        </template>
        <template v-if="$slots.composer" #composer>
          <slot name="composer" />
        </template>
      </VnDialogBox>
    </div>

    <!-- Compact restore hint pill when UI is hidden (click anywhere restores UI) -->
    <div
      v-if="queue.hideUi.value"
      class="pointer-events-none absolute inset-x-0 bottom-0 z-[var(--z-overlay)] flex justify-center pb-[calc(1rem+env(safe-area-inset-bottom))]"
    >
      <DfButton
        variant="ghost"
        size="sm"
        class="df-liquid-pill pointer-events-auto text-[var(--text-primary)] opacity-85 hover:opacity-100"
        :aria-label="t('vnStageShowUi')"
        @click="queue.setHideUi(false)"
      >
        <Eye class="h-4 w-4 shrink-0" aria-hidden="true" />
        <span>{{ t('vnStageHideUiHint') }}</span>
      </DfButton>
    </div>

    <VnBacklogDrawer
      v-model:open="backlogOpen"
      :entries="logEntries"
      :speaking-key="speakingKey"
      @replay="emit('replayVoice', $event)"
    />
  </div>
</template>

<style scoped>
.vn-stage-vignette {
  background: radial-gradient(
    ellipse 86% 78% at 50% 44%,
    transparent 58%,
    color-mix(in srgb, var(--overlay-scrim-deep) 24%, transparent) 84%,
    color-mix(in srgb, var(--overlay-scrim-deep) 48%, transparent) 100%
  );
}
</style>
