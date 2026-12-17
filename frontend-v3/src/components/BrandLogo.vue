<script setup lang="ts">
withDefaults(defineProps<{
  size?: number
  withText?: boolean
  subtitle?: string
}>(), {
  size: 30,
  withText: true,
  subtitle: '',
})
</script>

<template>
  <span class="inline-flex items-center gap-2.5 select-none">
    <svg
      class="shrink-0"
      viewBox="0 0 48 48"
      :width="size"
      :height="size"
      aria-hidden="true"
    >
      <rect
        x="6"
        y="6"
        width="36"
        height="36"
        rx="6"
        fill="var(--accent-soft)"
        stroke="var(--accent)"
        stroke-width="2"
      />
      <path
        d="M6 13V6H13M35 6H42V13M42 35V42H35M13 42H6V35"
        fill="none"
        stroke="var(--accent-strong)"
        stroke-width="2.5"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
      <rect
        x="15"
        y="15"
        width="18"
        height="18"
        rx="3.5"
        fill="var(--bg-surface-1)"
        stroke="var(--accent-strong)"
        stroke-width="1.8"
      />
      <circle cx="20" cy="20" r="1.7" fill="var(--accent-strong)" />
      <circle cx="28" cy="20" r="1.7" fill="var(--accent-strong)" />
      <circle cx="24" cy="24" r="1.7" fill="var(--accent-strong)" />
      <circle cx="20" cy="28" r="1.7" fill="var(--accent-strong)" />
      <circle cx="28" cy="28" r="1.7" fill="var(--accent-strong)" />
    </svg>
    <span v-if="withText" class="grid leading-tight">
      <strong class="text-[15px] font-bold tracking-tight text-[var(--text-primary)]">DiceFrame</strong>
      <small v-if="subtitle" class="text-[11px] font-medium text-[var(--text-muted)]">{{ subtitle }}</small>
    </span>
  </span>
</template>
