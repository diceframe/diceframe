<script setup lang="ts">
import { computed } from 'vue'
import { BookMarked } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'

export interface BookOfShadowsSpec {
  cantrip_count: number
  ritual_count: number
  options: {
    cantrips: Array<{ ref: string; name: string }>
    rituals: Array<{ ref: string; name: string }>
  }
}

const props = defineProps<{
  field: BookOfShadowsSpec
}>()

const cantrips = defineModel<string[]>('cantrips', { required: true })
const rituals = defineModel<string[]>('rituals', { required: true })
const { t } = useAppLocale()

const complete = computed(() => (
  cantrips.value.length === props.field.cantrip_count
  && rituals.value.length === props.field.ritual_count
))

const partial = computed(() => (
  !complete.value && (cantrips.value.length > 0 || rituals.value.length > 0)
))

function toggle(slot: 'cantrips' | 'rituals', refId: string): void {
  const current = slot === 'cantrips' ? cantrips.value : rituals.value
  const limit = slot === 'cantrips' ? props.field.cantrip_count : props.field.ritual_count
  const next = current.includes(refId)
    ? current.filter(item => item !== refId)
    : current.length < limit
      ? [...current, refId]
      : current
  if (slot === 'cantrips') cantrips.value = next
  else rituals.value = next
}
</script>

<template>
  <fieldset
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2.5"
    data-testid="book-of-shadows"
  >
    <legend class="px-1.5 text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1">
      <BookMarked class="h-3.5 w-3.5" />
      <span>{{ t('bookOfShadowsTitle') }}</span>
    </legend>
    <p class="text-[11px] text-[var(--text-muted)]">{{ t('bookOfShadowsHint') }}</p>

    <div class="space-y-1.5">
      <div class="text-xs font-medium text-[var(--text-primary)]">
        {{ t('bookOfShadowsCantrips', { chosen: cantrips.length, total: field.cantrip_count }) }}
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="spell in field.options.cantrips"
          :key="spell.ref"
          type="button"
          class="px-2.5 py-1 rounded-full border text-xs cursor-pointer transition-colors"
          :class="cantrips.includes(spell.ref)
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
          @click="toggle('cantrips', spell.ref)"
        >
          {{ spell.name }}
        </button>
      </div>
    </div>

    <div class="space-y-1.5">
      <div class="text-xs font-medium text-[var(--text-primary)]">
        {{ t('bookOfShadowsRituals', { chosen: rituals.length, total: field.ritual_count }) }}
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="spell in field.options.rituals"
          :key="spell.ref"
          type="button"
          class="px-2.5 py-1 rounded-full border text-xs cursor-pointer transition-colors"
          :class="rituals.includes(spell.ref)
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
          @click="toggle('rituals', spell.ref)"
        >
          {{ spell.name }}
        </button>
      </div>
    </div>

    <p v-if="partial" class="text-[11px] text-[var(--danger)]" data-testid="book-of-shadows-partial">
      {{ t('bookOfShadowsPartial') }}
    </p>
  </fieldset>
</template>

<style scoped>
</style>
