<script setup lang="ts">
import { computed, watch } from 'vue'
import { Minus, Plus } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'

export interface ShortRecoverySlotRow {
  level: number
  expended: number
  maximum: number
}

export interface ShortRecoveryRow extends JsonRecord {
  resource_id?: string
  mode?: string
  budget?: number
  uses_left?: number
  max_slot_level?: number
  slots?: ShortRecoverySlotRow[]
  track?: string
  spent?: number
}

export interface FreeCastStudyRow extends JsonRecord {
  slot_id?: string
  feature_id?: string
  spell_level?: number
  spell_ref?: string
  spell_name?: string
  rest_replace?: number
  options?: Array<{ ref?: string; name?: string; level?: number }>
}

const props = defineProps<{
  restType: 'short' | 'long'
  shortRecoveryRows: ShortRecoveryRow[]
  freeCastRows: FreeCastStudyRow[]
}>()

const recoverySlots = defineModel<Record<string, Record<number, number>>>('recoverySlots', { required: true })
const recoveryPoints = defineModel<Record<string, number>>('recoveryPoints', { required: true })
const studySlotId = defineModel<string>('studySlotId', { required: true })
const studySpellRef = defineModel<string>('studySpellRef', { required: true })

const { t } = useAppLocale()

const selectedStudyRow = computed(() => (
  props.freeCastRows.find(row => String(row.slot_id || '') === studySlotId.value) || null
))

const studySlotOptions = computed(() => [
  { value: '', label: t('advChoosePlaceholder') },
  ...props.freeCastRows
    .filter(row => row.slot_id)
    .map(row => ({
      value: String(row.slot_id),
      label: `${row.spell_name || row.slot_id}${row.spell_level ? ` (L${row.spell_level})` : ''}`,
    })),
])

const studySpellOptions = computed(() => {
  const opts = Array.isArray(selectedStudyRow.value?.options) ? selectedStudyRow.value!.options! : []
  return [
    { value: '', label: t('advChoosePlaceholder') },
    ...opts
      .filter(opt => opt?.ref)
      .map(opt => ({
        value: String(opt.ref),
        label: `${opt.name || opt.ref}${opt.level ? ` (L${opt.level})` : ''}`,
      })),
  ]
})

watch(studySlotId, (nextId) => {
  const row = props.freeCastRows.find(r => String(r.slot_id || '') === nextId)
  const opts = Array.isArray(row?.options) ? row.options : []
  if (!opts.some(o => String(o?.ref || '') === studySpellRef.value)) {
    studySpellRef.value = ''
  }
})

function usedSlotBudget(rid: string): number {
  const picked = recoverySlots.value[rid] || {}
  return Object.entries(picked).reduce((sum, [lvl, count]) => sum + Number(lvl) * Math.max(0, Number(count || 0)), 0)
}

function slotCount(rid: string, level: number): number {
  return Math.max(0, Math.floor(Number(recoverySlots.value[rid]?.[level] || 0)))
}

function stepRecoverySlot(row: ShortRecoveryRow, level: number, expended: number, delta: number): void {
  const rid = String(row.resource_id || '')
  if (!rid) return
  const budget = Math.max(0, Number(row.budget || 0))
  const cur = slotCount(rid, level)
  const next = Math.max(0, Math.min(expended, cur + delta))
  if (next === cur) return
  const projectedBudget = usedSlotBudget(rid) + (next - cur) * level
  if (delta > 0 && projectedBudget > budget) return
  recoverySlots.value = {
    ...recoverySlots.value,
    [rid]: { ...(recoverySlots.value[rid] || {}), [level]: next },
  }
}

function stepRecoveryPoints(row: ShortRecoveryRow, delta: number): void {
  const rid = String(row.resource_id || '')
  if (!rid) return
  const maxPts = Math.max(0, Math.min(Number(row.budget || 0), Number(row.spent ?? row.budget ?? 0)))
  const cur = Math.max(0, Math.floor(Number(recoveryPoints.value[rid] || 0)))
  const next = Math.max(0, Math.min(maxPts, cur + delta))
  recoveryPoints.value = { ...recoveryPoints.value, [rid]: next }
}
</script>

<template>
  <!-- Short Rest: Budgeted Slot / Point Recovery (Arcane Recovery, Natural Recovery, Sorcerous Restoration) -->
  <div
    v-if="restType === 'short' && shortRecoveryRows.length"
    class="space-y-2.5 text-xs pt-2 border-t border-[var(--border-subtle)]"
    data-testid="rest-short-recovery"
  >
    <div class="font-semibold text-[var(--text-primary)]">{{ t('restShortRecoveryTitle') }}</div>
    <div
      v-for="row in shortRecoveryRows"
      :key="String(row.resource_id)"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5 space-y-2"
    >
      <div class="flex items-center justify-between gap-2">
        <span class="font-medium text-[var(--text-primary)]">{{ row.label || row.name || row.resource_id }}</span>
        <span class="font-mono text-[11px] text-[var(--text-muted)]">
          {{ t('restShortRecoveryBudget', { used: row.mode === 'points' ? (recoveryPoints[String(row.resource_id)] || 0) : usedSlotBudget(String(row.resource_id)), budget: Number(row.budget || 0) }) }}
        </span>
      </div>

      <p v-if="typeof row.uses_left === 'number' && row.uses_left <= 0" class="text-[11px] text-[var(--text-muted)]">
        {{ t('restShortRecoveryExhausted') }}
      </p>

      <div v-else-if="row.mode === 'points'" class="flex items-center justify-between gap-2">
        <span class="text-[11px] text-[var(--text-secondary)]">
          {{ row.track || row.resource_id }} ({{ Number(row.spent ?? 0) }})
        </span>
        <div class="flex items-center gap-1">
          <DfButton
            size="xs"
            variant="outline"
            :data-testid="`recovery-pts-dec-${row.resource_id}`"
            :aria-label="t('restRecoveryDecrease')"
            :disabled="(recoveryPoints[String(row.resource_id)] || 0) <= 0"
            @click="stepRecoveryPoints(row, -1)"
          >
            <Minus class="h-3 w-3" />
          </DfButton>
          <span class="w-6 text-center font-mono">{{ recoveryPoints[String(row.resource_id)] || 0 }}</span>
          <DfButton
            size="xs"
            variant="outline"
            :data-testid="`recovery-pts-inc-${row.resource_id}`"
            :aria-label="t('restRecoveryIncrease')"
            :disabled="(recoveryPoints[String(row.resource_id)] || 0) >= Math.min(Number(row.budget || 0), Number(row.spent ?? row.budget ?? 0))"
            @click="stepRecoveryPoints(row, 1)"
          >
            <Plus class="h-3 w-3" />
          </DfButton>
        </div>
      </div>

      <div v-else class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
        <div
          v-for="slot in (row.slots || []).filter(s => s.expended > 0)"
          :key="slot.level"
          class="flex items-center justify-between gap-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-1"
        >
          <span class="font-mono text-[11px]">L{{ slot.level }} ({{ slot.expended }})</span>
          <div class="flex items-center gap-1">
            <DfButton
              size="xs"
              variant="outline"
              :data-testid="`recovery-slot-dec-${row.resource_id}-${slot.level}`"
              :aria-label="t('restRecoveryDecrease')"
              :disabled="slotCount(String(row.resource_id), slot.level) <= 0"
              @click="stepRecoverySlot(row, slot.level, slot.expended, -1)"
            >
              <Minus class="h-3 w-3" />
            </DfButton>
            <span class="w-5 text-center font-mono">{{ slotCount(String(row.resource_id), slot.level) }}</span>
            <DfButton
              size="xs"
              variant="outline"
              :data-testid="`recovery-slot-inc-${row.resource_id}-${slot.level}`"
              :aria-label="t('restRecoveryIncrease')"
              :disabled="slotCount(String(row.resource_id), slot.level) >= slot.expended || usedSlotBudget(String(row.resource_id)) + slot.level > Number(row.budget || 0)"
              @click="stepRecoverySlot(row, slot.level, slot.expended, 1)"
            >
              <Plus class="h-3 w-3" />
            </DfButton>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- Long Rest: Free-Cast Spell Study (Spell Mastery) -->
  <div
    v-if="restType === 'long' && freeCastRows.length"
    class="space-y-2 text-xs pt-2 border-t border-[var(--border-subtle)]"
    data-testid="rest-free-cast-study"
  >
    <div class="font-semibold text-[var(--text-primary)]">{{ t('restFreeCastStudyTitle') }}</div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <label class="block space-y-1 text-[var(--text-muted)]">
        <span>{{ t('restFreeCastSlotLabel') }}</span>
        <DfSelect
          v-model="studySlotId"
          size="xs"
          :options="studySlotOptions"
          :aria-label="t('restFreeCastSlotLabel')"
          data-testid="rest-study-slot"
        />
      </label>
      <label class="block space-y-1 text-[var(--text-muted)]">
        <span>{{ t('restFreeCastSpellLabel') }}</span>
        <DfSelect
          v-model="studySpellRef"
          size="xs"
          :disabled="!studySlotId"
          :options="studySpellOptions"
          :aria-label="t('restFreeCastSpellLabel')"
          data-testid="rest-study-spell"
        />
      </label>
    </div>
  </div>
</template>

<style scoped>
</style>
