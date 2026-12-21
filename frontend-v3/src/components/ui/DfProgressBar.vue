<script setup lang="ts">
withDefaults(defineProps<{
  label?: string
  percent?: number
}>(), {
  label: '',
  percent: undefined,
})
</script>

<template>
  <div
    class="h-1.5 rounded-full bg-[var(--bg-surface-2)] overflow-hidden"
    role="progressbar"
    :aria-label="label"
    :aria-valuenow="percent"
    aria-valuemin="0"
    aria-valuemax="100"
  >
    <div
      v-if="typeof percent === 'number'"
      class="h-full rounded-full bg-[var(--accent)] transition-all duration-300"
      :style="{ width: `${Math.max(0, Math.min(100, percent))}%` }"
    />
    <div v-else class="h-full w-1/2 rounded-full bg-[var(--accent)] animate-pulse" />
  </div>
</template>
