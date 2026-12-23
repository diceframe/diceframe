<script setup lang="ts">
import { computed } from 'vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import {
  freeCastRows,
  grantRows,
  setFreeCast,
  spellLimits,
  spellSelection,
  toggleSpell,
  type FreeCastRow,
  type SpellGroup,
} from '../advancementSpells'
import SpellPicker from './SpellPicker.vue'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { PlanOption, Requirement } from '../types.gen'

const props = defineProps<{
  workbench: CharacterWorkbench
  requirement: Requirement
}>()

const emit = defineEmits<{
  'inspect-option': [option: PlanOption]
}>()

const { t } = useAppLocale()

const draft = computed(() => props.workbench.draft.value)
const payload = computed<Record<string, unknown>>(() => props.requirement.payload ?? {})
const limits = computed(() => spellLimits(payload.value))
const selection = computed(() => spellSelection(props.requirement, draft.value))
const options = computed<PlanOption[]>(() => (
  Array.isArray(props.requirement.options) ? props.requirement.options : []
))
const freeRows = computed(() => freeCastRows(props.requirement))
const grants = computed(() => grantRows(props.requirement))

function levelOf(option: PlanOption): number {
  const level = option.facts?.level
  return typeof level === 'number' && Number.isInteger(level) ? level : 0
}

const cantripOptions = computed(() => options.value.filter((option) => levelOf(option) === 0))
const leveledOptions = computed(() => options.value.filter((option) => {
  const level = levelOf(option)
  if (level < 1) return false
  const maximum = limits.value.maximumSpellLevel
  return maximum === null || level <= maximum
}))
const preparedOptions = computed(() => (
  limits.value.slotProfile === 'spellbook'
    ? leveledOptions.value.filter((option) => selection.value.spellbook_refs.includes(option.ref))
    : leveledOptions.value
))

function write(next: Record<string, unknown> | null): void {
  if (!next) return
  const changed = props.workbench.setDraftField('choices', next)
  if (changed) props.workbench.followRequirement(props.requirement)
}

function onToggle(group: SpellGroup, refs: string[]): void {
  const current = group === 'cantrip'
    ? selection.value.cantrip_refs
    : group === 'prepared'
      ? selection.value.prepared_spell_refs
      : selection.value.spellbook_refs
  const added = refs.find((ref) => !current.includes(ref))
  const removed = current.find((ref) => !refs.includes(ref))
  const ref = added ?? removed
  if (!ref) return
  write(toggleSpell(props.requirement, draft.value, group, ref))
}

function currentFreeSpell(row: FreeCastRow): string {
  return selection.value.free_cast[row.slot_id]?.spell ?? ''
}

function freeSpellName(row: FreeCastRow): string {
  const ref = currentFreeSpell(row) || row.spell_ref
  if (!ref) return t('workbenchAdvancement.spellFreeCastPlaceholder')
  return row.options.find((option) => option.ref === ref)?.name
    ?? t('workbenchAdvancement.spellFreeCastPlaceholder')
}

function freeCastOptions(row: FreeCastRow): Array<{ value: string; label: string }> {
  return [
    { value: '', label: t('workbenchAdvancement.spellFreeCastPlaceholder') },
    ...row.options.map((option) => ({ value: option.ref, label: option.name })),
  ]
}

function onFreeCast(row: FreeCastRow, value: string | number): void {
  const ref = typeof value === 'string' ? value : String(value)
  write(setFreeCast(props.requirement, draft.value, row.slot_id, ref || null))
}
</script>

<template>
  <div data-testid="advancement-spells" class="space-y-3">
    <section data-testid="spell-cantrips" class="space-y-1.5">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-medium text-[var(--text-secondary)]">{{ t('workbenchAdvancement.spellCantrips') }}</h4>
        <span data-testid="spell-count-cantrip" class="text-[11px] text-[var(--text-muted)]">
          {{ t('workbenchAdvancement.spellCount', { count: selection.cantrip_refs.length, limit: limits.cantrips }) }}
        </span>
      </div>
      <SpellPicker
        :options="cantripOptions"
        :model-value="selection.cantrip_refs"
        multiple
        :max="limits.cantrips"
        @update:model-value="(refs) => onToggle('cantrip', refs)"
        @inspect="(option) => emit('inspect-option', option)"
      />
      <p v-if="limits.cantripReplaceLimit > 0" data-testid="spell-replace-hint-cantrip" class="text-[11px] text-[var(--text-muted)]">
        {{ t('workbenchAdvancement.spellReplaceHint', { count: limits.cantripReplaceLimit }) }}
      </p>
    </section>

    <section data-testid="spell-prepared" class="space-y-1.5">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-medium text-[var(--text-secondary)]">{{ t('workbenchAdvancement.spellPrepared') }}</h4>
        <span data-testid="spell-count-prepared" class="text-[11px] text-[var(--text-muted)]">
          {{ t('workbenchAdvancement.spellCount', { count: selection.prepared_spell_refs.length, limit: limits.prepared }) }}
        </span>
      </div>
      <SpellPicker
        :options="preparedOptions"
        :model-value="selection.prepared_spell_refs"
        multiple
        :max="limits.prepared"
        @update:model-value="(refs) => onToggle('prepared', refs)"
        @inspect="(option) => emit('inspect-option', option)"
      />
      <p v-if="limits.replaceLimit > 0" data-testid="spell-replace-hint-prepared" class="text-[11px] text-[var(--text-muted)]">
        {{ t('workbenchAdvancement.spellReplaceHint', { count: limits.replaceLimit }) }}
      </p>
    </section>

    <section v-if="limits.slotProfile === 'spellbook'" data-testid="spell-spellbook" class="space-y-1.5">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-medium text-[var(--text-secondary)]">{{ t('workbenchAdvancement.spellSpellbook') }}</h4>
        <span data-testid="spell-count-spellbook" class="text-[11px] text-[var(--text-muted)]">
          {{ t('workbenchAdvancement.spellCount', { count: selection.spellbook_refs.length, limit: limits.spellbook ?? 0 }) }}
        </span>
      </div>
      <p data-testid="spell-book-hint" class="text-[11px] text-[var(--text-muted)]">
        {{ t('workbenchAdvancement.spellBookHint', { additions: limits.spellbookAdditions }) }}
      </p>
      <SpellPicker
        :options="leveledOptions"
        :model-value="selection.spellbook_refs"
        multiple
        :max="limits.spellbook"
        @update:model-value="(refs) => onToggle('spellbook', refs)"
        @inspect="(option) => emit('inspect-option', option)"
      />
    </section>

    <section v-if="freeRows.length > 0" data-testid="spell-free-cast" class="space-y-2">
      <h4 class="text-xs font-medium text-[var(--text-secondary)]">{{ t('workbenchAdvancement.spellFreeCast') }}</h4>
      <div v-for="row in freeRows" :key="row.slot_id" class="grid grid-cols-[1fr_1fr] items-center gap-2">
        <span :data-testid="`free-cast-label-${row.slot_id}`" class="text-xs text-[var(--text-secondary)]">
          {{ freeSpellName(row) }}
        </span>
        <div :data-testid="`free-cast-${row.slot_id}`">
          <DfSelect
            :model-value="currentFreeSpell(row)"
            :aria-label="t('workbenchAdvancement.spellFreeCast')"
            :options="freeCastOptions(row)"
            @update:model-value="(value) => onFreeCast(row, value)"
          />
        </div>
      </div>
    </section>

    <p v-if="grants.length > 0" data-testid="spell-grants" class="text-xs text-[var(--text-muted)]">
      {{ t('workbenchAdvancement.spellGrants', { count: grants.length }) }}
    </p>
  </div>
</template>
