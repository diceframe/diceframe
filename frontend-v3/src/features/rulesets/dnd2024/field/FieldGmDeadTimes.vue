<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import type { DeathTimeSubmitPayload, RulesetDeadTime } from './deathTimeContract'

const props = withDefaults(defineProps<{
  deadTimes: RulesetDeadTime[]
  busy?: boolean
}>(), {
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: DeathTimeSubmitPayload]
}>()

const { t } = useAppLocale()
const units = [
  { value: 'minutes', factor: 1, key: 'fieldDeadTimesMinutes' },
  { value: 'hours', factor: 60, key: 'fieldDeadTimesHours' },
  { value: 'days', factor: 1440, key: 'fieldDeadTimesDays' },
  { value: 'years', factor: 525600, key: 'fieldDeadTimesYears' },
] as const

const drafts = reactive<Record<string, { amount: string; unit: string; note: string }>>({})
const unknown = computed(() => props.deadTimes.filter(row => !row.known))

watch(unknown, rows => {
  for (const row of rows) {
    if (!(row.target_id in drafts)) {
      drafts[row.target_id] = { amount: '1', unit: 'days', note: '' }
    }
  }
}, { immediate: true })

const MAX_DEAD_MINUTES = 525_600_000

function submittedMinutes(row: RulesetDeadTime): number | null {
  const draft = drafts[row.target_id]
  const unit = units.find(item => item.value === draft?.unit)
  const raw = String(draft?.amount ?? '').trim()
  if (!unit || !raw) return null
  const amount = Number(raw)
  if (!Number.isFinite(amount) || amount < 0) return null
  const minutes = Math.round(amount * unit.factor)
  if (!Number.isFinite(minutes) || minutes < 0 || minutes > MAX_DEAD_MINUTES) return null
  return minutes
}

function submit(row: RulesetDeadTime): void {
  const deadMinutes = submittedMinutes(row)
  if (deadMinutes === null) return
  const note = String(drafts[row.target_id]?.note || '').trim()
  emit('submit', {
    type: 'character.death_time.set',
    target_id: row.target_id,
    dead_minutes: deadMinutes,
    ...(note ? { note } : {}),
  })
}
</script>

<template>
  <section
    v-if="unknown.length"
    class="space-y-2"
    data-testid="field-gm-dead-times"
  >
    <div class="space-y-0.5">
      <h4 class="text-xs font-bold text-[var(--text-primary)]">{{ t('fieldDeadTimesTitle') }}</h4>
      <p class="text-[11px] text-[var(--text-muted)]">{{ t('fieldDeadTimesHint') }}</p>
    </div>
    <article
      v-for="row in unknown"
      :key="row.target_id"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-3 space-y-2"
      data-testid="dead-time-row"
      :data-target-id="row.target_id"
    >
      <p class="text-xs font-semibold text-[var(--text-primary)]">{{ row.name }}</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <label class="space-y-1 text-[11px] text-[var(--text-secondary)]">
          <span>{{ t('fieldDeadTimesLength') }}</span>
          <DfInput
            v-model="drafts[row.target_id].amount"
            :data-testid="`dead-time-amount-${row.target_id}`"
            class="h-8 text-xs"
          />
        </label>
        <label class="space-y-1 text-[11px] text-[var(--text-secondary)]">
          <span>{{ t('fieldDeadTimesUnit') }}</span>
          <DfSelect
            v-model="drafts[row.target_id].unit"
            size="xs"
            class="rounded-lg"
            :data-testid="`dead-time-unit-${row.target_id}`"
          >
            <option v-for="unit in units" :key="unit.value" :value="unit.value">
              {{ t(unit.key) }}
            </option>
          </DfSelect>
        </label>
      </div>
      <DfInput
        v-model="drafts[row.target_id].note"
        :placeholder="t('fieldDeadTimesNote')"
        :data-testid="`dead-time-note-${row.target_id}`"
        class="h-8 text-xs"
      />
      <DfButton
        size="xs"
        variant="primary"
        :disabled="busy || submittedMinutes(row) === null"
        :data-testid="`dead-time-submit-${row.target_id}`"
        @click="submit(row)"
      >
        {{ t('fieldDeadTimesSubmit') }}
      </DfButton>
    </article>
  </section>
</template>

<style scoped>
</style>
