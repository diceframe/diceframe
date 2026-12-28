<script setup lang="ts">
import { ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { localizeCombatTerm } from './combatSupport'
import type { RulesetHitTriggerOption } from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  triggers: RulesetHitTriggerOption[]
  busy?: boolean
}>(), {
  busy: false,
})

const emit = defineEmits<{
  decide: [option: string, extra?: JsonRecord]
}>()

const { t } = useAppLocale()
const localizedTerm = (val: unknown) => localizeCombatTerm(val, t)

interface TriggerPick {
  damage_type?: string
  slot_level?: number
  heal?: boolean
  condition?: boolean
  charges?: number
}

function chargeOptions(row: RulesetHitTriggerOption): number[] {
  const cost = row.charge_cost
  if (!cost) return []
  const low = Math.max(1, Number(cost.min ?? 1))
  const high = Math.min(Number(cost.max ?? low), Number(cost.available ?? low))
  if (!Number.isFinite(low) || !Number.isFinite(high) || high < low) return []
  return Array.from({ length: high - low + 1 }, (_, index) => low + index)
}

const triggerPicks = ref<Record<string, TriggerPick>>({})

watch(() => props.triggers, rows => {
  const next: Record<string, TriggerPick> = {}
  for (const row of rows) {
    const id = String(row.trigger_id || '')
    const prev = triggerPicks.value[id] || {}
    const pick: TriggerPick = {}
    const types = row.damage_types || []
    if (types.length > 1) {
      pick.damage_type = prev.damage_type && types.includes(prev.damage_type) ? prev.damage_type : types[0]
    }
    const levels = row.available_slot_levels || []
    if (levels.length) {
      pick.slot_level = typeof prev.slot_level === 'number' && levels.includes(prev.slot_level)
        ? prev.slot_level
        : Number(row.default_slot_level ?? levels[0])
    }
    if (row.heal) pick.heal = Boolean(prev.heal) && Number(row.hit_dice_available || 0) > 0
    if (row.condition?.optional) pick.condition = Boolean(prev.condition)
    const chargeChoices = chargeOptions(row)
    if (chargeChoices.length) {
      pick.charges = typeof prev.charges === 'number' && chargeChoices.includes(prev.charges)
        ? prev.charges
        : chargeChoices[0]
    }
    next[id] = pick
  }
  triggerPicks.value = next
}, { immediate: true })

function pickOf(row: RulesetHitTriggerOption): TriggerPick {
  return triggerPicks.value[String(row.trigger_id || '')] || {}
}

function updatePick(row: RulesetHitTriggerOption, key: keyof TriggerPick, value: string | number | boolean): void {
  const id = String(row.trigger_id || '')
  const pick = triggerPicks.value[id] || (triggerPicks.value[id] = {})
  if (key === 'slot_level') pick.slot_level = Number(value)
  else if (key === 'charges') pick.charges = Number(value)
  else if (key === 'heal' || key === 'condition') pick[key] = Boolean(value)
  else pick.damage_type = String(value)
}

function triggerLabel(row: RulesetHitTriggerOption): string {
  const fallback = row.source === 'spell' ? row.spell_ref : row.feature_id
  return String(row.name || localizedTerm(fallback) || row.trigger_id || '')
}

function chooseTrigger(row: RulesetHitTriggerOption): void {
  const pick = pickOf(row)
  const trigger: JsonRecord = { trigger_id: String(row.trigger_id || '') }
  if (pick.damage_type) trigger.damage_type = pick.damage_type
  if (typeof pick.slot_level === 'number') trigger.slot_level = pick.slot_level
  if (typeof pick.charges === 'number' && row.charge_cost) trigger.charges = pick.charges
  if (pick.heal) trigger.heal = true
  if (pick.condition) trigger.condition = true
  emit('decide', 'choice', { trigger })
}
</script>

<template>
  <p class="text-xs text-[var(--text-secondary)]">{{ t('combatDecisionHitTriggerHint') }}</p>
  <div class="space-y-2">
    <div
      v-for="row in props.triggers"
      :key="String(row.trigger_id)"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex flex-wrap items-center gap-2 text-xs"
      :data-trigger-id="String(row.trigger_id)"
    >
      <strong class="text-[var(--text-primary)]">
        {{ triggerLabel(row) }}<template v-if="row.damage_dice"> · {{ row.damage_dice }}</template>
      </strong>
      <DfSelect
        v-if="(row.damage_types || []).length > 1"
        size="xs"
        class="rounded-md"
        :aria-label="t('combatEditorDamageType')"
        :model-value="pickOf(row).damage_type || ''"
        @update:model-value="updatePick(row, 'damage_type', String($event))"
      >
        <option v-for="dtype in row.damage_types" :key="dtype" :value="dtype">
          {{ localizedTerm(dtype) }}
        </option>
      </DfSelect>
      <DfSelect
        v-if="row.available_slot_levels?.length"
        size="xs"
        class="rounded-md font-mono"
        :aria-label="t('combatSpellSlotLabel')"
        :model-value="pickOf(row).slot_level ?? 0"
        @update:model-value="updatePick(row, 'slot_level', Number($event))"
      >
        <option v-for="lvl in row.available_slot_levels" :key="lvl" :value="lvl">
          {{ lvl === 0 ? t('combatDecisionSlotFree') : `Lv.${lvl}` }}
        </option>
      </DfSelect>
      <DfSelect
        v-if="chargeOptions(row).length"
        size="xs"
        class="rounded-md font-mono"
        :aria-label="t('combatDecisionChargeLabel')"
        :model-value="pickOf(row).charges ?? 0"
        @update:model-value="updatePick(row, 'charges', Number($event))"
      >
        <option v-for="count in chargeOptions(row)" :key="count" :value="count">
          {{ t('combatDecisionChargeOption', { count }) }}
        </option>
      </DfSelect>
      <span
        v-if="chargeOptions(row).length"
        class="text-[10px] text-[var(--text-secondary)] tabular-nums"
      >
        {{ t('combatDecisionChargeAvailable', { available: Number(row.charge_cost?.available ?? 0) }) }}
      </span>
      <label v-if="row.condition?.optional" class="inline-flex items-center gap-1 cursor-pointer">
        <DfSwitch
          :model-value="Boolean(pickOf(row).condition)"
          :label="`${t('combatDecisionApplyCond')} ${localizedTerm(row.condition.code)}`"
          @update:model-value="updatePick(row, 'condition', $event)"
        />
        <span>{{ t('combatDecisionApplyCond') }} {{ localizedTerm(row.condition.code) }}</span>
      </label>
      <label v-if="row.heal" class="inline-flex items-center gap-1 cursor-pointer">
        <DfSwitch
          :model-value="Boolean(pickOf(row).heal)"
          :disabled="Number(row.hit_dice_available || 0) <= 0"
          :label="t('combatDecisionSpendHitDieHeal')"
          @update:model-value="updatePick(row, 'heal', $event)"
        />
        <span>{{ t('combatDecisionSpendHitDieHeal') }}</span>
      </label>
      <DfButton size="xs" variant="primary" :loading="busy" @click="chooseTrigger(row)">
        {{ t('combatDecisionUseTrigger', { name: triggerLabel(row) }) }}
      </DfButton>
    </div>
  </div>
  <DfButton size="xs" variant="outline" :loading="busy" @click="emit('decide', 'done')">
    {{ t('combatDecisionHitTriggerDone') }}
  </DfButton>
</template>
