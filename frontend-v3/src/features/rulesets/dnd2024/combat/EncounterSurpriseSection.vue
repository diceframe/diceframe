<script setup lang="ts">
import { AlertTriangle } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'

export interface SurpriseTargetOption {
  id: string
  label: string
}

const actorIds = defineModel<string[]>('actorIds', { required: true })
const reason = defineModel<string>('reason', { required: true })

defineProps<{
  targets: SurpriseTargetOption[]
  disabled?: boolean
}>()

const { t } = useAppLocale()

function toggleActor(id: string) {
  actorIds.value = actorIds.value.includes(id)
    ? actorIds.value.filter(item => item !== id)
    : [...actorIds.value, id]
}
</script>

<template>
  <section
    v-if="targets.length"
    class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)]/25 p-3.5 space-y-2.5 text-xs"
    data-testid="surprise-declaration"
  >
    <div class="space-y-0.5">
      <div class="flex items-center gap-1.5 font-semibold text-[var(--warning)]">
        <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
        <span>{{ t('combatSurpriseTitle') }}</span>
      </div>
      <p class="text-[11px] text-[var(--text-muted)]">{{ t('combatSurpriseHint') }}</p>
    </div>

    <div class="flex flex-wrap gap-2">
      <label
        v-for="target in targets"
        :key="target.id"
        class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 cursor-pointer transition-colors"
        :class="actorIds.includes(target.id)
          ? 'border-[var(--warning)] bg-[var(--warning-soft)]/50 text-[var(--text-primary)] font-medium'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
      >
        <input
          type="checkbox"
          class="accent-[var(--accent)]"
          :checked="actorIds.includes(target.id)"
          :disabled="disabled"
          @change="toggleActor(target.id)"
        >
        <span>{{ target.label }}</span>
      </label>
    </div>

    <div v-if="actorIds.length" class="space-y-1">
      <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('combatSurpriseReason') }}</label>
      <input
        v-model="reason"
        type="text"
        maxlength="200"
        :disabled="disabled"
        :placeholder="t('combatSurpriseReasonPlaceholder')"
        class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      >
    </div>
  </section>
</template>
