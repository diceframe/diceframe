<script setup lang="ts">
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  pendingSubclassRow: JsonRecord | null
  pendingSubclass: string
  pendingBusy: boolean
  error: string
  preview: JsonRecord | null
  hpDiff: JsonRecord
  diff: JsonRecord
  hpMethod: string
  hpRoll?: number
}>()

const emit = defineEmits<{
  'update:pendingSubclass': [val: string]
  completePendingSubclass: []
  'update:hpMethod': [val: string]
  'update:hpRoll': [val: number]
  refresh: []
}>()

const { t } = useAppLocale()
</script>

<template>
  <!-- Pending Card Choices Repair -->
  <fieldset v-if="pendingSubclassRow" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 space-y-2 text-xs">
    <legend class="px-1.5 font-semibold text-[var(--accent-strong)]">{{ t('advPendingChoicesTitle') }}</legend>
    <div class="flex flex-wrap items-center gap-2">
      <select
        :value="pendingSubclass"
        class="flex-1 min-w-[180px] h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs"
        @change="emit('update:pendingSubclass', ($event.target as HTMLSelectElement).value)"
      >
        <option value="" disabled>{{ t('advChoosePlaceholder') }}</option>
        <option v-for="opt in (pendingSubclassRow.options as JsonRecord[])" :key="String(opt.value)" :value="String(opt.value)">
          {{ opt.name }}
        </option>
      </select>
      <DfButton size="xs" variant="primary" :disabled="!pendingSubclass || pendingBusy" :loading="pendingBusy" @click="emit('completePendingSubclass')">
        {{ t('advCompleteSubclass') }}
      </DfButton>
    </div>
  </fieldset>

  <p v-if="error" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]" role="alert">{{ error }}</p>

  <!-- Level Summary -->
  <div v-if="preview" class="grid grid-cols-3 gap-2.5 text-xs">
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
      <div class="text-[var(--text-muted)]">{{ t('advLevelProgress') }}</div>
      <div class="text-sm font-bold font-mono text-[var(--accent-strong)] mt-0.5">
        Lv.{{ preview.from_level }} → Lv.{{ preview.to_level }}
      </div>
    </div>
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
      <div class="text-[var(--text-muted)]">{{ t('advHpGain') }}</div>
      <div class="text-sm font-bold font-mono text-[var(--success)] mt-0.5">+{{ hpDiff.gain ?? 0 }} HP</div>
    </div>
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
      <div class="text-[var(--text-muted)]">{{ t('advFeaturesGained') }}</div>
      <div class="text-sm font-bold font-mono text-[var(--text-primary)] mt-0.5">
        {{ Array.isArray(diff.gained_feature_ids) ? diff.gained_feature_ids.length : 0 }}
      </div>
    </div>
  </div>

  <!-- HP Method -->
  <fieldset v-if="preview" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2 text-xs">
    <legend class="px-1.5 font-semibold text-[var(--text-primary)]">{{ t('advHpMethod') }}</legend>
    <div class="flex flex-wrap items-center gap-4">
      <label class="inline-flex items-center gap-1.5 cursor-pointer">
        <input type="radio" value="fixed" :checked="hpMethod === 'fixed'" @change="emit('update:hpMethod', 'fixed'); emit('refresh')">
        <span>{{ t('advHpFixed') }}</span>
      </label>
      <label class="inline-flex items-center gap-1.5 cursor-pointer">
        <input type="radio" value="rolled" :checked="hpMethod === 'rolled'" @change="emit('update:hpMethod', 'rolled'); emit('refresh')">
        <span>{{ t('advHpRolled') }}</span>
      </label>
      <input
        v-if="hpMethod === 'rolled'"
        :value="hpRoll ?? ''"
        type="number"
        min="1"
        max="20"
        class="w-16 h-7 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono text-xs"
        @change="emit('update:hpRoll', Number(($event.target as HTMLInputElement).value)); emit('refresh')"
      >
    </div>
  </fieldset>
</template>
