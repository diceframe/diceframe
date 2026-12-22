<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import OptionPicker from './OptionPicker.vue'
import type { PlanOption } from '../types.gen'
import {
  pendingSpellDeficit,
  type PendingSpellListKey,
  type PendingSpellRow,
} from '../advancementHost'

const props = withDefaults(defineProps<{
  rows: PendingSpellRow[]
  disabled?: boolean
}>(), {
  disabled: false,
})

const picks = defineModel<Record<string, string[]>>({ required: true })

const { t } = useAppLocale()

const bookRow = computed(() => props.rows.find((row) => row.listKey === 'spellbook_refs') ?? null)
const allowedBook = computed<Set<string>>(() => {
  const row = bookRow.value
  if (!row) return new Set()
  return new Set([...row.selected, ...(picks.value.spellbook_refs ?? [])])
})

function pickedOf(listKey: PendingSpellListKey): string[] {
  return picks.value[listKey] ?? []
}

function titleOf(listKey: PendingSpellListKey): string {
  if (listKey === 'cantrip_refs') return t('workbenchAdvancement.spellCantrips')
  if (listKey === 'prepared_spell_refs') return t('workbenchAdvancement.spellPrepared')
  return t('workbenchAdvancement.spellSpellbook')
}

function nameOf(row: PendingSpellRow, ref: string): string {
  return row.options.find((option) => option.value === ref)?.name ?? ref
}

function offeredOf(row: PendingSpellRow) {
  // A prepared spell must live in the spellbook.  When the spellbook row is
  // also pending, the legal prepared picks are the recorded book plus the
  // spells picked for the book in this same repair.
  if (row.listKey === 'prepared_spell_refs' && bookRow.value) {
    return row.options.filter((option) => allowedBook.value.has(option.value))
  }
  return row.options
}

function selectableOf(row: PendingSpellRow): PlanOption[] {
  const recorded = new Set(row.selected)
  return offeredOf(row)
    .filter((option) => !recorded.has(option.value))
    .map((option) => ({
      ref: option.value,
      name: option.name,
      description: null,
      facts: { level: option.level },
    }))
}

function onPick(row: PendingSpellRow, refs: string[]): void {
  const next: Record<string, string[]> = { ...picks.value, [row.listKey]: refs }
  if (row.listKey === 'spellbook_refs') {
    const book = new Set([...row.selected, ...refs])
    const prepared = next.prepared_spell_refs
    if (prepared) next.prepared_spell_refs = prepared.filter((ref) => book.has(ref))
  }
  picks.value = next
}
</script>

<template>
  <div data-testid="advancement-pending-spells" class="space-y-2">
    <section
      v-for="row in rows"
      :key="row.listKey"
      :data-testid="`advancement-pending-spell-${row.listKey}`"
      class="space-y-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5"
    >
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-[11px] font-semibold text-[var(--text-secondary)]">
          {{ titleOf(row.listKey) }}
        </h4>
        <span data-testid="advancement-pending-spell-count" class="text-[11px] text-[var(--text-muted)]">
          {{ t('workbenchAdvancement.spellCount', {
            count: row.selected.length + pickedOf(row.listKey).length,
            limit: row.expected,
          }) }}
        </span>
      </div>
      <p
        v-if="row.selected.length"
        data-testid="advancement-pending-spell-recorded"
        class="text-[11px] text-[var(--text-secondary)]"
      >
        <span class="mr-1.5">{{ t('workbenchAdvancement.pendingSpellExisting') }}</span>
        <span v-for="ref in row.selected" :key="ref" class="mr-1.5 inline-block">
          {{ nameOf(row, ref) }}
        </span>
      </p>
      <OptionPicker
        :options="selectableOf(row)"
        :model-value="pickedOf(row.listKey)"
        multiple
        searchable
        :max="pendingSpellDeficit(row)"
        :disabled="disabled"
        :search-placeholder="t('workbenchAdvancement.spellFreeCastPlaceholder')"
        @update:model-value="(refs) => onPick(row, refs)"
      />
    </section>
  </div>
</template>
