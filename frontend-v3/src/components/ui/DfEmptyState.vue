<script setup lang="ts">
import type { Component } from 'vue'
import { cn } from '@/lib/cn'

defineProps<{
  icon?: Component
  title: string
  description?: string
  class?: string
}>()
</script>

<template>
  <div
    :class="cn(
      'flex flex-col items-center justify-center gap-3.5 rounded-2xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 px-6 py-10 text-center',
      $props.class,
    )"
  >
    <div
      v-if="icon"
      class="grid h-11 w-11 shrink-0 place-items-center rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]"
      aria-hidden="true"
    >
      <component :is="icon" class="h-5 w-5" />
    </div>

    <div class="max-w-md space-y-1.5">
      <p class="text-[15px] font-semibold leading-snug text-[var(--text-primary)]">{{ title }}</p>
      <p v-if="description" class="text-[13px] leading-relaxed text-[var(--text-secondary)]">
        {{ description }}
      </p>
    </div>

    <div v-if="$slots.default" class="max-w-md text-[13px] leading-relaxed text-[var(--text-secondary)]">
      <slot />
    </div>

    <div v-if="$slots.action" class="flex flex-wrap items-center justify-center gap-2 pt-1">
      <slot name="action" />
    </div>
  </div>
</template>
