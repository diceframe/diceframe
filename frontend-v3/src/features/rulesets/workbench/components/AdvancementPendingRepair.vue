<script setup lang="ts">
import { computed, ref } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { ABILITY_KEYS, type AbilityKey } from '../draft'
import { abilityLabelKey } from '../abilityView'
import {
  abilityIncrements,
  allowedIncrementValues,
  setAbilityIncrement,
  type AbilityIncreaseProfile,
} from '../advancementView'
import {
  pendingAdvancementComplete,
  pendingAdvancementGroups,
  pendingAdvancementRepairEntry,
  pendingSelectedAbility,
  pendingSelectedFeat,
  pendingSpellChoices,
  pendingSpellComplete,
  pendingSpellRows,
  pendingSubclassOptions,
  pendingSubclassRow,
  type PendingAdvancementGroup,
  type PendingAdvancementSelection,
} from '../advancementHost'
import PendingSpellRepair from './PendingSpellRepair.vue'

const props = withDefaults(defineProps<{
  missing: JsonRecord[]
  busy?: boolean
  errorMessage?: string | null
}>(), {
  busy: false,
  errorMessage: null,
})

const emit = defineEmits<{
  submit: [repairs: Record<string, unknown>]
}>()

const { t } = useAppLocale()

const selectedSubclass = ref('')
const selections = ref<Record<number, PendingAdvancementSelection>>({})
const spellPicks = ref<Record<string, string[]>>({})

const subclassRow = computed(() => pendingSubclassRow(props.missing))
const subclassOptions = computed(() => pendingSubclassOptions(subclassRow.value) ?? [])
const groups = computed(() => pendingAdvancementGroups(props.missing))
const spellRows = computed(() => pendingSpellRows(props.missing))
const hasActionable = computed(() => (
  Boolean(subclassRow.value) || groups.value.length > 0 || spellRows.value.length > 0
))
const onlySubclass = computed(() => (
  Boolean(subclassRow.value) && groups.value.length === 0 && spellRows.value.length === 0
))

function selectionOf(group: PendingAdvancementGroup): PendingAdvancementSelection | undefined {
  return selections.value[group.level]
}

function featOptionsOf(group: PendingAdvancementGroup) {
  return [
    { value: '', label: t('advChoosePlaceholder'), disabled: true },
    ...group.featOptions.map((option) => ({
      value: option.value,
      label: option.available ? option.label : `${option.label} (${t('workbenchAdvancement.unavailable')})`,
      disabled: !option.available,
    })),
  ]
}

function selectedFeatOf(group: PendingAdvancementGroup) {
  return pendingSelectedFeat(group, selectionOf(group)?.featRef ?? '')
}

function profileOf(group: PendingAdvancementGroup): AbilityIncreaseProfile | null {
  return pendingSelectedAbility(group, selectedFeatOf(group))
}

function incrementsOf(group: PendingAdvancementGroup): Record<AbilityKey, number> {
  return abilityIncrements({ choices: { ability_score_increases: selectionOf(group)?.increments ?? {} } })
}

function totalOf(group: PendingAdvancementGroup): number {
  return Object.values(incrementsOf(group)).reduce((sum, value) => sum + value, 0)
}

function remainingOf(group: PendingAdvancementGroup, profile: AbilityIncreaseProfile): number {
  return Math.max(0, profile.points - totalOf(group))
}

function isAllowed(profile: AbilityIncreaseProfile, key: AbilityKey): boolean {
  return profile.allowed === 'any' || profile.allowed.includes(key)
}

function rowOptions(group: PendingAdvancementGroup, profile: AbilityIncreaseProfile, key: AbilityKey) {
  const increments = incrementsOf(group)
  const current = increments[key] ?? 0
  const sum = totalOf(group) - current
  return allowedIncrementValues(profile).map((value) => ({
    value,
    label: value === 0 ? '0' : `+${value}`,
    disabled: !isAllowed(profile, key) || (value !== current && sum + value > profile.points),
  }))
}

function setFeat(group: PendingAdvancementGroup, raw: string | number): void {
  const featRef = String(raw)
  const option = pendingSelectedFeat(group, featRef)
  const profile = pendingSelectedAbility(group, option)
  const increments: Record<string, number> = profile?.auto
    ? { [profile.auto.ability]: profile.auto.points }
    : {}
  selections.value = {
    ...selections.value,
    [group.level]: { featRef, increments },
  }
}

function setIncrement(group: PendingAdvancementGroup, key: AbilityKey, raw: string | number): void {
  const profile = profileOf(group)
  if (!profile || profile.auto) return
  const current = selectionOf(group) ?? { featRef: '', increments: {} }
  const value = typeof raw === 'number' ? raw : Number(raw)
  const next = setAbilityIncrement(profile, { ...current.increments }, key, value)
  if (!next) return
  selections.value = {
    ...selections.value,
    [group.level]: { ...current, increments: { ...next } },
  }
}

function groupComplete(group: PendingAdvancementGroup): boolean {
  return pendingAdvancementComplete(group, selectionOf(group))
}

const spellsComplete = computed(() => spellRows.value.every((row) => (
  pendingSpellComplete(row, spellPicks.value[row.listKey])
)))

const canSubmit = computed(() => {
  if (!hasActionable.value || props.busy) return false
  if (subclassRow.value && !selectedSubclass.value) return false
  if (!spellsComplete.value) return false
  return groups.value.every((group) => groupComplete(group))
})

function submit(): void {
  if (!canSubmit.value) return
  const repairs: Record<string, unknown> = {}
  if (subclassRow.value && selectedSubclass.value) repairs.subclass_ref = selectedSubclass.value
  if (groups.value.length) {
    const entries = groups.value
      .map((group) => pendingAdvancementRepairEntry(group, selectionOf(group)))
      .filter((entry): entry is Record<string, unknown> => entry !== null)
    if (entries.length) repairs.advancements = entries
  }
  if (spellRows.value.length) {
    const spellcasting: Record<string, string[]> = {}
    for (const row of spellRows.value) {
      spellcasting[row.listKey] = pendingSpellChoices(row, spellPicks.value[row.listKey])
    }
    repairs.spellcasting = spellcasting
  }
  if (!Object.keys(repairs).length) return
  emit('submit', repairs)
}
</script>

<template>
  <section
    v-if="hasActionable"
    data-testid="advancement-pending-repair"
    class="space-y-2 rounded-xl border border-[var(--warning)]/50 bg-[var(--warning-soft)]/40 p-3"
  >
    <p class="text-xs font-semibold text-[var(--text-primary)]">{{ t('advPendingChoicesTitle') }}</p>

    <div
      v-if="subclassRow"
      data-testid="advancement-pending-subclass"
      class="flex flex-wrap items-end gap-2"
    >
      <label class="min-w-[200px] flex-1 space-y-1 text-[11px] text-[var(--text-secondary)]">
        <span>{{ t('advChooseSubclass') }}</span>
        <DfSelect v-model="selectedSubclass" size="xs" :aria-label="t('advChooseSubclass')">
          <option value="" disabled>{{ t('advChoosePlaceholder') }}</option>
          <option v-for="option in subclassOptions" :key="option.value" :value="option.value">
            {{ option.label }}
          </option>
        </DfSelect>
      </label>
    </div>

    <div
      v-for="group in groups"
      :key="`${group.featId}:${group.level}`"
      data-testid="advancement-pending-advancement"
      :data-level="group.level"
      class="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5"
    >
      <p class="text-[11px] font-semibold text-[var(--text-secondary)]">
        {{ t('workbenchAdvancement.pendingLevel', { level: group.level }) }}
      </p>
      <label class="block space-y-1 text-[11px] text-[var(--text-secondary)]">
        <span>{{ t('advChooseFeat') }}</span>
        <DfSelect
          :model-value="selectionOf(group)?.featRef ?? ''"
          size="xs"
          :aria-label="t('advChooseFeat')"
          :options="featOptionsOf(group)"
          @update:model-value="(value) => setFeat(group, value)"
        />
      </label>

      <template v-if="selectedFeatOf(group)">
        <div v-if="profileOf(group)?.auto" data-testid="advancement-pending-asi-auto" class="text-xs text-[var(--text-secondary)]">
          {{ t('workbenchAdvancement.asiAuto', {
            ability: t(abilityLabelKey(profileOf(group)!.auto!.ability)),
            points: profileOf(group)!.auto!.points,
          }) }}
        </div>
        <div v-else-if="profileOf(group)" data-testid="advancement-pending-asi" class="space-y-1.5">
          <p class="text-[11px] text-[var(--text-muted)]">
            {{ t('workbenchAdvancement.asiRemaining', { remaining: remainingOf(group, profileOf(group)!), total: profileOf(group)!.points }) }}
          </p>
          <div
            v-for="key in ABILITY_KEYS"
            :key="key"
            class="grid grid-cols-[6rem_1fr] items-center gap-2"
          >
            <span class="text-xs text-[var(--text-secondary)]">{{ t(abilityLabelKey(key)) }}</span>
            <div class="flex items-center gap-2">
              <div :data-testid="`advancement-pending-asi-${key}`" class="min-w-[5rem]">
                <DfSelect
                  :model-value="incrementsOf(group)[key] ?? 0"
                  size="xs"
                  :aria-label="t(abilityLabelKey(key))"
                  :disabled="!isAllowed(profileOf(group)!, key)"
                  :options="rowOptions(group, profileOf(group)!, key)"
                  @update:model-value="(value) => setIncrement(group, key, value)"
                />
              </div>
              <span v-if="!isAllowed(profileOf(group)!, key)" class="text-[11px] text-[var(--text-muted)]">
                {{ t('workbenchAdvancement.asiHint') }}
              </span>
            </div>
          </div>
        </div>
        <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('workbenchAdvancement.asiHint') }}</p>
      </template>
    </div>

    <PendingSpellRepair
      v-if="spellRows.length"
      v-model="spellPicks"
      :rows="spellRows"
      :disabled="busy"
    />

    <div class="flex flex-wrap items-center gap-2">
      <DfButton
        size="xs"
        variant="primary"
        data-testid="advancement-complete-pending"
        :disabled="!canSubmit"
        :loading="busy"
        @click="submit"
      >
        {{ onlySubclass ? t('advCompleteSubclass') : t('workbenchAdvancement.completePending') }}
      </DfButton>
    </div>
    <p
      v-if="errorMessage"
      data-testid="advancement-pending-error"
      class="text-[11px] text-[var(--danger)]"
    >
      {{ errorMessage }}
    </p>
  </section>
</template>
