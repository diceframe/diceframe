<script setup lang="ts">
import { computed, useId } from 'vue'
import { cn } from '@/lib/cn'

const props = withDefaults(defineProps<{
  label?: string
  forId?: string
  hint?: string
  error?: string
  required?: boolean
  class?: string
}>(), {
  label: '',
  forId: '',
  hint: '',
  error: '',
  required: false,
})

const uid = useId()

// Usage: pass the same `forId` to DfField and `id` to the slotted control.
// Deterministic ids let the control set aria-describedby / aria-invalid itself:
//   hintId  = `${forId}-hint`
//   errorId = `${forId}-error`
// Without `forId` a unique fallback id is generated (exposed via data attributes on the root).
const hintId = computed(() => `${props.forId || uid}-hint`)
const errorId = computed(() => `${props.forId || uid}-error`)
</script>

<template>
  <div
    :class="cn('space-y-1.5', $props.class)"
    :data-df-field-hint-id="hintId"
    :data-df-field-error-id="errorId"
  >
    <label
      v-if="label"
      :for="forId || undefined"
      class="flex items-center gap-1 text-[13px] font-medium text-[var(--text-secondary)]"
    >
      <span>{{ label }}</span>
      <span v-if="required" class="text-[var(--danger)]" aria-hidden="true">*</span>
    </label>

    <slot />

    <p
      v-if="error"
      :id="errorId"
      class="text-[12.5px] leading-relaxed text-[var(--danger)]"
      role="alert"
    >
      {{ error }}
    </p>
    <p
      v-else-if="hint"
      :id="hintId"
      class="text-[12.5px] leading-relaxed text-[var(--text-muted)]"
    >
      {{ hint }}
    </p>
  </div>
</template>
