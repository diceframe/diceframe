<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import { localizeCombatTerm } from './combatSupport'
import type { TeleportCast } from './useTeleportCast'
import type { RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  spell: RulesetCombatSpell | null | undefined
  grid: boolean
  placement: TeleportCast
}>()

const form = defineModel<string>('form', { default: '' })
const creatureType = defineModel<string>('creatureType', { default: '' })
const { t } = useAppLocale()

const forms = computed(() => props.spell?.summon_forms || [])
const creatureTypes = computed(() => props.spell?.summon_creature_types || [])
const selectedForm = computed(() => forms.value.find(item => item.id === form.value) || null)
// A form that carries its own creature type (Pact of the Chain forms) needs no type choice.
const showCreatureType = computed(() => (
  creatureTypes.value.length > 1 && !selectedForm.value?.creature_type
))
const range = computed(() => Math.max(0, Number(props.spell?.range_base ?? props.spell?.range ?? 0) || 0))
const isConstruct = computed(() => props.spell?.mode === 'construct')
const cellLabel = computed(() => t(isConstruct.value ? 'combatConstructCell' : 'combatSummonCell'))
const cellHint = computed(() => t(isConstruct.value ? 'combatConstructCellHint' : 'combatSummonCellHint'))
const distanceLabel = computed(() => t(isConstruct.value ? 'combatConstructDistance' : 'combatSummonDistance'))
const distanceHint = computed(() => t(
  isConstruct.value ? 'combatConstructDistanceHint' : 'combatSummonDistanceHint',
  { range: range.value },
))
const distance = computed({
  get: () => props.placement.distance,
  set: (value: number | string) => props.placement.setDistance(value),
})
</script>

<template>
  <div
    v-if="spell?.mode === 'summon' || spell?.mode === 'construct'"
    class="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-2.5 text-xs"
    data-testid="combat-summon-controls"
  >
    <label v-if="forms.length" class="block space-y-1">
      <span class="font-semibold text-[var(--text-secondary)]">{{ t('combatSummonForm') }}</span>
      <select
        v-model="form"
        class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
        data-testid="summon-form-select"
      >
        <option value="" disabled>{{ t('combatSummonFormPlaceholder') }}</option>
        <option v-for="item in forms" :key="item.id" :value="item.id">{{ item.name }}</option>
      </select>
    </label>

    <label v-if="showCreatureType" class="block space-y-1">
      <span class="font-semibold text-[var(--text-secondary)]">{{ t('combatSummonCreatureType') }}</span>
      <select
        v-model="creatureType"
        class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
        data-testid="summon-creature-type-select"
      >
        <option value="" disabled>{{ t('combatSummonCreatureTypePlaceholder') }}</option>
        <option v-for="ct in creatureTypes" :key="ct" :value="ct">{{ localizeCombatTerm(ct, t) }}</option>
      </select>
    </label>

    <template v-if="grid">
      <div class="flex flex-wrap items-center gap-2" data-testid="summon-cell-row">
        <span class="font-semibold text-[var(--text-secondary)]">{{ cellLabel }}</span>
        <template v-if="placement.usableCell">
          <code class="font-mono text-[var(--accent-strong)]" data-testid="summon-cell">
            {{ placement.usableCell.x }}, {{ placement.usableCell.y }}
          </code>
          <button
            type="button"
            class="h-6 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            data-testid="summon-clear"
            @click="placement.clearCell()"
          >
            {{ t('combatSpellPlaceClear') }}
          </button>
        </template>
        <span v-else class="text-[var(--text-muted)]" data-testid="summon-cell-hint">
          {{ cellHint }}
        </span>
      </div>
    </template>

    <template v-else>
      <label class="flex flex-wrap items-center gap-2">
        <span class="text-[var(--text-secondary)]">{{ distanceLabel }}</span>
        <input
          v-model.number="distance"
          type="number"
          step="5"
          class="w-20 h-7 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono text-xs text-[var(--text-primary)]"
          data-testid="summon-distance-input"
        >
      </label>
      <p class="text-[var(--text-muted)]" data-testid="summon-distance-hint">
        {{ distanceHint }}
      </p>
    </template>
  </div>
</template>
