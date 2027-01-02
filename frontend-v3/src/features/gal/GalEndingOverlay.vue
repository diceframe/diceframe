<script setup lang="ts">
import { computed } from 'vue'
import { Award, History, RotateCcw, Sparkles } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { AdventureEndingInfo } from '@/pages/play/playAdventureHelpers'
import {
  clampAffectionPercent,
  resolveBondBadgeVariant,
  resolveBondName,
  resolveBondTierLabel,
  type BondItem,
} from './galHelpers'

const props = withDefaults(defineProps<{
  ending: AdventureEndingInfo
  bonds?: BondItem[]
  busy?: boolean
  canRewind?: boolean
}>(), {
  bonds: () => [],
  busy: false,
  canRewind: true,
})

const emit = defineEmits<{
  'review-backlog': []
  'rewind-branch': []
  'new-playthrough': []
}>()

const { t } = useAppLocale()

const summaryText = computed(() =>
  props.ending.endingDescription || t('galEndingSummaryFallback'),
)

const displayBonds = computed(() =>
  (props.bonds || [])
    .map(b => ({
      ...b,
      displayName: resolveBondName(b),
      percent: clampAffectionPercent(b.score),
    }))
    .filter(b => Boolean(b.displayName)),
)
</script>

<template>
  <div
    class="pointer-events-auto h-full w-full flex items-center justify-center bg-[var(--overlay-scrim-deep)]/75 px-4 py-8 overflow-y-auto"
    data-testid="gal-ending-overlay"
    role="region"
    :aria-label="ending.endingName || t('galEndingBadge')"
  >
    <div class="df-liquid-glass df-hero-frame w-full max-w-xl rounded-3xl border border-[var(--accent-border)] p-6 sm:p-8 text-center space-y-5 shadow-2xl">
      <div class="flex justify-center">
        <DfBadge variant="accent" size="md">
          <Award class="h-3.5 w-3.5 mr-1" aria-hidden="true" />
          <span>{{ t('galEndingBadge') }}</span>
        </DfBadge>
      </div>

      <div class="space-y-2">
        <h2 class="df-display text-2xl sm:text-3xl font-bold text-[var(--text-primary)]">
          {{ ending.endingName || ending.endingNodeId || t('galEndingBadge') }}
        </h2>
        <p class="text-sm text-[var(--text-secondary)] leading-relaxed">
          {{ summaryText }}
        </p>
      </div>

      <div
        v-if="displayBonds.length"
        class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-4 text-left space-y-2.5"
      >
        <div class="text-xs font-semibold text-[var(--text-primary)]">
          {{ t('galAffectionTitle') }}
        </div>
        <div class="space-y-2">
          <div
            v-for="bond in displayBonds"
            :key="bond.subject || bond.displayName"
            class="space-y-1"
          >
            <div class="flex items-center justify-between gap-2 text-xs">
              <span class="font-medium text-[var(--text-primary)] truncate">{{ bond.displayName }}</span>
              <div class="flex items-center gap-1.5 shrink-0">
                <span class="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                  {{ t('galAffectionScoreLabel', { score: bond.score ?? 0 }) }}
                </span>
                <DfBadge :variant="resolveBondBadgeVariant(bond.tier)" size="sm">
                  {{ resolveBondTierLabel(bond.tier, t) }}
                </DfBadge>
              </div>
            </div>
            <div class="h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
              <div
                class="h-full rounded-full bg-[var(--accent-strong)]"
                :style="{ width: `${bond.percent}%` }"
              />
            </div>
          </div>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-center gap-2.5 pt-1">
        <DfButton
          size="md"
          variant="outline"
          data-testid="gal-ending-backlog-btn"
          @click="emit('review-backlog')"
        >
          <History class="h-4 w-4" aria-hidden="true" />
          <span>{{ t('galEndingReviewBacklog') }}</span>
        </DfButton>
        <DfButton
          v-if="canRewind"
          size="md"
          variant="outline"
          :disabled="busy"
          data-testid="gal-ending-rewind-btn"
          @click="emit('rewind-branch')"
        >
          <RotateCcw class="h-4 w-4" aria-hidden="true" />
          <span>{{ t('galEndingRewindBranch') }}</span>
        </DfButton>
        <DfButton
          size="md"
          variant="primary"
          :disabled="busy"
          data-testid="gal-ending-new-btn"
          @click="emit('new-playthrough')"
        >
          <Sparkles class="h-4 w-4" aria-hidden="true" />
          <span>{{ t('galEndingNewPlaythrough') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
