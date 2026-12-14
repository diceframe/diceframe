<script setup lang="ts">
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
  <button
    type="button"
    role="switch"
    :aria-checked="modelValue"
    :aria-label="label || undefined"
    :disabled="disabled"
    class="relative inline-flex h-[22px] w-[38px] shrink-0 cursor-pointer items-center rounded-full border transition-colors disabled:opacity-45 disabled:cursor-not-allowed"
    :class="modelValue
      ? 'bg-[var(--accent)] border-[var(--accent)]'
      : 'bg-[var(--bg-surface-3)] border-[var(--border-default)]'"
    @click="emit('update:modelValue', !modelValue)"
  >
    <span
      class="pointer-events-none block h-4 w-4 rounded-full bg-white shadow-xs transition-transform"
      :class="modelValue ? 'translate-x-[18px]' : 'translate-x-[2px]'"
    />
  </button>
</template>
