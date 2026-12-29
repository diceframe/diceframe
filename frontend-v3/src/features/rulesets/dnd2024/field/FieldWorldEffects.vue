<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import FieldWorldEffectForm from './FieldWorldEffectForm.vue'
import type { RulesetWorldEffect, RulesetWorldEffectView } from './worldEffectContract'

const props = withDefaults(defineProps<{
  worldEffects?: RulesetWorldEffectView | null
  isGm?: boolean
  busy?: boolean
}>(), {
  worldEffects: null,
  isGm: false,
  busy: false,
})

const emit = defineEmits<{ submit: [payload: JsonRecord] }>()
const { t } = useAppLocale()

const rows = computed<RulesetWorldEffect[]>(() => {
  const all = props.worldEffects?.effects || []
  return props.isGm
    ? all
    : all.filter(row => (row.visibility || 'public') !== 'gm')
})
const options = computed(() => props.worldEffects?.options || [])

function title(row: RulesetWorldEffect): string {
  return row.spell_name || row.effect
}

function isActive(row: RulesetWorldEffect): boolean {
  return (row.status || 'active') === 'active'
}

function sourceLabel(row: RulesetWorldEffect): string {
  return row.source === 'gm'
    ? t('fieldWorldEffectSourceGm')
    : t('fieldWorldEffectSourceCast')
}

function visibilityLabel(row: RulesetWorldEffect): string {
  return row.visibility === 'gm' ? t('fieldGmFactGm') : t('fieldGmFactPublic')
}

function declarationsLabel(row: RulesetWorldEffect): string {
  return (row.declarations || [])
    .map(item => String(item.label || '').trim())
    .filter(Boolean)
    .join(' / ')
}

function durationLabel(row: RulesetWorldEffect): string {
  if (row.expires_at_minute !== undefined && row.expires_at_minute !== null) {
    return t('fieldWorldEffectExpiresAt', { minute: row.expires_at_minute })
  }
  if (row.duration_kind === 'until_dispelled') return t('fieldWorldEffectUntilDispelled')
  if (row.duration_kind === 'until_cleared') return t('fieldWorldEffectUntilCleared')
  return ''
}

function endReasonLabel(row: RulesetWorldEffect): string {
  if (row.end_reason === 'expired') return t('fieldWorldEffectEndedExpired')
  if (row.end_reason === 'cleared') return t('fieldWorldEffectEndedCleared')
  if (row.end_reason === 'concentration_ended') return t('fieldWorldEffectEndedConcentration')
  return row.end_reason || ''
}

function clear(row: RulesetWorldEffect): void {
  if (!props.isGm || !isActive(row)) return
  emit('submit', { type: 'world_effect.clear', effect_id: row.effect_id })
}

function submitForm(payload: JsonRecord): void {
  emit('submit', payload)
}
</script>

<template>
  <section
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3"
    data-testid="field-world-effects"
  >
    <div class="space-y-0.5">
      <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ t('fieldWorldEffectsTitle') }}</h3>
      <p class="text-xs text-[var(--text-muted)]">{{ t('fieldWorldEffectsHint') }}</p>
    </div>

    <p
      v-if="!rows.length"
      class="text-xs text-[var(--text-muted)]"
      data-testid="field-world-effects-empty"
    >
      {{ t('fieldWorldEffectsEmpty') }}
    </p>
    <ul v-else class="space-y-1.5 text-xs text-[var(--text-secondary)]" data-testid="field-world-effects-list">
      <li
        v-for="row in rows"
        :key="row.effect_id"
        class="rounded-lg border border-[var(--border-subtle)] px-3 py-2 space-y-1"
        data-testid="field-world-effect"
      >
        <div class="flex flex-wrap items-center gap-1.5">
          <span class="font-medium text-[var(--text-primary)]">{{ title(row) }}</span>
          <span class="rounded bg-[var(--bg-surface-1)] px-1.5 py-0.5">{{ sourceLabel(row) }}</span>
          <span class="rounded bg-[var(--bg-surface-1)] px-1.5 py-0.5">{{ visibilityLabel(row) }}</span>
          <span
            class="rounded px-1.5 py-0.5"
            :class="isActive(row) ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'bg-[var(--bg-surface-1)]'"
          >
            {{ isActive(row) ? t('fieldWorldEffectStatusActive') : t('fieldWorldEffectStatusEnded') }}
          </span>
        </div>
        <div
          v-if="declarationsLabel(row)"
          class="text-[var(--text-secondary)]"
          data-testid="field-world-effect-declarations"
        >
          {{ declarationsLabel(row) }}
        </div>
        <div v-if="row.slot_level" class="text-[var(--text-muted)]" data-testid="field-world-effect-slot">
          {{ t('fieldWorldEffectSlotOption', { level: row.slot_level }) }}
        </div>
        <div v-if="isActive(row) && durationLabel(row)" class="text-[var(--text-muted)]">
          {{ durationLabel(row) }}
        </div>
        <div v-if="!isActive(row) && endReasonLabel(row)" class="text-[var(--text-muted)]">
          {{ endReasonLabel(row) }}
        </div>
        <div v-if="isGm && isActive(row)" class="pt-0.5">
          <DfButton
            size="xs"
            variant="outline"
            :disabled="busy"
            data-testid="field-world-effect-clear"
            @click="clear(row)"
          >
            {{ t('fieldWorldEffectClear') }}
          </DfButton>
        </div>
      </li>
    </ul>

    <FieldWorldEffectForm
      v-if="isGm && options.length"
      :options="options"
      :busy="busy"
      @submit="submitForm"
    />
  </section>
</template>
