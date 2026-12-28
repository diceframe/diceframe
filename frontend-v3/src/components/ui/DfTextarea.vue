<script setup lang="ts">
import { cn } from '@/lib/cn'

const model = defineModel<string>({ default: '' })

defineProps<{
  placeholder?: string
  disabled?: boolean
  readonly?: boolean
  rows?: number | string
  class?: string
}>()
</script>

<template>
  <textarea
    v-model="model"
    :rows="rows"
    :placeholder="placeholder"
    :disabled="disabled"
    :readonly="readonly"
    :class="cn(
      'w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/90 px-3.5 py-2.5 text-[16px] sm:text-[14px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none transition-colors focus:border-[var(--accent-border)] focus:ring-2 focus:ring-[var(--accent-soft)] disabled:opacity-50',
      $props.class,
    )"
  />
</template>
