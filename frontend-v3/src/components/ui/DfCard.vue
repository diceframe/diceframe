<script setup lang="ts">
import { cn } from '@/lib/cn'

withDefaults(defineProps<{
  interactive?: boolean
  padded?: boolean
  class?: string
}>(), {
  interactive: false,
  padded: true,
})
</script>

<template>
  <section
    :class="cn(
      'df-glass-panel rounded-2xl',
      padded && 'p-5 md:p-6',
      interactive && 'transition-all hover:border-[var(--accent-border)] hover:-translate-y-0.5 cursor-pointer',
      $props.class,
    )"
  >
    <slot />
  </section>
</template>
