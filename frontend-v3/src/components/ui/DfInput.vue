<script setup lang="ts">
import { cn } from '@/lib/cn'

const [model, modifiers] = defineModel<string | number>({
  default: '',
  set(value) {
    if (modifiers?.number && typeof value === 'string' && value.trim() !== '') {
      const parsed = Number(value)
      return Number.isFinite(parsed) ? parsed : value
    }
    return value
  },
})

defineProps<{
  type?: string
  placeholder?: string
  disabled?: boolean
  readonly?: boolean
  class?: string
}>()
</script>

<template>
  <input
    v-model="model"
    :type="type || 'text'"
    :placeholder="placeholder"
    :disabled="disabled"
    :readonly="readonly"
    :class="cn(
      'h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/90 px-3.5 text-[16px] sm:text-[14px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none transition-colors focus:border-[var(--accent-border)] focus:ring-2 focus:ring-[var(--accent-soft)] disabled:opacity-50',
      $props.class,
    )"
  />
</template>
