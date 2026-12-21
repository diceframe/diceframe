<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'
import { requirementSelection } from '../draft'
import { formatWorkbenchIssue } from '../errors'
import {
  draftPath as draftPathOf,
  requirementStatus,
  selectedRefs,
  selectionMode,
  visibleOptions,
} from '../requirementView'
import { isRequirementExpanded } from '../uiState'
import AbilityGenerationPanel from './AbilityGenerationPanel.vue'
import OptionPicker from './OptionPicker.vue'
import PersonaEditor from './PersonaEditor.vue'
import SpellPicker from './SpellPicker.vue'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { PlanOption, Requirement } from '../types.gen'

const props = defineProps<{
  workbench: CharacterWorkbench
  requirement: Requirement
  compact?: boolean
}>()

const emit = defineEmits<{
  'inspect-option': [option: PlanOption]
}>()

const { t } = useAppLocale()

const draft = computed(() => props.workbench.draft.value)
const ui = computed(() => props.workbench.ui.value)
const path = computed(() => draftPathOf(props.requirement))
const options = computed<PlanOption[]>(() => (Array.isArray(props.requirement.options) ? props.requirement.options : []))
const mode = computed(() => selectionMode(props.requirement, draft.value))
const selected = computed(() => selectedRefs(props.requirement, draft.value))
const expanded = computed(() => isRequirementExpanded(props.requirement, ui.value))
const status = computed(() => requirementStatus(props.requirement, draft.value, props.workbench.issues.value))
const readOnly = computed(() => {
  if (props.workbench.mode === 'advancement') return true
  if (props.requirement.kind === 'abilities' || props.requirement.kind === 'persona') return false
  return !path.value
})
const total = computed(() => props.requirement.total_options ?? options.value.length)
const collapsedOptions = computed(() => visibleOptions(props.requirement, selected.value, false, ''))
const visible = computed(() => (readOnly.value
  ? options.value
  : visibleOptions(props.requirement, selected.value, expanded.value, '')))
const canExpand = computed(() => !readOnly.value && options.value.length > 0 && total.value > collapsedOptions.value.length)
const showGuidedHint = computed(() => (
  !readOnly.value
  && !expanded.value
  && (props.requirement.recommended_refs ?? []).length === 0
  && selected.value.length === 0
  && options.value.length > 0
))
const requiredLabel = computed(() => (
  props.requirement.required === false ? t('workbenchWorkspace.optional') : t('workbenchWorkspace.required')
))
const statusText = computed(() => {
  const current = status.value
  if (current.state === 'error' || current.state === 'warning') {
    const first = current.issues.find((issue) => (issue.severity ?? 'error') !== 'info') ?? current.issues[0]
    if (first) return formatWorkbenchIssue(t, first)
  }
  return current.state === 'complete' ? t('workbenchWorkspace.complete') : t('workbenchWorkspace.incomplete')
})
const textValue = computed(() => {
  const raw = requirementSelection(props.requirement, draft.value)
  return typeof raw === 'string' ? raw : ''
})

function onSelection(nextRefs: string[]): void {
  if (readOnly.value) return
  const value: unknown = mode.value === 'single' ? (nextRefs[0] ?? undefined) : nextRefs
  const current = requirementSelection(props.requirement, draft.value)
  if (JSON.stringify(current) === JSON.stringify(value)) return
  const changed = props.workbench.setDraftField(path.value, value)
  if (changed) props.workbench.followRequirement(props.requirement)
}

function onTextInput(value: string | number): void {
  if (readOnly.value) return
  props.workbench.setDraftField(path.value, String(value))
}
</script>

<template>
  <section
    :data-testid="`req-block-${requirement.id}`"
    :data-state="status.state"
    tabindex="-1"
    class="space-y-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 outline-none focus-visible:border-[var(--accent-border)]"
  >
    <header class="space-y-1">
      <div class="flex flex-wrap items-center gap-2">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ requirement.title }}</h3>
        <span data-testid="req-required" class="rounded-md border border-[var(--border-subtle)] px-1.5 py-0.5 text-[11px] text-[var(--text-muted)]">{{ requiredLabel }}</span>
        <span
          :data-testid="`req-status-${requirement.id}`"
          :data-state="status.state"
          class="text-[11px] text-[var(--text-muted)]"
        >
          {{ statusText }}
        </span>
      </div>
      <p v-if="requirement.description" class="text-xs text-[var(--text-secondary)]">{{ requirement.description }}</p>
      <p v-if="requirement.guidance" class="text-xs text-[var(--text-muted)]">{{ requirement.guidance }}</p>
    </header>

    <template v-if="readOnly">
      <p data-testid="req-readonly" class="text-xs text-[var(--text-muted)]">{{ t('workbenchWorkspace.advancementReadOnly') }}</p>
      <ul v-if="options.length > 0" class="flex flex-wrap gap-1.5 text-[11px] text-[var(--text-secondary)]">
        <li
          v-for="option in options"
          :key="option.ref"
          class="rounded-md border border-[var(--border-subtle)] px-1.5 py-0.5"
        >
          {{ option.name }}
        </li>
      </ul>
    </template>

    <template v-else>
      <div v-if="showGuidedHint || canExpand" class="flex flex-wrap items-center gap-2">
        <span v-if="showGuidedHint" data-testid="req-guided-hint" class="text-xs text-[var(--text-muted)]">{{ t('workbenchPicker.guidedHint') }}</span>
        <DfButton
          v-if="canExpand"
          variant="ghost"
          size="xs"
          :data-testid="`req-toggle-${requirement.id}`"
          @click="workbench.toggleOverride(requirement.id, !expanded)"
        >
          {{ expanded ? t('workbenchPicker.collapseToRecommended') : t('workbenchPicker.expandAll', { count: total }) }}
        </DfButton>
      </div>

      <AbilityGenerationPanel
        v-if="requirement.kind === 'abilities'"
        :workbench="workbench"
        :requirement="requirement"
      />
      <PersonaEditor
        v-else-if="requirement.kind === 'persona'"
        :workbench="workbench"
        :requirement="requirement"
      />
      <SpellPicker
        v-else-if="requirement.kind === 'spell'"
        :options="visible"
        :model-value="selected"
        :multiple="mode === 'multi'"
        :max="requirement.max_selections ?? null"
        :allow-clear="mode === 'single'"
        :recommended="requirement.recommended_refs ?? []"
        :defaults="requirement.default_refs ?? []"
        @update:model-value="onSelection"
        @inspect="(option) => emit('inspect-option', option)"
      />
      <OptionPicker
        v-else-if="options.length > 0"
        :options="visible"
        :model-value="selected"
        :multiple="mode === 'multi'"
        :max="requirement.max_selections ?? null"
        :allow-clear="mode === 'single'"
        :recommended="requirement.recommended_refs ?? []"
        :defaults="requirement.default_refs ?? []"
        @update:model-value="onSelection"
        @inspect="(option) => emit('inspect-option', option)"
      />
      <DfInput
        v-else-if="requirement.kind === 'text'"
        :model-value="textValue"
        :data-testid="`req-text-${requirement.id}`"
        @update:model-value="onTextInput"
      />
    </template>
  </section>
</template>
