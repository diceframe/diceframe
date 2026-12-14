<script setup lang="ts">
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { ExternalLink } from 'lucide-vue-next'

defineProps<{
  to: RouteLocationRaw
  actionLabel: string
}>()
</script>

<template>
  <div class="flex items-center justify-between gap-2">
    <div class="text-xs font-semibold text-[var(--text-secondary)] inline-flex items-center gap-1.5 min-w-0">
      <slot />
    </div>
    <RouterLink
      :to="to"
      class="inline-flex items-center gap-1 h-6 px-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--accent-strong)] hover:border-[var(--accent-border)] hover:bg-[var(--accent-soft)]/50 transition-colors shrink-0"
    >
      <span>{{ actionLabel }}</span>
      <ExternalLink class="h-3 w-3 shrink-0" />
    </RouterLink>
  </div>
</template>
