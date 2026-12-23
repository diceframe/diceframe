<script setup lang="ts">
import { computed } from 'vue'
import { cn } from '@/lib/cn'

export type DfBadgeVariant = 'neutral' | 'info' | 'success' | 'warning' | 'danger' | 'accent'

const props = withDefaults(defineProps<{
  variant?: DfBadgeVariant
  size?: 'sm' | 'md'
  dot?: boolean
  class?: string
}>(), {
  variant: 'neutral',
  size: 'sm',
  dot: false,
})

const variantClass = computed(() => {
  switch (props.variant) {
    case 'info':
      return 'border-[color-mix(in_srgb,var(--info)_32%,transparent)] bg-[var(--info-soft)] text-[var(--info)]'
    case 'success':
      return 'border-[color-mix(in_srgb,var(--success)_32%,transparent)] bg-[var(--success-soft)] text-[var(--success)]'
    case 'warning':
      return 'border-[color-mix(in_srgb,var(--warning)_34%,transparent)] bg-[var(--warning-soft)] text-[var(--warning)]'
    case 'danger':
      return 'border-[color-mix(in_srgb,var(--danger)_34%,transparent)] bg-[var(--danger-soft)] text-[var(--danger)]'
    case 'accent':
      return 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
    default:
      return 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'
  }
})

const classes = computed(() => cn(
  'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border font-medium leading-none',
  props.size === 'sm' ? 'h-5 px-2 text-[11.5px]' : 'h-6 px-2.5 text-xs',
  variantClass.value,
  props.class,
))
</script>

<template>
  <span :class="classes">
    <span v-if="dot" class="h-1.5 w-1.5 shrink-0 rounded-full bg-current" aria-hidden="true" />
    <slot />
  </span>
</template>
