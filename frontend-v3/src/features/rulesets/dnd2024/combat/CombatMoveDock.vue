<script setup lang="ts">
import { Footprints } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { GridCombat } from './useGridCombat'

defineProps<{
  grid: GridCombat
  remaining: number
  canStage: boolean
  busy?: boolean
}>()

const distance = defineModel<number>('distance', { required: true })
const emit = defineEmits<{ stage: [] }>()
const { t } = useAppLocale()
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2.5" data-mode="move">
    <template v-if="grid.isGrid">
      <p class="text-xs text-[var(--text-muted)]">{{ grid.moveHint }}</p>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-xs text-[var(--text-secondary)]" data-testid="grid-move-cell">
          {{ grid.targetCellLabel }}:
          <strong class="font-mono text-[var(--accent-strong)] ml-1">
            {{ grid.selectedCell ? grid.cellLabel(grid.selectedCell) : t('combatNone') }}
          </strong>
        </span>
        <DfButton size="xs" variant="primary" :disabled="!canStage || busy" :loading="busy" @click="emit('stage')">
          <Footprints class="h-3.5 w-3.5" />
          <span>{{ t('combatMoveBtn') }}</span>
        </DfButton>
      </div>
      <div class="text-[11px] font-mono text-[var(--text-muted)]">{{ grid.moveRangeText }}</div>
    </template>
    <template v-else>
      <p class="text-xs text-[var(--text-muted)]">{{ t('combatTheaterMoveHint') }}</p>
      <div class="flex flex-wrap items-center gap-2">
        <input
          v-model.number="distance"
          type="number"
          :min="-remaining"
          :max="remaining"
          step="5"
          class="w-24 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs font-mono"
        >
        <DfButton size="xs" variant="primary" :disabled="!canStage || busy" :loading="busy" @click="emit('stage')">
          <Footprints class="h-3.5 w-3.5" />
          <span>{{ t('combatMoveBtn') }}</span>
        </DfButton>
      </div>
      <div class="text-[11px] font-mono text-[var(--text-muted)]">
        ± {{ remaining }} {{ t('combatFeetUnit') }}
      </div>
    </template>
  </div>
</template>

<style scoped>
</style>
