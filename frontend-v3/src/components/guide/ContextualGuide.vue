<script setup lang="ts">
import { ref } from 'vue'
import { ChevronLeft, ChevronRight, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useOverlayA11y } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { useGuidedTour } from './useGuidedTour'

const { t } = useAppLocale()
const {
  active,
  activeSteps,
  currentStep,
  stepIndex,
  isLast,
  spotlightStyle,
  cardStyle,
  next,
  prev,
  skip,
} = useGuidedTour()

const cardEl = ref<HTMLElement | null>(null)
useOverlayA11y({
  active,
  container: cardEl,
  onClose: skip,
  trapFocus: true,
})
</script>

<template>
  <Teleport to="body">
    <div v-if="active && currentStep" class="fixed inset-0 z-[var(--z-guide)]" data-testid="contextual-guide">
      <div
        v-if="spotlightStyle"
        class="pointer-events-none fixed z-[var(--z-guide)] rounded-xl border-2 border-[var(--accent-strong)] shadow-[0_0_0_9999px_var(--guide-scrim)] transition-all duration-200"
        :style="spotlightStyle"
      />
      <div v-else class="fixed inset-0 z-[var(--z-guide)] bg-[var(--guide-scrim)]" />

      <section
        ref="cardEl"
        class="fixed z-[var(--z-guide-card)] rounded-2xl border border-[var(--accent-border)] bg-[var(--bg-surface-1)] p-4 shadow-2xl space-y-3 text-xs outline-none"
        :style="cardStyle"
        role="dialog"
        aria-modal="true"
        :aria-label="t(currentStep.titleKey)"
        tabindex="-1"
      >
        <div class="flex items-start justify-between gap-3">
          <div class="space-y-1 min-w-0">
            <span class="block text-[10.5px] font-mono text-[var(--accent-strong)]">{{ stepIndex + 1 }} / {{ activeSteps.length }}</span>
            <h3 class="df-display text-[15px] font-bold text-[var(--text-primary)]">{{ t(currentStep.titleKey) }}</h3>
          </div>
          <button
            type="button"
            class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer shrink-0"
            :aria-label="t('guideSkip')"
            @click="skip"
          >
            <X class="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
        <p class="text-[12px] leading-relaxed text-[var(--text-secondary)]">{{ t(currentStep.bodyKey) }}</p>
        <div class="flex items-center justify-between gap-2 pt-1">
          <DfButton size="xs" variant="ghost" @click="skip">{{ t('guideSkip') }}</DfButton>
          <div class="flex items-center gap-1.5">
            <DfButton v-if="stepIndex > 0" size="xs" variant="outline" @click="prev">
              <ChevronLeft class="h-3.5 w-3.5" />
              <span>{{ t('previous') }}</span>
            </DfButton>
            <DfButton size="xs" variant="primary" data-testid="contextual-guide-next" @click="next">
              <span>{{ isLast ? t('guideDone') : t('next') }}</span>
              <ChevronRight v-if="!isLast" class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </div>
      </section>
    </div>
  </Teleport>
</template>
