<script setup lang="ts">
import { computed } from 'vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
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
  !isRemains.value && creatureTypes.value.length > 1 && !selectedForm.value?.creature_type
))
const range = computed(() => Math.max(0, Number(props.spell?.range_base ?? props.spell?.range ?? 0) || 0))
const isConstruct = computed(() => props.spell?.mode === 'construct')
// Remains summons rise from the corpse's own space; there is no placement to pick.
const isRemains = computed(() => (
  props.spell?.mode === 'summon' && props.spell?.summon_kind === 'remains'
))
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

function setDistanceInput(raw: string | number) {
  if (typeof raw === 'number') {
    distance.value = raw
    return
  }
  const parsed = parseFloat(raw)
  distance.value = Number.isNaN(parsed) ? raw : parsed
}
</script>

<template>
  <div
    v-if="spell?.mode === 'summon' || spell?.mode === 'construct'"
    class="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-2.5 text-xs"
    data-testid="combat-summon-controls"
  >
    <DfField v-if="forms.length && !isRemains" for-id="summon-form-select" :label="t('combatSummonForm')" class="space-y-1">
      <template #default="{ id }">
        <DfSelect
          :id="id"
          v-model="form"
          size="xs"
          class="pl-2"
          data-testid="summon-form-select"
        >
          <option value="" disabled>{{ t('combatSummonFormPlaceholder') }}</option>
          <option v-for="item in forms" :key="item.id" :value="item.id">{{ item.name }}</option>
        </DfSelect>
      </template>
    </DfField>

    <DfField v-if="showCreatureType" for-id="summon-creature-type-select" :label="t('combatSummonCreatureType')" class="space-y-1">
      <template #default="{ id }">
        <DfSelect
          :id="id"
          v-model="creatureType"
          size="xs"
          class="pl-2"
          data-testid="summon-creature-type-select"
        >
          <option value="" disabled>{{ t('combatSummonCreatureTypePlaceholder') }}</option>
          <option v-for="ct in creatureTypes" :key="ct" :value="ct">{{ localizeCombatTerm(ct, t) }}</option>
        </DfSelect>
      </template>
    </DfField>

    <template v-if="grid && !isRemains">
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

    <template v-else-if="!isRemains">
      <label class="flex flex-wrap items-center gap-2" for="summon-distance-input">
        <span class="text-[var(--text-secondary)]">{{ distanceLabel }}</span>
        <DfInput
          id="summon-distance-input"
          type="number"
          step="5"
          class="w-20 h-7 rounded px-2 font-mono text-xs"
          data-testid="summon-distance-input"
          :model-value="distance"
          @update:model-value="setDistanceInput"
        />
      </label>
      <p class="text-[var(--text-muted)]" data-testid="summon-distance-hint">
        {{ distanceHint }}
      </p>
    </template>
  </div>
</template>
