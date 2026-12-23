<script setup lang="ts">
import { computed } from 'vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { ABILITY_KEYS, type AbilityKey } from '../draft'
import { abilityLabelKey } from '../abilityView'
import {
  abilityIncrements,
  abilityIncreaseComplete,
  allowedIncrementValues,
  readChoices,
  setAbilityIncrement,
  type AbilityIncreaseProfile,
} from '../advancementView'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { Requirement } from '../types.gen'

const props = defineProps<{
  workbench: CharacterWorkbench
  requirement: Requirement
  profile: AbilityIncreaseProfile
}>()

const { t } = useAppLocale()

const draft = computed(() => props.workbench.draft.value)
const increments = computed(() => abilityIncrements(draft.value))
const total = computed(() => Object.values(increments.value).reduce((sum, value) => sum + value, 0))
const remaining = computed(() => Math.max(0, props.profile.points - total.value))
const complete = computed(() => abilityIncreaseComplete(props.profile, increments.value))
const showInvalid = computed(() => total.value > 0 && !complete.value)

function isAllowed(key: AbilityKey): boolean {
  return props.profile.allowed === 'any' || props.profile.allowed.includes(key)
}

function rowOptions(key: AbilityKey): Array<{ value: number; label: string; disabled?: boolean }> {
  const current = increments.value[key] ?? 0
  const sum = total.value - current
  return allowedIncrementValues(props.profile).map((value) => {
    const label = value === 0 ? '0' : `+${value}`
    const disabled = !isAllowed(key) || (value !== current && sum + value > props.profile.points)
    return { value, label, disabled }
  })
}

function onValue(key: AbilityKey, value: string | number): void {
  if (!isAllowed(key)) return
  const numeric = typeof value === 'number' ? value : Number(value)
  const next = setAbilityIncrement(props.profile, increments.value, key, numeric)
  if (!next) return
  const choices = { ...readChoices(draft.value) }
  if (Object.keys(next).length > 0) choices.ability_score_increases = next
  else delete choices.ability_score_increases
  props.workbench.setDraftField('choices', choices)
}
</script>

<template>
  <div data-testid="ability-increase" class="space-y-2">
    <template v-if="profile.auto">
      <p data-testid="asi-auto" class="text-xs text-[var(--text-secondary)]">
        {{ t('workbenchAdvancement.asiAuto', {
          ability: t(abilityLabelKey(profile.auto.ability)),
          points: profile.auto.points,
        }) }}
      </p>
    </template>
    <template v-else>
      <p data-testid="asi-remaining" class="text-xs text-[var(--text-muted)]">
        {{ t('workbenchAdvancement.asiRemaining', { remaining, total: profile.points }) }}
      </p>
      <div class="space-y-1.5">
        <div
          v-for="key in ABILITY_KEYS"
          :key="key"
          class="grid grid-cols-[6rem_1fr] items-center gap-2"
        >
          <span class="text-xs text-[var(--text-secondary)]">{{ t(abilityLabelKey(key)) }}</span>
          <div class="flex items-center gap-2">
            <div :data-testid="`asi-${key}`">
              <DfSelect
                :model-value="increments[key] ?? 0"
                :aria-label="t(abilityLabelKey(key))"
                :disabled="!isAllowed(key)"
                :options="rowOptions(key)"
                @update:model-value="(value) => onValue(key, value)"
              />
            </div>
            <span v-if="!isAllowed(key)" data-testid="asi-hint" class="text-[11px] text-[var(--text-muted)]">
              {{ t('workbenchAdvancement.asiHint') }}
            </span>
          </div>
        </div>
      </div>
      <p v-if="showInvalid" data-testid="asi-invalid" class="text-xs text-[var(--accent-strong)]">
        {{ t('workbenchAdvancement.asiInvalid', { total: profile.points }) }}
      </p>
    </template>
  </div>
</template>
