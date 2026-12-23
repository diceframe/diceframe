<script setup lang="ts">
import { computed } from 'vue'
import { Dices, Minus, Plus, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import {
  ABILITY_KEYS,
  type AbilityKey,
  type AbilityRoll,
  type AbilityRollState,
  type Requirement,
} from '@/features/rulesets/workbench'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'
import {
  computePointBuySpent,
  DEFAULT_POINT_BUY_COSTS,
  STANDARD_ARRAY_VALUES,
  swapAbilityValue,
} from './builderTypes'

const props = defineProps<{
  abilityRequirement: Requirement | null
  abilityMethod: string
  baseAbilities: Record<string, number>
  backgroundBonuses: Record<string, number>
  backgroundAllowedRefs: string[]
  abilityRoll: AbilityRoll | null
  abilityRollState: AbilityRollState
  isRolling: boolean
}>()

const emit = defineEmits<{
  'set-method': [methodId: string]
  'set-base-ability': [key: AbilityKey, value: number]
  'set-all-base-abilities': [scores: Record<AbilityKey, number>]
  'set-background-bonuses': [bonuses: Record<string, number>]
  'apply-recommended': []
  roll: []
  'use-manual-roll': []
}>()

const { t } = useAppLocale()

const methods = computed(() => props.abilityRequirement?.abilities?.methods || [
  { id: 'standard_array' as const, automation_level: 'deterministic' as const, values: [...STANDARD_ARRAY_VALUES] },
  { id: 'point_buy' as const, automation_level: 'deterministic' as const, budget: 27, costs: DEFAULT_POINT_BUY_COSTS },
  { id: 'rolled' as const, automation_level: 'guided' as const },
])

const standardValues = computed<number[]>(() => {
  const m = methods.value.find(item => item.id === 'standard_array')
  return Array.isArray(m?.values) && m.values.length === 6 ? m.values : [...STANDARD_ARRAY_VALUES]
})

const pointBuySpec = computed(() => methods.value.find(item => item.id === 'point_buy'))
const pointBuyBudget = computed(() => Number(pointBuySpec.value?.budget ?? 27))
const pointBuyCosts = computed<Record<number, number>>(() => {
  const raw = pointBuySpec.value?.costs
  if (!raw || typeof raw !== 'object') return DEFAULT_POINT_BUY_COSTS
  const out: Record<number, number> = {}
  for (const [k, v] of Object.entries(raw)) out[Number(k)] = Number(v)
  return Object.keys(out).length ? out : DEFAULT_POINT_BUY_COSTS
})
const pointBuySpent = computed(() => computePointBuySpent(props.baseAbilities, pointBuyCosts.value))
const pointBuyRemaining = computed(() => pointBuyBudget.value - pointBuySpent.value)

const rolledValues = computed<number[]>(() =>
  Array.isArray(props.abilityRoll?.values) && props.abilityRoll!.values.length === 6
    ? props.abilityRoll!.values
    : [],
)

const bgAllowedKeys = computed<AbilityKey[]>(() =>
  props.backgroundAllowedRefs
    .map(ref => (ref.includes(':') ? ref.split(':').at(-1) || '' : ref).toLowerCase())
    .filter((k): k is AbilityKey => (ABILITY_KEYS as readonly string[]).includes(k)),
)

const bgBonusSum = computed(() =>
  Object.values(props.backgroundBonuses).reduce((acc, v) => acc + (Number(v) || 0), 0),
)

function baseVal(key: AbilityKey): number {
  const v = Number(props.baseAbilities[key])
  return Number.isFinite(v) ? v : (props.abilityMethod === 'point_buy' ? 8 : 10)
}

function bonusVal(key: AbilityKey): number {
  return Number(props.backgroundBonuses[key] || 0)
}

function totalVal(key: AbilityKey): number {
  return baseVal(key) + bonusVal(key)
}

function modText(score: number): string {
  const m = Math.floor((score - 10) / 2)
  return m >= 0 ? `+${m}` : String(m)
}

function onStandardSelect(key: AbilityKey, val: number) {
  const next = swapAbilityValue(props.baseAbilities, key, val, standardValues.value)
  emit('set-all-base-abilities', next)
}

function onRolledSelect(key: AbilityKey, val: number) {
  const pool = rolledValues.value.length === 6 ? rolledValues.value : standardValues.value
  const next = swapAbilityValue(props.baseAbilities, key, val, pool)
  emit('set-all-base-abilities', next)
}

function stepPointBuy(key: AbilityKey, delta: number) {
  const cur = baseVal(key)
  const target = cur + delta
  if (target < 8 || target > 15) return
  const curCost = pointBuyCosts.value[cur] ?? 0
  const nextCost = pointBuyCosts.value[target] ?? 99
  if (delta > 0 && pointBuyRemaining.value < nextCost - curCost) return
  emit('set-base-ability', key, target)
}

function applyBgTwoOne() {
  const keys = [...bgAllowedKeys.value]
  keys.sort((a, b) => baseVal(b) - baseVal(a))
  if (keys.length >= 2) {
    emit('set-background-bonuses', { [keys[0]!]: 2, [keys[1]!]: 1 })
  }
}

function applyBgOneOneOne() {
  const keys = bgAllowedKeys.value.slice(0, 3)
  if (keys.length) {
    emit('set-background-bonuses', Object.fromEntries(keys.map(k => [k, 1])))
  }
}

function setBgBonus(key: AbilityKey, val: number) {
  const next = { ...props.backgroundBonuses }
  if (val <= 0) delete next[key]
  else next[key] = val
  emit('set-background-bonuses', next)
}

function assignRolledPoolOrder() {
  if (rolledValues.value.length !== 6) return
  const sorted = [...rolledValues.value].sort((a, b) => b - a)
  const next = {} as Record<AbilityKey, number>
  ABILITY_KEYS.forEach((k, idx) => { next[k] = sorted[idx] ?? 10 })
  emit('set-all-base-abilities', next)
}
</script>

<template>
  <div class="space-y-4">
    <!-- Method Selector & Quick Actions -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            v-for="m in methods"
            :key="m.id"
            type="button"
            class="h-8 px-3 rounded-lg border text-xs font-medium cursor-pointer transition-colors"
            :class="abilityMethod === m.id
              ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
            @click="emit('set-method', m.id)"
          >
            {{ m.id === 'standard_array' ? t('abilityMethodStandard') : m.id === 'point_buy' ? t('abilityMethodPointBuy') : t('abilityMethodRolled') }}
          </button>
        </div>

        <div class="flex flex-wrap items-center gap-1.5">
          <DfButton size="xs" variant="outline" @click="emit('apply-recommended')">
            <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('applyRecommendedAbilities') }}</span>
          </DfButton>
          <DfButton v-if="abilityMethod === 'rolled'" size="xs" variant="accent-soft" :loading="isRolling" @click="emit('roll')">
            <Dices class="h-3.5 w-3.5" />
            <span>{{ t('rollAbilitiesAction') }}</span>
          </DfButton>
        </div>
      </div>

      <!-- Point Buy Live Budget Bar -->
      <div v-if="abilityMethod === 'point_buy'" class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-3 py-2 text-xs">
        <span class="text-[var(--text-secondary)]">{{ t('builderPointBuyHint') }}</span>
        <span class="font-mono font-bold" :class="pointBuyRemaining < 0 ? 'text-[var(--danger)]' : pointBuyRemaining === 0 ? 'text-[var(--success)]' : 'text-[var(--accent-strong)]'">
          {{ t('builderPointBuyRemaining', { remaining: pointBuyRemaining, budget: pointBuyBudget }) }}
        </span>
      </div>

      <!-- 4d6 Drop-Lowest Roll Pool Display -->
      <div v-if="abilityMethod === 'rolled'" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 p-3 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span class="font-medium text-[var(--text-primary)]">{{ t('builderRolledPoolTitle') }}</span>
          <div class="flex items-center gap-1.5">
            <DfButton v-if="rolledValues.length === 6" size="xs" variant="outline" @click="assignRolledPoolOrder">
              {{ t('builderAssignRolledPool') }}
            </DfButton>
            <DfButton v-if="abilityRollState === 'adjusted'" size="xs" variant="ghost" @click="emit('use-manual-roll')">
              {{ t('builderAcceptManualRoll') }}
            </DfButton>
          </div>
        </div>
        <p v-if="!rolledValues.length" class="text-[11px] text-[var(--text-muted)]">{{ t('builderRollPrompt') }}</p>
        <div v-else class="grid grid-cols-3 sm:grid-cols-6 gap-2">
          <div
            v-for="(dieRow, idx) in (abilityRoll?.rolls?.length ? abilityRoll.rolls : rolledValues.map(v => ({ dice: [], dropped: 0, total: v })))"
            :key="idx"
            class="rounded-lg border border-[var(--accent-border)]/50 bg-[var(--accent-soft)]/25 px-2 py-1.5 text-center"
          >
            <div class="df-display text-base font-bold text-[var(--accent-strong)]">{{ dieRow.total }}</div>
            <div v-if="dieRow.dice?.length" class="font-mono text-[10px] text-[var(--text-muted)]">
              {{ dieRow.dice.join('·') }}
            </div>
          </div>
        </div>
      </div>

      <!-- 6 Ability Cards -->
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
        <div
          v-for="key in ABILITY_KEYS"
          :key="key"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex flex-col items-center gap-1.5 text-center"
        >
          <span class="text-[11px] font-semibold text-[var(--text-secondary)]">
            {{ localizeAttrKey(key, t) }}
            <small class="font-mono uppercase text-[var(--text-muted)] ml-0.5">{{ key }}</small>
          </span>

          <!-- Standard Array Select (auto-swaps to prevent duplicates) -->
          <select
            v-if="abilityMethod === 'standard_array'"
            :value="baseVal(key)"
            class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-center font-mono text-sm font-bold text-[var(--text-primary)]"
            @change="onStandardSelect(key, Number(($event.target as HTMLSelectElement).value))"
          >
            <option v-for="v in standardValues" :key="v" :value="v">{{ v }}</option>
          </select>

          <!-- Point Buy +/- Steppers -->
          <div v-else-if="abilityMethod === 'point_buy'" class="flex items-center gap-1">
            <button
              type="button"
              class="h-7 w-7 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center cursor-pointer disabled:opacity-35"
              :disabled="baseVal(key) <= 8"
              :aria-label="t('builderPointBuyDecrease', { ability: localizeAttrKey(key, t) })"
              @click="stepPointBuy(key, -1)"
            >
              <Minus class="h-3 w-3" />
            </button>
            <span class="w-7 font-mono text-sm font-bold text-[var(--text-primary)]">{{ baseVal(key) }}</span>
            <button
              type="button"
              class="h-7 w-7 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center cursor-pointer disabled:opacity-35"
              :disabled="baseVal(key) >= 15 || pointBuyRemaining < ((pointBuyCosts[baseVal(key) + 1] ?? 99) - (pointBuyCosts[baseVal(key)] ?? 0))"
              :aria-label="t('builderPointBuyIncrease', { ability: localizeAttrKey(key, t) })"
              @click="stepPointBuy(key, 1)"
            >
              <Plus class="h-3 w-3" />
            </button>
          </div>

          <!-- Rolled Pool Select or Manual Input -->
          <select
            v-else-if="rolledValues.length === 6"
            :value="baseVal(key)"
            class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-center font-mono text-sm font-bold text-[var(--text-primary)]"
            @change="onRolledSelect(key, Number(($event.target as HTMLSelectElement).value))"
          >
            <option v-for="(v, i) in rolledValues" :key="`${v}-${i}`" :value="v">{{ v }}</option>
          </select>
          <input
            v-else
            type="number"
            min="3"
            max="18"
            :value="baseVal(key)"
            class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-center font-mono text-sm font-bold text-[var(--text-primary)]"
            @input="emit('set-base-ability', key, Number(($event.target as HTMLInputElement).value) || 10)"
          />

          <div class="text-[11px] font-mono">
            <span v-if="bonusVal(key) > 0" class="text-[var(--accent-strong)]">+{{ bonusVal(key) }} = </span>
            <strong class="text-[var(--text-primary)]">{{ totalVal(key) }}</strong>
            <span class="ml-1 text-[var(--text-muted)]">({{ modText(totalVal(key)) }})</span>
          </div>
        </div>
      </div>
    </section>

    <!-- Background Ability Bonuses (+2/+1 or +1/+1/+1) -->
    <section v-if="bgAllowedKeys.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2.5" data-testid="builder-bg-bonuses">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ t('builderBgBonusesTitle') }}</h4>
          <p class="text-[11px] text-[var(--text-muted)]">{{ t('builderBgBonusesHint') }}</p>
        </div>
        <div class="flex flex-wrap items-center gap-1.5">
          <span class="font-mono text-[11px]" :class="bgBonusSum === 3 ? 'text-[var(--success)]' : 'text-[var(--warning)]'">
            {{ bgBonusSum }} / 3
          </span>
          <DfButton size="xs" variant="accent-soft" @click="applyBgTwoOne">+2 / +1</DfButton>
          <DfButton size="xs" variant="outline" @click="applyBgOneOneOne">+1 / +1 / +1</DfButton>
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
        <div
          v-for="key in bgAllowedKeys"
          :key="key"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 flex items-center justify-between gap-2"
        >
          <span class="text-xs font-semibold text-[var(--text-primary)]">{{ localizeAttrKey(key, t) }}</span>
          <div class="flex items-center gap-1">
            <button
              v-for="val in [0, 1, 2]"
              :key="val"
              type="button"
              class="h-6 px-2 rounded-md border font-mono text-[11px] cursor-pointer transition-colors"
              :class="bonusVal(key) === val
                ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-bold'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
              @click="setBgBonus(key, val)"
            >
              {{ val === 0 ? '0' : `+${val}` }}
            </button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
