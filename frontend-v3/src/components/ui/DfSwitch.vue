<script setup lang="ts">
import { SwitchRoot, SwitchThumb } from 'reka-ui'

const model = defineModel<boolean>({ required: true })

withDefaults(defineProps<{
  disabled?: boolean
  label?: string
}>(), {
  disabled: false,
  label: '',
})
</script>

<template>
  <SwitchRoot
    v-model="model"
    :disabled="disabled"
    :aria-label="label || undefined"
    class="relative inline-flex h-[22px] w-[38px] shrink-0 cursor-pointer items-center rounded-full border transition-colors outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)] disabled:opacity-45 disabled:cursor-not-allowed"
    :class="model
      ? 'bg-[var(--accent)] border-[var(--accent)]'
      : 'bg-[var(--bg-surface-3)] border-[var(--border-default)]'"
  >
    <SwitchThumb
      class="pointer-events-none block h-4 w-4 rounded-full bg-white shadow-xs transition-transform"
      :class="model ? 'translate-x-[18px]' : 'translate-x-[2px]'"
    />
  </SwitchRoot>
</template>
