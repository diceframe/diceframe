<script setup lang="ts">
import { computed } from 'vue'
import { ChevronDown, ChevronLeft, Loader2, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { CanonicalEmotion, VnBeatItem } from '../engine/types'

const props = withDefaults(defineProps<{
  beat: VnBeatItem | null
  visibleText: string
  isTyping: boolean
  isStreaming?: boolean
  pendingAction?: string
  isAtTail: boolean
  canGoBack?: boolean
  beatIndex: number
  beatCount: number
  speaking?: boolean
  compact?: boolean
}>(), {
  isStreaming: false,
  pendingAction: '',
  canGoBack: false,
  speaking: false,
  compact: false,
})

const emit = defineEmits<{
  advance: []
  back: []
  replayVoice: [beat: VnBeatItem]
}>()

const { t } = useAppLocale()

const EMOTION_LABEL_KEYS: Record<CanonicalEmotion, string> = {
  neutral: 'vnStageEmotionNeutral',
  happy: 'vnStageEmotionHappy',
  shy: 'vnStageEmotionShy',
  angry: 'vnStageEmotionAngry',
  sad: 'vnStageEmotionSad',
  surprised: 'vnStageEmotionSurprised',
  serious: 'vnStageEmotionSerious',
  smug: 'vnStageEmotionSmug',
}

const speakerLabel = computed(() => {
  if (!props.beat || props.beat.kind === 'narration') return ''
  return props.beat.speakerName || props.beat.speakerId || ''
})

const showEmotionBadge = computed(() => {
  return Boolean(props.beat && props.beat.kind === 'dialogue' && props.beat.emotion !== 'neutral')
})

const emotionLabel = computed(() => {
  if (!props.beat) return ''
  return t(EMOTION_LABEL_KEYS[props.beat.emotion] || 'vnStageEmotionNeutral')
})

const progressLabel = computed(() => {
  if (props.beatCount <= 0) return ''
  return t('vnStageBeatProgress', {
    current: Math.min(props.beatIndex + 1, props.beatCount),
    total: props.beatCount,
  })
})
</script>

<template>
  <section
    class="vn-dialog-curtain df-on-media relative w-full pointer-events-none"
    :class="{ 'vn-dialog-compact': compact }"
    :aria-label="t('vnStageAriaLabel')"
  >
    <!-- Smooth top feather fading from fully transparent into the cinema dark curtain -->
    <div
      class="vn-curtain-feather pointer-events-none w-full"
      :class="compact ? 'h-8' : 'h-12'"
      aria-hidden="true"
    />

    <div
      class="vn-curtain-body pointer-events-auto w-full"
      :class="compact ? 'pb-2' : 'pb-[calc(0.875rem+env(safe-area-inset-bottom))]'"
    >
      <div class="w-full max-w-[1160px] mx-auto pl-5 pr-14 sm:pl-10 sm:pr-20">
        <!-- Header row: large cinematic nameplate + subtle emotion tag | inline controls -->
        <div
          class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5"
          :class="compact ? 'pt-0.5 pb-1 min-h-[32px]' : 'pt-1 pb-2 min-h-[38px]'"
        >
          <div class="flex items-center gap-3 min-w-0">
            <Transition name="vn-nameplate" mode="out-in">
              <div
                v-if="speakerLabel"
                :key="speakerLabel"
                class="flex items-center gap-2.5 min-w-0"
              >
                <span
                  class="vn-nameplate-bar h-5 w-[3px] rounded-full bg-[var(--accent-strong)] shrink-0"
                  aria-hidden="true"
                />
                <span
                  class="vn-text-shadow df-display leading-tight font-bold tracking-wide text-[var(--text-primary)] truncate max-w-[52vw]"
                  :class="compact ? 'text-[17px] sm:text-[19px]' : 'text-[20px] sm:text-[23px]'"
                >
                  {{ speakerLabel }}
                </span>
              </div>
              <span
                v-else-if="beat && beat.kind === 'narration'"
                key="narration"
                class="vn-text-shadow text-[12px] font-medium tracking-[0.18em] uppercase text-[var(--text-muted)]"
              >
                {{ t('vnStageNarrationLabel') }}
              </span>
            </Transition>

            <span
              v-if="showEmotionBadge"
              class="inline-flex items-center px-2 py-0.5 rounded-full border border-[var(--accent-border)]/70 bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--accent-strong)] shrink-0"
            >
              {{ emotionLabel }}
            </span>
          </div>

          <div class="flex flex-wrap items-center justify-end gap-1 shrink-0">
            <span
              v-if="progressLabel"
              class="vn-text-shadow text-[11.5px] font-mono text-[var(--text-muted)] px-1 tabular-nums"
            >
              {{ progressLabel }}
            </span>

            <DfButton
              v-if="canGoBack"
              variant="ghost"
              size="icon"
              class="h-7 w-7 rounded-lg text-[var(--text-secondary)]/85 hover:text-[var(--text-primary)] hover:bg-[var(--inset-highlight)]"
              :aria-label="t('vnStagePreviousBeat')"
              :title="t('vnStagePreviousBeat')"
              @click="emit('back')"
            >
              <ChevronLeft class="h-3.5 w-3.5" aria-hidden="true" />
            </DfButton>

            <DfButton
              v-if="beat && beat.text"
              variant="ghost"
              size="icon"
              class="h-7 w-7 rounded-lg hover:bg-[var(--inset-highlight)]"
              :class="speaking ? 'text-[var(--accent-strong)] bg-[var(--accent-soft)]' : 'text-[var(--text-secondary)]/85 hover:text-[var(--text-primary)]'"
              :aria-label="speaking ? t('vnStageStopVoice') : t('vnStageReplayVoice')"
              :title="speaking ? t('vnStageStopVoice') : t('vnStageReplayVoice')"
              @click="emit('replayVoice', beat)"
            >
              <Volume2 class="h-3.5 w-3.5" aria-hidden="true" />
            </DfButton>

            <span
              v-if="$slots.controls"
              class="hidden sm:inline-block h-3.5 w-px bg-[var(--border-default)]/70 mx-1"
              aria-hidden="true"
            />
            <slot name="controls" />
          </div>
        </div>

        <!-- Subtle theme-accent divider hairline -->
        <div
          class="vn-curtain-rule h-px w-full"
          :class="compact ? 'mb-1.5' : 'mb-2.5'"
          aria-hidden="true"
        />

        <!-- Dialogue body: clean cinema reading surface, click anywhere to advance -->
        <DfButton
          variant="ghost"
          type="button"
          class="w-full h-auto px-0 border-0 rounded-none items-start justify-start text-left whitespace-normal font-normal hover:bg-transparent active:bg-transparent focus-visible:ring-1 focus-visible:ring-[var(--accent-border)]/70"
          :class="compact ? 'min-h-[56px] pt-0 pb-1' : 'min-h-[76px] sm:min-h-[86px] pt-0.5 pb-2'"
          :aria-label="t('vnStageAdvanceHint')"
          @click="emit('advance')"
        >
          <div
            class="w-full flex flex-col justify-between"
            :class="compact ? 'gap-1 min-h-[52px]' : 'gap-2 min-h-[72px] sm:min-h-[80px]'"
          >
            <div
              v-if="isStreaming && pendingAction"
              class="flex flex-col gap-1.5"
              data-testid="vn-pending-scene-banner"
            >
              <p class="vn-text-shadow inline-flex items-center gap-2 text-[15.5px] font-medium text-[var(--accent-strong)]">
                <Loader2 class="h-4 w-4 animate-spin shrink-0" aria-hidden="true" />
                <span>{{ t('vnStagePendingScene') }}</span>
              </p>
              <p class="vn-text-shadow text-[13.5px] text-[var(--text-secondary)] truncate">
                {{ pendingAction }}
              </p>
            </div>
            <p
              v-else-if="beat && visibleText"
              class="vn-text-shadow whitespace-pre-wrap break-words"
              :class="[
                beat.kind === 'narration' ? 'text-[var(--text-secondary)]' : 'text-[var(--text-primary)]',
                compact ? 'max-h-[132px] overflow-y-auto pr-1 text-[15px] leading-[1.68]' : 'text-[16px] sm:text-[17.5px] leading-[1.78]',
              ]"
            >
              <span>{{ visibleText }}</span>
              <span
                v-if="isTyping"
                class="inline-block w-1.5 h-4 ml-1 align-middle rounded-sm bg-[var(--accent-strong)] animate-pulse"
                aria-hidden="true"
              />
            </p>
            <p
              v-else-if="isStreaming"
              class="vn-text-shadow inline-flex items-center gap-2 text-[15px] text-[var(--text-secondary)]"
            >
              <Loader2 class="h-4 w-4 animate-spin text-[var(--accent-strong)]" aria-hidden="true" />
              <span>{{ t('vnStageGenerating') }}</span>
            </p>
            <p v-else class="vn-text-shadow text-[15px] text-[var(--text-muted)]">
              {{ t('vnStageEmptyLine') }}
            </p>

            <div class="flex items-center justify-end gap-2 min-h-[18px]">
              <span
                v-if="isStreaming"
                class="vn-text-shadow inline-flex items-center gap-1.5 text-[11.5px] text-[var(--accent-strong)]"
              >
                <Loader2 class="h-3 w-3 animate-spin" aria-hidden="true" />
                {{ t('vnStageGenerating') }}
              </span>
              <span
                v-else-if="beat && !isAtTail"
                class="vn-advance-glyph inline-flex items-center gap-1.5 text-[var(--accent-strong)]"
                aria-hidden="true"
              >
                <ChevronDown class="h-4 w-4" />
              </span>
            </div>
          </div>
        </DfButton>

        <!-- Ultra-thin bottom composer slot (shown only at tail of round) -->
        <div
          v-if="isAtTail && $slots.composer"
          class="pt-2 border-t border-[var(--border-subtle)]/70"
        >
          <slot name="composer" />
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.vn-curtain-feather {
  background: linear-gradient(
    to bottom,
    transparent 0%,
    color-mix(in srgb, var(--overlay-scrim-deep) 38%, transparent) 52%,
    color-mix(in srgb, var(--overlay-scrim-deep) 78%, transparent) 100%
  );
}

.vn-curtain-body {
  background: linear-gradient(
    to bottom,
    color-mix(in srgb, var(--overlay-scrim-deep) 78%, transparent) 0%,
    color-mix(in srgb, var(--overlay-scrim-deep) 88%, transparent) 58%,
    color-mix(in srgb, var(--overlay-scrim-deep) 94%, transparent) 100%
  );
}

.vn-curtain-rule {
  background: linear-gradient(
    to right,
    color-mix(in srgb, var(--accent-strong) 58%, transparent) 0%,
    color-mix(in srgb, var(--border-default) 42%, transparent) 32%,
    transparent 88%
  );
}

.vn-nameplate-bar {
  box-shadow: 0 0 10px color-mix(in srgb, var(--accent-strong) 55%, transparent);
}

.vn-text-shadow {
  text-shadow: 0 1px 10px color-mix(in srgb, var(--overlay-scrim-deep) 88%, transparent);
}

.vn-nameplate-enter-active,
.vn-nameplate-leave-active {
  transition: opacity 0.22s ease, transform 0.22s ease;
}
.vn-nameplate-enter-from {
  opacity: 0;
  transform: translateX(-8px);
}
.vn-nameplate-leave-to {
  opacity: 0;
  transform: translateX(6px);
}

.vn-advance-glyph {
  animation: vn-advance-bob 1.15s ease-in-out infinite;
}

@keyframes vn-advance-bob {
  0%, 100% {
    transform: translateY(0);
    opacity: 0.78;
  }
  50% {
    transform: translateY(4px);
    opacity: 1;
  }
}

@media (prefers-reduced-motion: reduce) {
  .vn-advance-glyph {
    animation: none;
  }
  .vn-nameplate-enter-active,
  .vn-nameplate-leave-active {
    transition: none;
  }
}
</style>
