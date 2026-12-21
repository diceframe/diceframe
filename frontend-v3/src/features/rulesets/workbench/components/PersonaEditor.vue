<script setup lang="ts">
import { computed } from 'vue'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'
import { isPlainObject } from '../draft'
import { formatWorkbenchIssue } from '../errors'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { Issue, PersonaSlotKey, PersonaSuggestion, Requirement } from '../types.gen'

const props = defineProps<{
  workbench: CharacterWorkbench
  requirement: Requirement
}>()

const { t } = useAppLocale()

const slots = computed(() => props.requirement.persona?.slots ?? [])
const suggestions = computed<PersonaSuggestion[]>(() => props.requirement.persona?.suggestions ?? [])
const totalLimit = computed(() => props.requirement.persona?.total_limit ?? null)
const persona = computed<Record<string, unknown>>(() => {
  const raw = props.workbench.draft.value.persona
  return isPlainObject(raw) ? raw : {}
})
const issues = computed<Issue[]>(() => props.workbench.issues.value)

function textOf(key: PersonaSlotKey): string {
  const raw = persona.value[key]
  return typeof raw === 'string' ? raw : ''
}

function onInput(key: PersonaSlotKey, value: string | number): void {
  props.workbench.setPersonaField(key, String(value))
}

function suggestionsFor(key: PersonaSlotKey): PersonaSuggestion[] {
  return suggestions.value.filter((item) => item && item.slot === key)
}

function warningsFor(key: PersonaSlotKey): Issue[] {
  return issues.value.filter((issue) => issue && issue.field === `persona.${key}`)
}

const totalLength = computed(() => slots.value.reduce((sum, slot) => sum + textOf(slot.key).length, 0))
</script>

<template>
  <div data-testid="persona-editor" class="space-y-2">
    <template v-if="slots.length > 0">
      <p v-if="requirement.required !== true" data-testid="persona-optional-hint" class="text-xs text-[var(--text-muted)]">
        {{ t('workbenchPersona.optionalHint') }}
      </p>

      <p v-if="totalLimit != null" data-testid="persona-total" class="text-xs text-[var(--text-muted)]">
        {{ t('workbenchPersona.counter', { count: totalLength, limit: totalLimit }) }}
      </p>
      <p v-if="totalLimit != null && totalLength > totalLimit" data-testid="persona-total-over" class="text-xs text-[var(--accent-strong)]">
        {{ t('workbenchPersona.totalOverLimit', { limit: totalLimit }) }}
      </p>

      <div v-for="slot in slots" :key="slot.key" class="space-y-1">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-xs font-medium text-[var(--text-secondary)]">{{ slot.label }}</span>
          <span v-if="slot.required" data-testid="persona-slot-required" class="rounded-md border border-[var(--border-subtle)] px-1.5 py-0.5 text-[11px] text-[var(--text-muted)]">
            {{ t('workbenchWorkspace.required') }}
          </span>
          <span :data-testid="`persona-counter-${slot.key}`" class="text-[11px] text-[var(--text-muted)]">
            {{ t('workbenchPersona.counter', { count: textOf(slot.key).length, limit: slot.limit }) }}
          </span>
        </div>
        <DfInput
          :model-value="textOf(slot.key)"
          :data-testid="`persona-input-${slot.key}`"
          @update:model-value="(value) => onInput(slot.key, value)"
        />
        <p v-if="textOf(slot.key).length > slot.limit" :data-testid="`persona-over-${slot.key}`" class="text-xs text-[var(--accent-strong)]">
          {{ t('workbenchPersona.overLimit', { limit: slot.limit }) }}
        </p>
        <div v-if="suggestionsFor(slot.key).length > 0" class="flex flex-wrap gap-1.5">
          <button
            v-for="(suggestion, index) in suggestionsFor(slot.key)"
            :key="`${slot.key}-${index}`"
            type="button"
            :data-testid="`persona-chip-${slot.key}-${index}`"
            class="rounded-full border border-[var(--border-subtle)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
            @click="onInput(slot.key, suggestion.text)"
          >
            {{ suggestion.text }}
          </button>
        </div>
        <p
          v-for="(issue, index) in warningsFor(slot.key)"
          :key="index"
          :data-testid="`persona-warning-${slot.key}`"
          class="text-xs text-[var(--text-muted)]"
        >
          {{ formatWorkbenchIssue(t, issue) }}
        </p>
      </div>
    </template>
  </div>
</template>
