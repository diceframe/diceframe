<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import type {
  SheetDiff,
  SheetDiffEntry,
  SheetEmptySlot,
  SheetEntry,
  SheetSection as SheetSectionModel,
} from '../types.gen'

const props = withDefaults(defineProps<{
  section: SheetSectionModel
  diff?: SheetDiff | null
  onlyChanges?: boolean
  readonly?: boolean
}>(), {
  diff: null,
  onlyChanges: false,
  readonly: false,
})

const emit = defineEmits<{
  'select-entry': [entry: SheetEntry]
  'select-slot': [slot: SheetEmptySlot]
}>()

const { t } = useAppLocale()

const counts = computed(() => props.section.counts ?? { filled: 0, empty: 0 })
const entries = computed<SheetEntry[]>(() => (Array.isArray(props.section.entries) ? props.section.entries : []))
const emptySlots = computed<SheetEmptySlot[]>(() => (Array.isArray(props.section.empty_slots) ? props.section.empty_slots : []))
const diffEntries = computed<SheetDiffEntry[]>(() => (Array.isArray(props.diff?.entries) ? props.diff!.entries : []))

const diffByEntry = computed(() => {
  const map = new Map<string, SheetDiffEntry>()
  for (const entry of diffEntries.value) {
    if (!entry || entry.section_id !== props.section.id) continue
    map.set(entry.entry_id, entry)
  }
  return map
})

const removedGhosts = computed<SheetEntry[]>(() => {
  const known = new Set(entries.value.map((entry) => entry.id))
  const ghosts: SheetEntry[] = []
  for (const entry of diffByEntry.value.values()) {
    if (entry.change !== 'removed' || known.has(entry.entry_id)) continue
    ghosts.push({ id: entry.entry_id, label: entry.label, value: entry.after ?? entry.before ?? '' })
  }
  return ghosts
})

const allEntries = computed<SheetEntry[]>(() => [...entries.value, ...removedGhosts.value])
const visibleEntries = computed<SheetEntry[]>(() => (props.onlyChanges
  ? allEntries.value.filter((entry) => diffByEntry.value.has(entry.id))
  : allEntries.value))

const shown = computed(() => !props.onlyChanges || visibleEntries.value.length > 0)
const countsSummary = computed(() => {
  const total = counts.value.filled + counts.value.empty
  if (total <= 0) return ''
  return t('workbenchSheet.counts', { filled: counts.value.filled, empty: counts.value.empty })
})
const unavailableReason = computed(() => {
  const reason = emptySlots.value.map((slot) => slot.reason).find((value): value is string => typeof value === 'string' && value.trim().length > 0)
  return reason ?? t('workbenchSheet.unavailable')
})

function diffFor(entry: SheetEntry): SheetDiffEntry | null {
  return diffByEntry.value.get(entry.id) ?? null
}
</script>

<template>
  <section v-if="shown" :data-testid="`sheet-section-${section.id}`" class="space-y-2">
    <header class="flex items-center justify-between gap-2">
      <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ section.title }}</h3>
      <span v-if="countsSummary" data-testid="sheet-section-counts" class="text-[11px] text-[var(--text-muted)]">{{ countsSummary }}</span>
    </header>

    <p v-if="section.availability === 'unavailable'" data-testid="sheet-unavailable" class="text-xs text-[var(--text-muted)]">
      {{ unavailableReason }}
    </p>

    <ul v-if="visibleEntries.length > 0" class="space-y-1.5">
      <li v-for="entry in visibleEntries" :key="entry.id">
        <component
          :is="readonly ? 'div' : 'button'"
          v-bind="readonly ? {} : { type: 'button' }"
          :data-testid="`sheet-entry-${entry.id}`"
          class="w-full space-y-0.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-2.5 py-1.5 text-left"
          :class="{ 'transition-colors hover:border-[var(--accent-border)] cursor-pointer': !readonly }"
          @click="!readonly && emit('select-entry', entry)"
        >
          <span class="flex items-center justify-between gap-2 text-xs">
            <span class="font-medium text-[var(--text-primary)]">{{ entry.label }}</span>
            <span class="text-[var(--text-secondary)]">{{ entry.value }}</span>
          </span>
          <span v-if="entry.detail" data-testid="sheet-entry-detail" class="block text-[11px] text-[var(--text-muted)]">{{ entry.detail }}</span>
          <span class="flex flex-wrap items-center gap-1.5">
            <span v-if="entry.automation_level" data-testid="sheet-entry-automation" class="rounded-md border border-[var(--border-subtle)] px-1.5 py-0.5 text-[11px] text-[var(--text-muted)]">
              {{ t(`workbenchAutomation.${entry.automation_level}`) }}
            </span>
            <span v-if="diffFor(entry)" data-testid="sheet-entry-diff" class="text-[11px] text-[var(--accent-strong)]">
              <template v-if="diffFor(entry)!.change === 'added'">{{ t('workbenchSheet.diffAdded') }}</template>
              <template v-else-if="diffFor(entry)!.change === 'changed'">
                <span>{{ t('workbenchSheet.diffChanged') }}</span>
                <span v-if="diffFor(entry)!.before || diffFor(entry)!.after">: {{ diffFor(entry)!.before || '' }} → {{ diffFor(entry)!.after || '' }}</span>
              </template>
              <template v-else>
                <span>{{ t('workbenchSheet.diffRemoved') }}</span>
                <span v-if="diffFor(entry)!.after">: {{ diffFor(entry)!.after }}</span>
              </template>
            </span>
          </span>
        </component>
      </li>
    </ul>

    <div v-if="!onlyChanges && emptySlots.length > 0" class="flex flex-wrap gap-1.5">
      <component
        :is="readonly ? 'span' : 'button'"
        v-for="slot in emptySlots"
        :key="slot.id"
        v-bind="readonly ? {} : { type: 'button' }"
        data-testid="sheet-empty-slot"
        class="rounded-lg border border-dashed border-[var(--border-strong)] px-2 py-1 text-[11px] text-[var(--text-secondary)]"
        :class="{ 'transition-colors hover:border-[var(--accent-border)] hover:text-[var(--text-primary)] cursor-pointer': !readonly }"
        @click="!readonly && emit('select-slot', slot)"
      >
        {{ slot.label }}
      </component>
    </div>
  </section>
</template>
