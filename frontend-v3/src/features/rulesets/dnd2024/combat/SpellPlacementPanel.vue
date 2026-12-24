<script setup lang="ts">
import { computed } from 'vue'
import { Crosshair, RotateCcw, Target } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { GridPoint } from './battleView'
import type { RulesetCombatActor } from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  canPlace: boolean
  placing: boolean
  origin: GridPoint | null
  aimMode: boolean
  aimDegrees: number | null
  theater: boolean
  needsChosen: boolean
  anchorName: string
  affectedNames: string[]
  previewPending: boolean
  previewError: string
  /** True when the backend cannot dry-run this action (e.g. enemy spellcasting). */
  previewUnavailable?: boolean
  /** Show the preview block even without a clicked origin (aimed capability). */
  previewActive?: boolean
  targetLimit: number
  repeatTargets: boolean
  needsTargets: boolean
  legalTargets: RulesetCombatActor[]
}>(), {
  previewUnavailable: false,
  previewActive: false,
})

const targets = defineModel<string[]>('targets', { required: true })
const targetCount = defineModel<number>('targetCount', { required: true })

const emit = defineEmits<{
  toggle: []
  clear: []
}>()

const { t } = useAppLocale()
const hasCast = computed(() => Boolean(props.previewActive || props.origin || props.anchorName))
const affectedText = computed(() => props.affectedNames.join(', '))

function setTargetAt(index: number, value: string): void {
  const next = targets.value.slice()
  next[index] = value
  targets.value = next
}

function setCount(next: number): void {
  const clamped = Math.max(1, Math.min(props.targetLimit, Math.floor(next || 1)))
  targetCount.value = clamped
  const list = targets.value.slice(0, clamped)
  while (list.length < clamped) {
    const distinct = props.repeatTargets
      ? props.legalTargets[0]?.actor_id || ''
      : props.legalTargets.find(item => !list.includes(item.actor_id))?.actor_id || ''
    list.push(distinct)
  }
  targets.value = list
}
</script>

<template>
  <div class="space-y-2">
    <!-- Area Placement / Facing Row -->
    <div v-if="canPlace" class="flex flex-wrap items-center gap-2">
      <DfButton
        size="xs"
        :variant="placing ? 'primary' : 'outline'"
        data-testid="combat-spell-place"
        @click="emit('toggle')"
      >
        <Crosshair class="h-3.5 w-3.5" />
        <span>{{ placing ? t('cancel') : (aimMode ? t('combatSpellPlaceAim') : t('combatSpellPlacePoint')) }}</span>
      </DfButton>
      <template v-if="origin">
        <span class="text-xs font-mono text-[var(--accent-strong)]" data-testid="combat-spell-origin">
          {{ aimMode ? t('combatSpellAimAt') : t('combatSpellOriginAt') }}
          ({{ origin.x }}, {{ origin.y }})
          <template v-if="aimMode && aimDegrees !== null"> · {{ aimDegrees }}°</template>
        </span>
        <DfButton size="xs" variant="ghost" data-testid="combat-spell-place-clear" @click="emit('clear')">
          <RotateCcw class="h-3 w-3" />
          <span>{{ t('combatSpellPlaceClear') }}</span>
        </DfButton>
      </template>
    </div>

    <!-- Placement Hints -->
    <p v-if="placing" class="text-[11px] text-[var(--accent-strong)]" data-testid="combat-spell-place-hint">
      {{ aimMode ? t('combatSpellPlaceAimHint') : t('combatSpellPlaceHint') }}
    </p>
    <p v-else-if="theater" class="text-[11px] text-[var(--text-muted)]" data-testid="combat-spell-place-theater">
      {{ t('combatSpellPlaceTheater') }}
    </p>
    <p v-else-if="anchorName" class="text-[11px] text-[var(--text-secondary)]" data-testid="combat-spell-anchor">
      {{ t('combatSpellAnchorFallback', { name: anchorName }) }}
    </p>
    <p v-else-if="origin && needsChosen" class="text-[11px] text-[var(--text-muted)]">
      {{ t('combatSpellNeedsChosen') }}
    </p>

    <!-- Dry-Run Affected Preview -->
    <template v-if="hasCast && !placing">
      <p v-if="previewError" class="text-xs text-[var(--danger)]" data-testid="combat-spell-preview-error">
        {{ previewError }}
      </p>
      <div
        v-else-if="affectedNames.length"
        class="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] px-2.5 py-2 space-y-0.5"
        data-testid="combat-spell-preview"
      >
        <p class="text-xs font-medium text-[var(--accent-strong)]">
          {{ t('combatSpellPreviewAffected') }}: {{ affectedText }}
        </p>
        <p class="text-[10.5px] text-[var(--text-muted)]" data-testid="combat-spell-preview-note">
          {{ t('combatSpellPreviewNote') }}
        </p>
      </div>
      <p
        v-else-if="previewUnavailable"
        class="text-[11px] text-[var(--text-muted)]"
        data-testid="combat-spell-preview-unavailable"
      >
        {{ t('combatSpellPreviewUnavailable') }}
      </p>
      <p
        v-else-if="!previewPending"
        class="text-[11px] text-[var(--text-muted)]"
        data-testid="combat-spell-preview-none"
      >
        {{ t('combatSpellPreviewNone') }}
      </p>
    </template>

    <!-- Multi-Target / Multi-Beam Selectors -->
    <div v-if="needsTargets" class="space-y-2 pt-1">
      <div v-if="targetLimit > 1" class="flex items-center justify-between gap-2 text-xs">
        <span class="inline-flex items-center gap-1 text-[var(--text-muted)]">
          <Target class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ repeatTargets ? t('combatSpellBeamCount') : t('combatSpellTargetCount') }}</span>
        </span>
        <div class="flex items-center gap-1">
          <button
            v-for="n in targetLimit"
            :key="n"
            type="button"
            class="h-6 min-w-[24px] px-1.5 rounded border text-xs font-mono cursor-pointer transition-colors"
            :class="targetCount === n
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="setCount(n)"
          >
            {{ n }}
          </button>
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
        <label
          v-for="(entry, index) in targets"
          :key="index"
          class="block text-xs text-[var(--text-muted)] space-y-1"
        >
          <span>
            {{ repeatTargets ? t('combatSpellBeamSlot', { index: index + 1 }) : t('rulesetSelectTarget') }}
            <template v-if="!repeatTargets && targets.length > 1"> #{{ index + 1 }}</template>
          </span>
          <select
            :value="entry"
            :data-testid="`spell-target-${index}`"
            class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
            @change="setTargetAt(index, ($event.target as HTMLSelectElement).value)"
          >
            <option value="">{{ t('combatNone') }}</option>
            <option
              v-for="actor in legalTargets"
              :key="actor.actor_id"
              :value="actor.actor_id"
              :disabled="!repeatTargets && targets.some((id, i) => i !== index && id === actor.actor_id)"
            >
              {{ actor.name }}<template v-if="actor.hp !== undefined || actor.max_hp !== undefined"> (HP {{ actor.hp ?? '?' }}/{{ actor.max_hp ?? '?' }})</template>
            </option>
          </select>
        </label>
      </div>
    </div>
  </div>
</template>

<style scoped>
</style>
