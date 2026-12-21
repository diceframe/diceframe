<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { ABILITY_KEYS, isPlainObject, type AbilityKey } from '../draft'
import {
  abilityLabelKey,
  effectiveAbilityMethod,
  pointBuySummary,
  standardArrayOptions,
} from '../abilityView'
import { recommendedAssignment } from '../abilityRoll'
import AbilityRollPanel from './AbilityRollPanel.vue'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { AbilityMethodSpec, Requirement } from '../types.gen'

const props = defineProps<{
  workbench: CharacterWorkbench
  requirement: Requirement
}>()

const { t } = useAppLocale()

const draft = computed(() => props.workbench.draft.value)
const methods = computed<AbilityMethodSpec[]>(() => {
  const list = props.requirement.abilities?.methods
  return Array.isArray(list) ? list : []
})
const method = computed(() => effectiveAbilityMethod(props.requirement, draft.value))
const base = computed<Record<string, unknown>>(() => {
  const raw = draft.value.base_abilities
  return isPlainObject(raw) ? raw : {}
})
const recommended = computed(() => recommendedAssignment(props.requirement))
const pointBuy = computed(() => (method.value?.id === 'point_buy' ? pointBuySummary(method.value, base.value) : null))

function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
}

function chooseMethod(id: AbilityMethodSpec['id']): void {
  props.workbench.setDraftField('ability_method', id)
}

function currentValue(key: AbilityKey): number | '' {
  const value = base.value[key]
  return isInteger(value) ? value : ''
}

function standardOptions(key: AbilityKey): Array<{ value: number; label: string }> {
  const current = method.value
  if (!current) return []
  const numbers = standardArrayOptions(current, base.value, key)
  const value = base.value[key]
  if (isInteger(value) && !numbers.includes(value)) numbers.push(value)
  numbers.sort((a, b) => a - b)
  return numbers.map((n) => ({ value: n, label: String(n) }))
}

function pointBuyOptions(): Array<{ value: number; label: string }> {
  const costs = method.value?.costs
  if (!isPlainObject(costs)) return []
  return Object.keys(costs)
    .map(Number)
    .filter((value) => Number.isInteger(value))
    .sort((a, b) => a - b)
    .map((value) => ({ value, label: String(value) }))
}

function onValue(key: AbilityKey, value: string | number): void {
  const numeric = typeof value === 'number' ? value : Number(value)
  if (!Number.isInteger(numeric)) return
  props.workbench.setBaseAbility(key, numeric)
}
</script>

<template>
  <div data-testid="ability-generation" class="space-y-3">
    <div class="space-y-1">
      <p class="text-[11px] text-[var(--text-muted)]">{{ t('workbenchAbility.methodLabel') }}</p>
      <div role="radiogroup" :aria-label="t('workbenchAbility.methodLabel')" class="flex flex-wrap gap-1.5">
        <button
          v-for="item in methods"
          :key="item.id"
          type="button"
          role="radio"
          :aria-checked="method?.id === item.id ? 'true' : 'false'"
          :data-testid="`ability-method-${item.id}`"
          class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition-colors"
          :class="method?.id === item.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="chooseMethod(item.id)"
        >
          <span>{{ t(`workbenchAbility.method.${item.id}`) }}</span>
          <span class="text-[10.5px] text-[var(--text-muted)]">{{ t(`workbenchAutomation.${item.automation_level}`) }}</span>
        </button>
      </div>
    </div>

    <template v-if="method?.id === 'standard_array' || method?.id === 'point_buy'">
      <div class="space-y-1.5">
        <div v-for="key in ABILITY_KEYS" :key="key" class="grid grid-cols-[6rem_1fr] items-center gap-2">
          <span class="text-xs text-[var(--text-secondary)]">{{ t(abilityLabelKey(key)) }}</span>
          <div :data-testid="`ability-value-${key}`">
            <DfSelect
              :model-value="currentValue(key)"
              :aria-label="t(abilityLabelKey(key))"
              :options="method?.id === 'point_buy' ? pointBuyOptions() : standardOptions(key)"
              @update:model-value="(value) => onValue(key, value)"
            />
          </div>
        </div>
      </div>
      <p v-if="method?.id === 'point_buy' && pointBuy" data-testid="ability-point-buy" class="text-xs text-[var(--text-secondary)]">
        <span>{{ t('workbenchAbility.pointBuyRemaining', { remaining: pointBuy.remaining, budget: pointBuy.budget }) }}</span>
        <span v-if="pointBuy.remaining < 0" data-testid="ability-over-budget" class="ml-1 text-[var(--accent-strong)]">{{ t('workbenchAbility.overBudget') }}</span>
      </p>
    </template>

    <AbilityRollPanel
      v-else-if="method?.id === 'rolled'"
      :workbench="workbench"
      :requirement="requirement"
    />

    <div v-if="recommended">
      <DfButton variant="ghost" size="xs" data-testid="ability-recommended" @click="workbench.assignRecommendedAbilities()">
        {{ t('workbenchAbility.recommendedAssign') }}
      </DfButton>
    </div>
  </div>
</template>
