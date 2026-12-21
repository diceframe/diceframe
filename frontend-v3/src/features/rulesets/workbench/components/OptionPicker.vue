<script setup lang="ts">
import { computed, ref } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'
import { formatWorkbenchIssue } from '../errors'
import { nextSelection } from '../requirementView'
import type { PlanOption } from '../types.gen'

const props = withDefaults(defineProps<{
  options: PlanOption[]
  modelValue: string[]
  multiple: boolean
  max?: number | null
  allowClear?: boolean
  searchable?: boolean
  recommended?: string[]
  defaults?: string[]
  searchPlaceholder?: string
  disabled?: boolean
}>(), {
  max: null,
  allowClear: false,
  searchable: false,
  recommended: () => [],
  defaults: () => [],
  searchPlaceholder: '',
  disabled: false,
})

const emit = defineEmits<{
  'update:modelValue': [refs: string[]]
  inspect: [option: PlanOption]
}>()

const { t } = useAppLocale()
const query = ref('')

const filtered = computed(() => {
  const needle = query.value.trim().toLowerCase()
  if (!needle) return props.options
  return props.options.filter((option) => option.name.toLowerCase().includes(needle))
})

const atMax = computed(() => props.multiple && props.max != null && props.modelValue.length >= props.max)

function isSelected(ref: string): boolean {
  return props.modelValue.includes(ref)
}

function isDisabled(option: PlanOption): boolean {
  if (props.disabled) return true
  if (option.available === false) return true
  return atMax.value && !isSelected(option.ref)
}

function unavailableReason(option: PlanOption): string {
  const first = option.unavailable_reasons?.[0]
  return first ? formatWorkbenchIssue(t, first) : t('workbenchPicker.unavailable')
}

function choose(option: PlanOption): void {
  if (isDisabled(option)) return
  const current = props.multiple ? props.modelValue : (props.modelValue[0] ?? undefined)
  const result = nextSelection(props.multiple ? 'multi' : 'single', current, option.ref, {
    allowClear: props.allowClear,
    max: props.multiple ? props.max ?? null : null,
  })
  if (!result.changed || result.blocked) return
  const next = Array.isArray(result.value)
    ? result.value
    : typeof result.value === 'string'
      ? [result.value]
      : []
  emit('update:modelValue', next)
}

function placeholder(): string {
  return props.searchPlaceholder || t('workbenchPicker.searchPlaceholder')
}
</script>

<template>
  <div data-testid="option-picker" :data-multiple="multiple ? 'true' : 'false'" class="space-y-2">
    <DfInput
      v-if="searchable"
      v-model="query"
      data-testid="option-search"
      :placeholder="placeholder()"
      :aria-label="placeholder()"
    />

    <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
      <span data-testid="option-selected-count">{{ t('workbenchPicker.selectedCount', { count: modelValue.length, max: max ?? '—' }) }}</span>
      <span v-if="atMax" data-testid="option-at-max">{{ t('workbenchPicker.atMax', { max: max ?? 0 }) }}</span>
    </div>

    <p v-if="filtered.length === 0" data-testid="option-no-results" class="text-xs text-[var(--text-muted)]">{{ t('workbenchPicker.noResults') }}</p>

    <ul v-else class="space-y-1.5">
      <li
        v-for="option in filtered"
        :key="option.ref"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-1.5"
      >
        <div class="flex items-start gap-1.5">
          <button
            type="button"
            :role="multiple ? 'checkbox' : 'radio'"
            :aria-checked="isSelected(option.ref) ? 'true' : 'false'"
            :aria-disabled="isDisabled(option) ? 'true' : undefined"
            :disabled="isDisabled(option)"
            :data-testid="`option-${option.ref}`"
            class="min-w-0 flex-1 rounded-lg px-2 py-1 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)] disabled:cursor-not-allowed disabled:opacity-50"
            :class="isSelected(option.ref) ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--bg-hover)]'"
            @click="choose(option)"
          >
            <span class="flex flex-wrap items-center gap-1.5">
              <span class="text-xs font-medium text-[var(--text-primary)]">{{ option.name }}</span>
              <span v-if="recommended.includes(option.ref)" data-testid="option-recommended" class="rounded-md border border-[var(--accent-border)] px-1.5 py-0.5 text-[10.5px] text-[var(--accent-strong)]">{{ t('workbenchPicker.recommended') }}</span>
              <span v-if="defaults.includes(option.ref)" data-testid="option-default" class="rounded-md border border-[var(--border-subtle)] px-1.5 py-0.5 text-[10.5px] text-[var(--text-muted)]">{{ t('workbenchPicker.default') }}</span>
              <span v-if="option.automation_level" data-testid="option-automation" class="rounded-md border border-[var(--border-subtle)] px-1.5 py-0.5 text-[10.5px] text-[var(--text-muted)]">{{ t(`workbenchAutomation.${option.automation_level}`) }}</span>
            </span>
            <span v-if="option.available === false" data-testid="option-unavailable" class="mt-1 block text-[11px] text-[var(--text-muted)]">{{ unavailableReason(option) }}</span>
            <slot name="option-meta" :option="option" />
          </button>
          <DfButton
            variant="ghost"
            size="xs"
            :data-testid="`option-inspect-${option.ref}`"
            @click="emit('inspect', option)"
          >
            {{ t('workbenchPicker.inspect') }}
          </DfButton>
        </div>
      </li>
    </ul>
  </div>
</template>
