<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { ABILITY_KEYS, isPlainObject, type AbilityKey } from '../draft'
import { abilityRollHistory, isValidManualValues } from '../abilityRoll'
import { abilityLabelKey, assignPoolValue, rollPoolOptions } from '../abilityView'
import { formatWorkbenchError } from '../errors'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { AbilityRoll, Requirement } from '../types.gen'

const props = defineProps<{
  workbench: CharacterWorkbench
  requirement: Requirement
}>()

const { t } = useAppLocale()

const status = computed(() => props.workbench.evaluation.value?.ability_status ?? 'not_applicable')
const state = computed(() => props.workbench.abilityRollState.value)
const base = computed<Record<string, unknown>>(() => {
  const raw = props.workbench.draft.value.base_abilities
  return isPlainObject(raw) ? raw : {}
})
const roll = computed<AbilityRoll | null>(() => {
  const raw = props.workbench.draft.value.ability_roll
  if (!isPlainObject(raw) || raw.mode !== 'rolled') return null
  const values = raw.values
  if (!Array.isArray(values) || !values.every((value) => typeof value === 'number' && Number.isInteger(value))) {
    return null
  }
  return raw as unknown as AbilityRoll
})
const history = computed(() => abilityRollHistory(props.workbench.draft.value))
const manualMin = computed(() => props.requirement.abilities?.manual_min ?? 3)
const manualMax = computed(() => props.requirement.abilities?.manual_max ?? 18)

const confirmOpen = ref(false)
const manualOpen = ref(false)
const manualError = ref<string | null>(null)
const rollError = ref<string | null>(null)
const manualValues = reactive<Record<AbilityKey, string>>({
  str: '',
  dex: '',
  con: '',
  int: '',
  wis: '',
  cha: '',
})

function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
}

function currentValue(key: AbilityKey): number | '' {
  const value = base.value[key]
  return isInteger(value) ? value : ''
}

function poolOptions(key: AbilityKey): Array<{ value: number; label: string }> {
  const record = roll.value
  if (!record) return []
  return rollPoolOptions(record.values, base.value, key).map((value) => ({ value, label: String(value) }))
}

function onPoolChange(key: AbilityKey, value: string | number): void {
  const record = roll.value
  if (!record) return
  const numeric = typeof value === 'number' ? value : Number(value)
  const next = assignPoolValue(record.values, base.value, key, numeric)
  if (next) props.workbench.assignAbilities(next)
}

async function onRoll(): Promise<void> {
  rollError.value = null
  const result = await props.workbench.rollAbilities()
  if (result.status === 'needs_confirm') {
    confirmOpen.value = true
    return
  }
  if (result.status === 'failed' && result.error) {
    rollError.value = formatWorkbenchError(t, result.error)
  }
}

async function confirmReroll(): Promise<void> {
  confirmOpen.value = false
  rollError.value = null
  const result = await props.workbench.rollAbilities({ confirmReplaceAdjusted: true })
  if (result.status === 'failed' && result.error) {
    rollError.value = formatWorkbenchError(t, result.error)
  }
}

function openManual(): void {
  manualError.value = null
  for (const key of ABILITY_KEYS) {
    const value = base.value[key]
    manualValues[key] = isInteger(value) ? String(value) : ''
  }
  manualOpen.value = true
}

function saveManual(): void {
  const values = ABILITY_KEYS.map((key) => Number(manualValues[key]))
  if (!isValidManualValues(values)) {
    manualError.value = t('workbenchAbility.manualInvalid')
    return
  }
  const saved = props.workbench.enterManualEntry(values)
  if (!saved) {
    manualError.value = t('workbenchAbility.manualInvalid')
    return
  }
  manualError.value = null
  manualOpen.value = false
}

function abandon(): void {
  props.workbench.abandonRollRecord()
}

function rollButtonLabel(): string {
  if (props.workbench.isRolling.value) return t('workbenchAbility.rolling')
  if (state.value === 'rolled' || state.value === 'assigned') return t('workbenchAbility.reroll')
  return t('workbenchAbility.roll')
}
</script>

<template>
  <div data-testid="ability-roll-panel" class="space-y-2">
    <div class="flex flex-wrap items-center gap-2">
      <span v-if="status !== 'not_applicable'" data-testid="ability-status" class="rounded-md border border-[var(--border-subtle)] px-1.5 py-0.5 text-[11px] text-[var(--text-muted)]">
        {{ t(`workbenchAbility.status.${status}`) }}
      </span>
      <span v-if="state === 'adjusted'" data-testid="ability-adjusted-hint" class="text-xs text-[var(--text-muted)]">{{ t('workbenchAbility.adjustedHint') }}</span>
      <span v-else-if="state === 'rolled'" data-testid="ability-pool-hint" class="text-xs text-[var(--text-muted)]">{{ t('workbenchAbility.poolHint') }}</span>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <DfButton
        size="sm"
        data-testid="ability-roll"
        :disabled="workbench.isRolling.value"
        :loading="workbench.isRolling.value"
        @click="onRoll"
      >
        {{ rollButtonLabel() }}
      </DfButton>
      <DfButton variant="ghost" size="sm" data-testid="ability-manual-toggle" @click="openManual">
        {{ t('workbenchAbility.manualEntry') }}
      </DfButton>
    </div>

    <p v-if="rollError" data-testid="ability-roll-error" class="text-xs text-[var(--danger)]">{{ rollError }}</p>

    <div v-if="roll" class="space-y-1.5">
      <div v-for="key in ABILITY_KEYS" :key="key" class="grid grid-cols-[6rem_1fr] items-center gap-2">
        <span class="text-xs text-[var(--text-secondary)]">{{ t(abilityLabelKey(key)) }}</span>
        <div :data-testid="`ability-pool-${key}`">
          <DfSelect
            :model-value="currentValue(key)"
            :aria-label="t(abilityLabelKey(key))"
            :options="poolOptions(key)"
            @update:model-value="(value) => onPoolChange(key, value)"
          />
        </div>
      </div>
    </div>

    <div v-if="manualOpen" class="space-y-2 rounded-xl border border-[var(--border-subtle)] p-2">
      <div class="grid grid-cols-2 gap-2 sm:grid-cols-3">
        <label v-for="key in ABILITY_KEYS" :key="key" class="space-y-1 text-xs text-[var(--text-secondary)]">
          <span>{{ t(abilityLabelKey(key)) }}</span>
          <DfInput
            v-model="manualValues[key]"
            type="number"
            :min="manualMin"
            :max="manualMax"
            :data-testid="`ability-manual-${key}`"
          />
        </label>
      </div>
      <p v-if="manualError" data-testid="ability-manual-error" class="text-xs text-[var(--danger)]">{{ manualError }}</p>
      <DfButton size="sm" data-testid="ability-manual-save" @click="saveManual">{{ t('save') }}</DfButton>
    </div>

    <div v-if="history.length > 0" class="space-y-1">
      <p class="text-xs text-[var(--text-secondary)]">
        <span>{{ t('workbenchAbility.historyTitle') }}</span>
        <span data-testid="ability-history-count" class="ml-1 text-[var(--text-muted)]">{{ t('workbenchAbility.historyCount', { count: history.length }) }}</span>
      </p>
      <ul class="space-y-0.5">
        <li
          v-for="(row, index) in history"
          :key="index"
          data-testid="ability-history-row"
          class="text-xs text-[var(--text-muted)]"
        >
          {{ row.values.join(', ') }}
        </li>
      </ul>
    </div>

    <DfButton variant="ghost" size="xs" data-testid="ability-abandon" @click="abandon">
      {{ t('workbenchAbility.abandonRecord') }}
    </DfButton>

    <DfModal
      :open="confirmOpen"
      size="sm"
      :title="t('workbenchAbility.rerollConfirmTitle')"
      @update:open="confirmOpen = $event"
    >
      <p data-testid="ability-reroll-confirm" class="text-sm text-[var(--text-secondary)]">{{ t('workbenchAbility.rerollConfirmBody') }}</p>
      <template #footer>
        <DfButton variant="ghost" size="sm" @click="confirmOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" size="sm" data-testid="ability-reroll-confirm-accept" @click="confirmReroll">{{ t('confirm') }}</DfButton>
      </template>
    </DfModal>
  </div>
</template>
