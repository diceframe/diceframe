<script setup lang="ts">
import { computed } from 'vue'
import { Loader2 } from 'lucide-vue-next'
import { cn } from '@/lib/cn'

const props = withDefaults(defineProps<{
  variant?: 'default' | 'primary' | 'accent-soft' | 'ghost' | 'danger' | 'outline'
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'icon'
  loading?: boolean
  disabled?: boolean
  type?: 'button' | 'submit' | 'reset'
  class?: string
}>(), {
  variant: 'default',
  size: 'md',
  loading: false,
  disabled: false,
  type: 'button',
})

const classes = computed(() => cn(
  'inline-flex items-center justify-center gap-2 font-medium transition-all select-none cursor-pointer disabled:opacity-45 disabled:pointer-events-none whitespace-nowrap border',
  props.size === 'xs' && 'h-8 px-3 rounded-lg text-[12.5px]',
  props.size === 'sm' && 'h-9 px-3.5 rounded-xl text-[13.5px]',
  props.size === 'md' && 'h-10 px-4 rounded-xl text-[14px]',
  props.size === 'lg' && 'h-11 px-5 rounded-xl text-[15px]',
  props.size === 'icon' && 'h-9 w-9 rounded-xl p-0',
  props.variant === 'primary' && 'df-btn-luxury-primary font-semibold hover:brightness-110 border-transparent',
  props.variant === 'accent-soft' && 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold border-[var(--accent-border)] shadow-[inset_0_1px_0_rgba(255,255,255,0.12)] hover:brightness-115',
  props.variant === 'default' && 'bg-[var(--bg-surface-2)] text-[var(--text-primary)] border-[var(--border-subtle)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-surface-3)]',
  props.variant === 'outline' && 'bg-[var(--glass-bg)] text-[var(--text-secondary)] border-[var(--border-default)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] hover:bg-[var(--bg-hover)]',
  props.variant === 'ghost' && 'bg-transparent text-[var(--text-secondary)] border-transparent hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]',
  props.variant === 'danger' && 'bg-[var(--danger-soft)] text-[var(--danger)] border-[color-mix(in_srgb,var(--danger)_34%,transparent)] hover:bg-[color-mix(in_srgb,var(--danger)_22%,transparent)]',
  props.class,
))
</script>

<template>
  <button
    :type="type"
    :disabled="disabled || loading"
    :aria-busy="loading ? 'true' : undefined"
    :class="classes"
  >
    <Loader2 v-if="loading" class="h-4 w-4 animate-spin shrink-0" aria-hidden="true" />
    <slot />
  </button>
</template>
