<script setup lang="ts">
import { SwitchRoot, SwitchThumb } from 'reka-ui'

withDefaults(defineProps<{
  modelValue: boolean
  disabled?: boolean
  label?: string
}>(), {
  disabled: false,
  label: '',
})

const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
</script>

<template>
  <SwitchRoot
    :model-value="modelValue"
    :disabled="disabled"
    :aria-label="label || undefined"
    class="relative inline-flex h-[22px] w-[38px] shrink-0 cursor-pointer items-center rounded-full border transition-colors outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)] disabled:opacity-45 disabled:cursor-not-allowed"
    :class="modelValue
      ? 'bg-[var(--accent)] border-[var(--accent)]'
      : 'bg-[var(--bg-surface-3)] border-[var(--border-default)]'"
    @update:model-value="emit('update:modelValue', Boolean($event))"
  >
    <SwitchThumb
      class="pointer-events-none block h-4 w-4 rounded-full bg-white shadow-xs transition-transform"
      :class="modelValue ? 'translate-x-[18px]' : 'translate-x-[2px]'"
    />
  </SwitchRoot>
</template>
