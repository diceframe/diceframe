<script setup lang="ts">
import { computed } from 'vue'
import { ChevronLeft, ChevronRight, RotateCcw, SkipForward } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import {
  advanceTurn,
  buildInitialTurnTracker,
  readManualTurnTracker,
  setCurrentTurn,
  turnTokens,
  type ManualTurnTracker,
} from './tacticalTurn'

const props = withDefaults(defineProps<{
  scene: TacticalSceneProjection | null
  isGm?: boolean
}>(), { isGm: false })

const emit = defineEmits<{
  'set-turn': [tracker: ManualTurnTracker]
}>()

const { t } = useAppLocale()

const tracker = computed(() => readManualTurnTracker(props.scene))
const tokens = computed(() => turnTokens(props.scene))
const entries = computed(() => {
  const byId = new Map(tokens.value.map(token => [token.id, token.name]))
  return (tracker.value?.order || []).map((id, index) => ({
    id,
    name: byId.get(id) || id,
    index,
  }))
})

function startOrder() {
  const next = buildInitialTurnTracker(props.scene)
  if (next.order.length) emit('set-turn', next)
}

function step(delta: 1 | -1) {
  if (!props.isGm || !tracker.value) return
  emit('set-turn', advanceTurn(tracker.value, delta))
}

function jump(index: number) {
  if (!props.isGm || !tracker.value) return
  emit('set-turn', setCurrentTurn(tracker.value, index))
}
</script>

<template>
  <div
    v-if="tracker?.active && entries.length"
    class="shrink-0 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 px-3 py-1.5 flex flex-wrap items-center gap-2"
    data-testid="manual-turn-tracker"
  >
    <span class="text-[11px] font-semibold text-[var(--accent-strong)] shrink-0">
      {{ t('tacticalTurnTitle') }} · {{ t('tacticalTurnRound', { round: tracker.round }) }}
    </span>
    <div class="flex items-center gap-1 min-w-0 flex-1 overflow-x-auto">
      <button
        v-for="entry in entries"
        :key="entry.id"
        type="button"
        :disabled="!isGm"
        class="shrink-0 h-6 px-2 rounded-md border text-[11px] font-medium transition-colors disabled:cursor-default"
        :class="entry.index === tracker.current
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
          : tracker.acted.includes(entry.id)
            ? 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)] line-through'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
        @click="jump(entry.index)"
      >
        {{ entry.name }}
      </button>
    </div>
    <div v-if="isGm" class="flex items-center gap-1 shrink-0">
      <button
        type="button"
        class="h-7 w-7 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] disabled:opacity-40 cursor-pointer"
        :disabled="tracker.current <= 0"
        :title="t('tacticalTurnPrev')"
        :aria-label="t('tacticalTurnPrev')"
        @click="step(-1)"
      >
        <ChevronLeft class="h-3.5 w-3.5 mx-auto" />
      </button>
      <DfButton size="xs" variant="primary" @click="step(1)">
        <SkipForward class="h-3 w-3" />
        <span>{{ t('tacticalTurnNext') }}</span>
      </DfButton>
      <button
        type="button"
        class="h-7 w-7 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer"
        :title="t('tacticalTurnReset')"
        :aria-label="t('tacticalTurnReset')"
        @click="startOrder"
      >
        <RotateCcw class="h-3.5 w-3.5 mx-auto" />
      </button>
    </div>
  </div>

  <div
    v-else-if="isGm && scene && tokens.length"
    class="shrink-0 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 px-3 py-1.5 flex items-center justify-between gap-2"
    data-testid="manual-turn-start"
  >
    <span class="text-[11px] text-[var(--text-secondary)]">{{ t('tacticalTurnIdleHint') }}</span>
    <DfButton size="xs" variant="outline" @click="startOrder">
      <ChevronRight class="h-3 w-3" />
      <span>{{ t('tacticalTurnStart') }}</span>
    </DfButton>
  </div>
</template>
