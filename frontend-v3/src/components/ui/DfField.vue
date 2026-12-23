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

// Preferred usage: destructure the default-slot props on the slotted control so the
// label, hint/error ids and ARIA state stay wired to a real id even without `forId`:
//   <DfField label="Email" required hint="..." error="...">
//     <template #default="{ id, hintId, errorId, invalid, required }">
//       <DfInput :id="id" :aria-describedby="invalid ? errorId : hintId"
//         :aria-invalid="invalid || undefined" :aria-required="required || undefined" />
//     </template>
//   </DfField>
// The label `for` always targets `forId || generated id`; `data-df-field-*` keeps the
// ids discoverable for consumers that do not bind the slot props.
const fieldId = computed(() => props.forId || uid)
const hintId = computed(() => `${fieldId.value}-hint`)
const errorId = computed(() => `${fieldId.value}-error`)
const invalid = computed(() => Boolean(props.error))
</script>

<template>
  <div
    :class="cn('space-y-1.5', $props.class)"
    :data-df-field-id="fieldId"
    :data-df-field-hint-id="hintId"
    :data-df-field-error-id="errorId"
    :data-df-field-invalid="invalid ? 'true' : undefined"
    :data-df-field-required="required ? 'true' : undefined"
  >
    <label
      v-if="label"
      :for="fieldId"
      class="flex items-center gap-1 text-[13px] font-medium text-[var(--text-secondary)]"
    >
      <span>{{ label }}</span>
      <span v-if="required" class="text-[var(--danger)]" aria-hidden="true">*</span>
    </label>

    <slot
      :id="fieldId"
      :hint-id="hintId"
      :error-id="errorId"
      :invalid="invalid"
      :required="required"
    />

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
