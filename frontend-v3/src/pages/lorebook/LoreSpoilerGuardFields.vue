<script setup lang="ts">
import { ShieldAlert } from 'lucide-vue-next'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'

const editing = defineModel<Record<string, unknown>>('editing', { required: true })

const { t } = useAppLocale()

function strVal(key: string): string {
  return String(editing.value[key] || '')
}

function numVal(key: string): string | number {
  const value = editing.value[key]
  return typeof value === 'number' || typeof value === 'string' ? value : ''
}

function setField(key: string, value: unknown) {
  editing.value[key] = value
}

function setRound(value: unknown) {
  const text = String(value ?? '').trim()
  if (!text) {
    editing.value.spoiler_reveal_after_round = 0
    return
  }
  const parsed = Number(text)
  editing.value.spoiler_reveal_after_round = Number.isFinite(parsed) && parsed > 0 ? Math.floor(parsed) : 0
}
</script>

<template>
  <section class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-soft)]/35 p-3 space-y-2.5 text-xs">
    <div class="flex items-center justify-between gap-2">
      <div class="flex items-center gap-1.5 font-semibold text-[var(--warning)]">
        <ShieldAlert class="h-3.5 w-3.5 shrink-0" />
        <span>{{ t('loreSpoilerGuardTitle') }}</span>
      </div>
      <label class="inline-flex items-center gap-1.5 text-[11.5px] text-[var(--text-primary)]">
        <DfSwitch
          :model-value="Boolean(editing.spoiler_sealed)"
          :label="t('loreSpoilerSealed')"
          @update:model-value="setField('spoiler_sealed', $event)"
        />
        <span>{{ t('loreSpoilerSealed') }}</span>
      </label>
    </div>
    <p class="text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('loreSpoilerGuardHint') }}</p>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <DfField for-id="lore-spoiler-round" :label="t('loreSpoilerRevealRound')" class="space-y-1">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            min="0"
            class="h-8 font-mono text-xs"
            :model-value="numVal('spoiler_reveal_after_round')"
            @update:model-value="setRound($event)"
          />
        </template>
      </DfField>
      <DfField for-id="lore-spoiler-clues" :label="t('loreSpoilerRequiredClues')" class="space-y-1">
        <template #default="{ id }">
          <DfInput
            :id="id"
            :model-value="strVal('spoiler_required_clues')"
            :placeholder="t('loreSpoilerRequiredCluesPlaceholder')"
            @update:model-value="setField('spoiler_required_clues', String($event ?? ''))"
          />
        </template>
      </DfField>
    </div>

    <DfField for-id="lore-spoiler-terms" :label="t('loreSpoilerSealedTerms')" class="space-y-1">
      <template #default="{ id }">
        <DfInput
          :id="id"
          :model-value="strVal('spoiler_sealed_terms')"
          :placeholder="t('loreSpoilerSealedTermsPlaceholder')"
          @update:model-value="setField('spoiler_sealed_terms', String($event ?? ''))"
        />
      </template>
    </DfField>

    <DfField for-id="lore-spoiler-summary" :label="t('loreSpoilerPublicSummary')" class="space-y-1">
      <template #default="{ id }">
        <DfTextarea
          :id="id"
          :model-value="strVal('spoiler_public_summary')"
          :rows="2"
          :placeholder="t('loreSpoilerPublicSummaryPlaceholder')"
          @update:model-value="setField('spoiler_public_summary', String($event ?? ''))"
        />
      </template>
    </DfField>
  </section>
</template>
