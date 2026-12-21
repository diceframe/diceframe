<script setup lang="ts">
import OptionPicker from './OptionPicker.vue'
import type { PlanOption } from '../types.gen'

withDefaults(defineProps<{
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
  showMeta?: boolean
}>(), {
  max: null,
  allowClear: false,
  searchable: true,
  recommended: () => [],
  defaults: () => [],
  searchPlaceholder: '',
  disabled: false,
  showMeta: true,
})

const emit = defineEmits<{
  'update:modelValue': [refs: string[]]
  inspect: [option: PlanOption]
}>()

const SUMMARY_LIMIT = 140

function excerpt(description: string | null | undefined): string {
  const text = (description ?? '').trim()
  if (!text) return ''
  const firstParagraph = (text.split(/\n\s*\n/)[0] ?? '').trim()
  if (firstParagraph.length <= SUMMARY_LIMIT) return firstParagraph
  return `${firstParagraph.slice(0, SUMMARY_LIMIT)}…`
}
</script>

<template>
  <OptionPicker
    :options="options"
    :model-value="modelValue"
    :multiple="multiple"
    :max="max"
    :allow-clear="allowClear"
    :searchable="searchable"
    :recommended="recommended"
    :defaults="defaults"
    :search-placeholder="searchPlaceholder"
    :disabled="disabled"
    @update:model-value="(refs) => emit('update:modelValue', refs)"
    @inspect="(option) => emit('inspect', option)"
  >
    <template v-if="showMeta" #option-meta="{ option }">
      <span v-if="excerpt(option.description)" data-testid="spell-summary" class="mt-1 block text-[11px] text-[var(--text-muted)]">
        {{ excerpt(option.description) }}
      </span>
    </template>
  </OptionPicker>
</template>
