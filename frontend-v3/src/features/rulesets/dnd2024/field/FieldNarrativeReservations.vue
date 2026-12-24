<script setup lang="ts">
import { computed, reactive } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetNarrativeReservation } from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  reservations: RulesetNarrativeReservation[]
  isGm?: boolean
  busy?: boolean
}>(), {
  isGm: false,
  busy: false,
})

const emit = defineEmits<{ submit: [payload: JsonRecord] }>()
const { t } = useAppLocale()
const gmRejectReasons = reactive<Record<string, string>>({})

const gmPending = computed(() => (
  props.reservations.filter(item => item.status === 'pending')
))

function gmMetaLine(item: RulesetNarrativeReservation): string {
  const parts = [
    item.casting_time,
    item.range,
    item.duration,
    item.concentration ? t('fieldNarrativeConcentration') : '',
    item.ritual ? t('fieldRitualCast') : '',
    (item.components || []).length ? (item.components || []).join(', ') : '',
  ]
  return parts.map(part => String(part || '').trim()).filter(Boolean).join(' · ')
}

function declarationText(item: RulesetNarrativeReservation): string {
  return (item.declarations || [])
    .map(entry => String(entry && entry.label ? entry.label : '').trim())
    .filter(Boolean)
    .join(', ')
}

function factText(item: RulesetNarrativeReservation): string {
  const facts = item.auto_facts?.defaults
  if (!Array.isArray(facts)) return ''
  return facts.map(raw => {
    const fact = (raw && typeof raw === 'object' ? raw : {}) as JsonRecord
    const value = (fact.value && typeof fact.value === 'object' ? fact.value : {}) as JsonRecord
    const slot = String(fact.slot || '')
    const label = String(value.label || item.spell_name || fact.id || '')
    if (slot === 'scene.light_sources') {
      const level = String(value.level || '')
      return t('fieldNarrativeFactLight', {
        label,
        radius: String(value.radius_ft ?? ''),
        level: t(level === 'dim' ? 'fieldNarrativeLightDim' : 'fieldNarrativeLightBright'),
      })
    }
    return label
  }).filter(Boolean).join(', ')
}

function statusLabel(status: string): string {
  if (status === 'confirmed') return t('fieldNarrativeStatusConfirmed')
  if (status === 'rejected') return t('fieldNarrativeStatusRejected')
  return t('fieldNarrativeWaiting')
}

function confirmReservation(item: RulesetNarrativeReservation): void {
  const payload = item.actions?.confirm
  if (!payload) return
  emit('submit', payload)
}

function rejectReservation(item: RulesetNarrativeReservation): void {
  const payload = item.actions?.reject
  if (!payload) return
  const reason = String(gmRejectReasons[item.reservation_id] || '').trim()
  emit('submit', { ...payload, ...(reason ? { reason } : {}) })
}
</script>

<template>
  <section
    v-if="isGm && gmPending.length"
    data-testid="field-narrative-gm"
    class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 p-3 space-y-2.5"
  >
    <h4 class="text-xs font-bold text-[var(--text-primary)]">{{ t('fieldNarrativeGmPendingTitle') }}</h4>
    <div
      v-for="item in gmPending"
      :key="item.reservation_id"
      data-testid="field-narrative-gm-card"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1.5"
    >
      <div class="flex flex-wrap items-start justify-between gap-2">
        <p class="text-xs font-semibold text-[var(--text-primary)]">
          {{ item.spell_name }} (Lv.{{ item.level ?? 0 }})
        </p>
        <p class="text-[11px] text-[var(--text-muted)]">
          {{ t('fieldNarrativeCaster') }}: {{ item.actor_name || item.actor_id }}
          <span v-if="item.ritual"> · {{ t('fieldRitualCast') }}</span>
          <span v-else-if="Number(item.slot_level || 0) > 0"> · Lv.{{ item.slot_level }}</span>
        </p>
      </div>
      <p v-if="gmMetaLine(item)" class="text-[11px] text-[var(--text-muted)]">{{ gmMetaLine(item) }}</p>
      <p
        v-if="item.description"
        data-testid="field-narrative-spell-text"
        class="text-xs text-[var(--text-secondary)] whitespace-pre-line"
      >{{ item.description }}</p>
      <p v-if="item.hint" data-testid="field-narrative-hint" class="text-[11px] text-[var(--text-secondary)]">
        <span class="font-medium">{{ t('fieldNarrativeGmHint') }}:</span> {{ item.hint }}
      </p>
      <p v-if="declarationText(item)" class="text-[11px] text-[var(--text-secondary)]">
        {{ t('fieldNarrativeDeclarations') }}: {{ declarationText(item) }}
      </p>
      <p v-if="factText(item)" class="text-[11px] text-[var(--text-secondary)]">
        {{ t('fieldNarrativeSummary') }}: {{ factText(item) }}
      </p>
      <p v-if="item.material_text" class="text-[11px] text-[var(--text-secondary)]">
        {{ t('fieldNarrativeMaterial') }}: {{ item.material_text }}
      </p>
      <p v-if="item.material_check === 'needs_gm'" class="text-[11px] text-[var(--danger)]">
        {{ t('fieldNarrativeMaterialNeeded') }}<span v-if="item.material_text">: {{ item.material_text }}</span>
      </p>
      <div class="flex flex-wrap items-center gap-1.5 pt-0.5">
        <DfButton size="xs" variant="primary" :disabled="busy" data-testid="field-narrative-confirm" @click="confirmReservation(item)">
          {{ t('fieldNarrativeConfirm') }}
        </DfButton>
        <DfInput
          v-model="gmRejectReasons[item.reservation_id]"
          :placeholder="t('fieldNarrativeRejectReasonPlaceholder')"
          class="!h-8 !text-xs max-w-[220px]"
        />
        <DfButton size="xs" variant="outline" :disabled="busy" data-testid="field-narrative-reject" @click="rejectReservation(item)">
          {{ t('fieldNarrativeReject') }}
        </DfButton>
      </div>
    </div>
  </section>

  <div
    v-if="!isGm && reservations.length"
    data-testid="field-narrative-status"
    class="space-y-1.5"
  >
    <div
      v-for="item in reservations"
      :key="item.reservation_id"
      data-testid="field-narrative-card"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 text-xs space-y-0.5"
    >
      <p class="font-medium text-[var(--text-primary)]">
        {{ item.spell_name }} · {{ statusLabel(item.status) }}
      </p>
      <p v-if="declarationText(item)" class="text-[11px] text-[var(--text-secondary)]">
        {{ t('fieldNarrativeTarget') }}: {{ declarationText(item) }}
      </p>
      <p v-if="factText(item)" class="text-[11px] text-[var(--text-secondary)]">
        {{ t('fieldNarrativeSummary') }}: {{ factText(item) }}
      </p>
      <p v-if="item.status === 'pending' && item.material_check === 'needs_gm'" class="text-[11px] text-[var(--text-muted)]">
        {{ t('fieldNarrativeMaterialNeeded') }}
      </p>
      <p v-if="item.status === 'rejected' && item.reason" class="text-[11px] text-[var(--text-muted)]">
        {{ t('fieldNarrativeRejectReasonLabel') }}: {{ item.reason }}
      </p>
    </div>
  </div>
</template>
