<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  statblock: Record<string, unknown> | null
  available: boolean
}>()

const { t } = useAppLocale()

const rows = computed(() => {
  if (!props.available || !props.statblock) return []
  return Object.entries(props.statblock)
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([key, value]) => ({
      key,
      label: t(`dnd2024ActorStat_${key}`) === `dnd2024ActorStat_${key}` ? key : t(`dnd2024ActorStat_${key}`),
      value: typeof value === 'object' ? JSON.stringify(value) : String(value),
    }))
})
</script>

<template>
  <div class="space-y-2 text-xs">
    <p v-if="!available || !rows.length" class="text-[var(--text-secondary)]">
      {{ t('actorDossierNoStatblock') }}
    </p>
    <dl v-else class="divide-y divide-[var(--border-subtle)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]">
      <div v-for="row in rows" :key="row.key" class="flex flex-wrap items-start justify-between gap-2 px-3 py-2">
        <dt class="text-[var(--text-muted)]">{{ row.label }}</dt>
        <dd class="font-mono text-[var(--text-primary)] break-words max-w-[70%] text-right">{{ row.value }}</dd>
      </div>
    </dl>
  </div>
</template>
