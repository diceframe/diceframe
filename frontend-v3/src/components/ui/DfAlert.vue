<script setup lang="ts">
import { computed, useId, type Component } from 'vue'
import { AlertTriangle, CheckCircle2, Info, XCircle } from 'lucide-vue-next'
import { cn } from '@/lib/cn'

export type DfAlertVariant = 'info' | 'success' | 'warning' | 'danger'

interface AlertVariantStyle {
  icon: Component
  container: string
  title: string
  iconClass: string
}

const VARIANTS: Record<DfAlertVariant, AlertVariantStyle> = {
  info: {
    icon: Info,
    container: 'border-[color-mix(in_srgb,var(--info)_35%,transparent)] bg-[var(--info-soft)]',
    title: 'text-[var(--info)]',
    iconClass: 'text-[var(--info)]',
  },
  success: {
    icon: CheckCircle2,
    container: 'border-[color-mix(in_srgb,var(--success)_35%,transparent)] bg-[var(--success-soft)]',
    title: 'text-[var(--success)]',
    iconClass: 'text-[var(--success)]',
  },
  warning: {
    icon: AlertTriangle,
    container: 'border-[color-mix(in_srgb,var(--warning)_38%,transparent)] bg-[var(--warning-soft)]',
    title: 'text-[var(--warning)]',
    iconClass: 'text-[var(--warning)]',
  },
  danger: {
    icon: XCircle,
    container: 'border-[color-mix(in_srgb,var(--danger)_38%,transparent)] bg-[var(--danger-soft)]',
    title: 'text-[var(--danger)]',
    iconClass: 'text-[var(--danger)]',
  },
}

const props = withDefaults(defineProps<{
  title?: string
  variant?: DfAlertVariant
  role?: 'alert' | 'status' | 'note'
  class?: string
}>(), {
  title: '',
  variant: 'info',
})

const titleId = useId()

// Danger / warning defaults to assertive live announcements; info / success stay polite.
const resolvedRole = computed(() => props.role
  ?? (props.variant === 'danger' || props.variant === 'warning' ? 'alert' : 'status'))

const style = computed(() => VARIANTS[props.variant])
</script>

<template>
  <div
    :role="resolvedRole"
    :aria-labelledby="title ? titleId : undefined"
    :class="cn(
      'flex items-start gap-2.5 rounded-xl border px-3.5 py-3 text-[13px]',
      style.container,
      $props.class,
    )"
  >
    <component
      :is="style.icon"
      class="h-4 w-4 shrink-0 mt-0.5"
      :class="style.iconClass"
      aria-hidden="true"
    />
    <div class="min-w-0 flex-1 space-y-1">
      <p
        v-if="title"
        :id="titleId"
        class="text-[13.5px] font-semibold leading-snug"
        :class="style.title"
      >
        {{ title }}
      </p>
      <div v-if="$slots.default" class="leading-relaxed text-[var(--text-secondary)]">
        <slot />
      </div>
    </div>
    <div v-if="$slots.action" class="flex shrink-0 flex-wrap items-center gap-2">
      <slot name="action" />
    </div>
  </div>
</template>
