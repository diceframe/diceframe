<script setup lang="ts">
import { computed, defineAsyncComponent, ref, toRef } from 'vue'
import { useRouter } from 'vue-router'
import { Loader2 } from 'lucide-vue-next'
import type { GameDetail, LogEntry, PlayerSeat, StorySequence } from '@/api/types'
import { extractLatestVnRound } from './playVnHelpers'
import {
  StageAssetGuideBar,
  useStageAutoAssets,
  type StageAmbientPreset,
  type VnBeatItem,
} from '@/features/vn-stage'

const VnStageView = defineAsyncComponent(
  () => import('@/features/vn-stage/components/VnStageView.vue'),
)

const props = withDefaults(defineProps<{
  gameKey: string
  game: GameDetail | null
  gameLog: LogEntry[]
  npcs: Array<Record<string, unknown>>
  players?: PlayerSeat[]
  playBackdropUrl: string
  liveStory: StorySequence | null
  liveNarration: string
  submitting?: boolean
  pendingAction?: string
  speakingKey: string
  autoSpeak?: boolean
  roundNumber?: number
  combatActive?: boolean
  isGm?: boolean
}>(), {
  players: () => [],
  submitting: false,
  pendingAction: '',
  autoSpeak: false,
  roundNumber: 1,
  combatActive: false,
  isGm: true,
})

const emit = defineEmits<{
  'exit-stage': []
  'toggle-voice': []
  'open-portraits': []
  'open-scene-image': []
  refresh: []
  speak: [key: string, text: string, opts?: { voice?: string }]
}>()

const router = useRouter()
const ambientPreset = ref<StageAmbientPreset>('none')
const stageRef = ref<InstanceType<typeof VnStageView> | null>(null)
const activeBeat = ref<VnBeatItem | null>(null)

const vnRound = computed(() =>
  extractLatestVnRound(props.gameLog, props.liveStory, props.roundNumber || props.game?.round_number || 1),
)
const activeSpeakerId = computed(() => stageRef.value?.activeSpeakerNpcId || activeBeat.value?.speakerId || '')
const activeEmotion = computed(() => activeBeat.value?.emotion || 'neutral')
const currentSceneName = computed(() => String(props.game?.scene || props.game?.world_name || '').trim())
const hasCustomSceneBg = computed(() => {
  const kind = String((props.game?.scene_image as Record<string, unknown> | undefined)?.kind || '')
  return Boolean(kind) && kind !== 'builtin'
})

const stageAssets = useStageAutoAssets({
  gameKey: toRef(props, 'gameKey'),
  npcs: toRef(props, 'npcs'),
  currentSceneName,
  hasCustomSceneBg,
  isGm: toRef(props, 'isGm'),
  combatActive: toRef(props, 'combatActive'),
  activeSpeakerId,
  activeEmotion,
  onRefresh: () => emit('refresh'),
})

function handleGenerateMissingPortrait() {
  const active = activeSpeakerId.value
  const missingList = stageAssets.missingPortraitNpcs.value
  const target = missingList.find((n) => n.id === active) || missingList[0]
  if (target) {
    void stageAssets.generateNpcPortrait(target.id, true)
  } else {
    emit('open-portraits')
  }
}

function handleReplayVoice(payload: { key: string; text: string; speakerId?: string; voiceProfile?: string }) {
  emit('speak', payload.key, payload.text, payload.voiceProfile ? { voice: payload.voiceProfile } : undefined)
}

defineExpose({
  stageRef,
  activeSpeakerId,
})
</script>

<template>
  <div
    class="flex-1 min-h-0 flex flex-col overflow-hidden"
    data-testid="play-stage-pane"
    :data-combat-active="combatActive || undefined"
  >
    <VnStageView
      ref="stageRef"
      compact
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
      :pending-action="pendingAction"
      :tts-speaking="Boolean(speakingKey)"
      :speaking-key="speakingKey"
      :auto-speak="autoSpeak"
      show-exit-button
      @exit-stage="emit('exit-stage')"
      @toggle-voice="emit('toggle-voice')"
      @replay-voice="handleReplayVoice"
      @update:ambient-preset="ambientPreset = $event"
      @beat-change="(beat) => { activeBeat = beat }"
    >
      <template #top-bar>
        <div v-if="stageAssets.autoProgressText.value && !stageAssets.busy.value" class="pointer-events-none flex justify-end px-3 pt-2">
          <span class="df-liquid-pill inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11.5px] text-[var(--accent-strong)]" data-testid="stage-auto-progress-pill">
            <Loader2 class="h-3 w-3 animate-spin shrink-0" aria-hidden="true" />
            <span>{{ stageAssets.autoProgressText.value }}</span>
          </span>
        </div>
        <div
          v-if="stageAssets.loaded.value && !stageAssets.dismissed.value && stageAssets.needsOnboarding.value"
          class="pointer-events-none px-3 pt-2.5"
        >
          <StageAssetGuideBar
            mode="trpg"
            :imagegen-available="stageAssets.imagegenAvailable.value"
            :policy="stageAssets.policy.value"
            :is-gm="isGm"
            :missing-scene-bg="!hasCustomSceneBg"
            :missing-portrait-count="stageAssets.missingPortraitNpcs.value.length"
            :busy="stageAssets.busy.value"
            :progress-text="stageAssets.progressText.value"
            @generate-starter="stageAssets.generateStarterPack()"
            @generate-scene-bg="stageAssets.generateSceneBg(false)"
            @generate-portraits="handleGenerateMissingPortrait"
            @enable-auto="stageAssets.setPolicy('auto_full')"
            @open-portraits="emit('open-portraits')"
            @open-scene-image="emit('open-scene-image')"
            @open-settings="router.push('/settings')"
            @dismiss="stageAssets.dismissGuide()"
          />
        </div>
      </template>
    </VnStageView>
  </div>
</template>
