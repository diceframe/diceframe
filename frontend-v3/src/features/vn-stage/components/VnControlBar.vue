<script setup lang="ts">
import { computed, ref, type Component } from 'vue'
import {
  Ban,
  CloudRain,
  EyeOff,
  FastForward,
  Flower2,
  History,
  MessageSquareText,
  Moon,
  Pause,
  Play,
  ScanEye,
  Snowflake,
  Sparkles,
  Sun,
  Volume2,
  VolumeX,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import { useAppLocale } from '@/lib/i18n'
import { STAGE_AMBIENT_PRESETS, type StageAmbientPreset } from '../engine/types'

const props = withDefaults(defineProps<{
  autoPlay: boolean
  skipTyping: boolean
  autoSpeak: boolean
  ambientPreset: StageAmbientPreset
  canSweep?: boolean
  showExitButton?: boolean
}>(), {
  canSweep: false,
  showExitButton: true,
})

const emit = defineEmits<{
  toggleAuto: []
  toggleSkip: []
  openBacklog: []
  hideUi: []
  toggleVoice: []
  sweepPortrait: []
  'update:ambientPreset': [preset: StageAmbientPreset]
  exitStage: []
}>()

const { t } = useAppLocale()
const ambientOpen = ref(false)

const AMBIENT_META: Record<StageAmbientPreset, { labelKey: string; icon: Component }> = {
  none: { labelKey: 'vnStageAmbientNone', icon: Ban },
  warm: { labelKey: 'vnStageAmbientWarm', icon: Sun },
  night: { labelKey: 'vnStageAmbientNight', icon: Moon },
  rain: { labelKey: 'vnStageAmbientRain', icon: CloudRain },
  snow: { labelKey: 'vnStageAmbientSnow', icon: Snowflake },
  sakura: { labelKey: 'vnStageAmbientSakura', icon: Flower2 },
}

const ambientOptions = computed(() =>
  STAGE_AMBIENT_PRESETS.map((id) => ({
    id,
    label: t(AMBIENT_META[id].labelKey),
    icon: AMBIENT_META[id].icon,
  })),
)

function selectAmbient(preset: StageAmbientPreset) {
  emit('update:ambientPreset', preset)
  ambientOpen.value = false
}

function btnClass(active: boolean): string {
  return active
    ? 'text-[var(--accent-strong)] bg-[var(--accent-soft)] border-[var(--accent-border)]/50 hover:bg-[var(--accent-soft)]'
    : 'text-[var(--text-secondary)]/85 hover:text-[var(--text-primary)] hover:bg-[var(--inset-highlight)]'
}
</script>

<template>
  <nav
    class="vn-inline-controls inline-flex flex-wrap items-center justify-end gap-0.5 sm:gap-1"
    :aria-label="t('vnStageAriaLabel')"
  >
    <DfButton
      variant="ghost"
      size="xs"
      :class="btnClass(autoPlay)"
      :aria-pressed="autoPlay"
      :aria-label="autoPlay ? t('vnStageAutoOn') : t('vnStageAuto')"
      :title="autoPlay ? t('vnStageAutoOn') : t('vnStageAuto')"
      @click="emit('toggleAuto')"
    >
      <Pause v-if="autoPlay" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <Play v-else class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span class="hidden sm:inline">{{ t('vnStageAuto') }}</span>
    </DfButton>

    <DfButton
      variant="ghost"
      size="xs"
      :class="btnClass(skipTyping)"
      :aria-pressed="skipTyping"
      :aria-label="skipTyping ? t('vnStageSkipOn') : t('vnStageSkip')"
      :title="skipTyping ? t('vnStageSkipOn') : t('vnStageSkip')"
      @click="emit('toggleSkip')"
    >
      <FastForward class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span class="hidden sm:inline">{{ t('vnStageSkip') }}</span>
    </DfButton>

    <DfButton
      variant="ghost"
      size="xs"
      :class="btnClass(false)"
      :aria-label="t('vnStageBacklog')"
      :title="t('vnStageBacklog')"
      @click="emit('openBacklog')"
    >
      <History class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span class="hidden sm:inline">{{ t('vnStageBacklog') }}</span>
    </DfButton>

    <DfButton
      variant="ghost"
      size="xs"
      :class="btnClass(autoSpeak)"
      :aria-pressed="autoSpeak"
      :aria-label="autoSpeak ? t('vnStageVoiceMute') : t('vnStageVoice')"
      :title="autoSpeak ? t('vnStageVoiceMute') : t('vnStageVoice')"
      @click="emit('toggleVoice')"
    >
      <Volume2 v-if="autoSpeak" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <VolumeX v-else class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
    </DfButton>

    <DfPopover v-model:open="ambientOpen" side="top" align="end" width="w-44">
      <template #trigger>
        <DfButton
          variant="ghost"
          size="xs"
          :class="btnClass(props.ambientPreset !== 'none')"
          :aria-label="t('vnStageAmbient')"
          :title="t('vnStageAmbient')"
        >
          <Sparkles class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span class="hidden md:inline">{{ t('vnStageAmbient') }}</span>
        </DfButton>
      </template>

      <div class="flex flex-col gap-0.5 p-0.5">
        <DfButton
          v-for="opt in ambientOptions"
          :key="opt.id"
          :variant="props.ambientPreset === opt.id ? 'accent-soft' : 'ghost'"
          size="xs"
          class="w-full justify-start"
          :aria-pressed="props.ambientPreset === opt.id"
          @click="selectAmbient(opt.id)"
        >
          <component :is="opt.icon" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{{ opt.label }}</span>
        </DfButton>
      </div>
    </DfPopover>

    <DfButton
      v-if="canSweep"
      variant="ghost"
      size="xs"
      :class="btnClass(false)"
      data-testid="vn-stage-sweep-btn"
      :aria-label="t('vnStageFullBodySweep')"
      :title="t('vnStageFullBodySweep')"
      @click="emit('sweepPortrait')"
    >
      <ScanEye class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span class="hidden lg:inline">{{ t('vnStageFullBodySweep') }}</span>
    </DfButton>

    <DfButton
      variant="ghost"
      size="xs"
      :class="btnClass(false)"
      :aria-label="t('vnStageHideUi')"
      :title="t('vnStageHideUi')"
      @click="emit('hideUi')"
    >
      <EyeOff class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
    </DfButton>

    <DfButton
      v-if="showExitButton"
      variant="ghost"
      size="xs"
      :class="btnClass(false)"
      :aria-label="t('vnStageExitToStream')"
      :title="t('vnStageExitToStream')"
      @click="emit('exitStage')"
    >
      <MessageSquareText class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span class="hidden sm:inline">{{ t('vnStageExitToStream') }}</span>
    </DfButton>
  </nav>
</template>

<style scoped>
.vn-inline-controls :deep(button) {
  height: 1.75rem;
  padding-inline: 0.45rem;
  font-size: 12px;
  letter-spacing: 0.02em;
}
</style>
