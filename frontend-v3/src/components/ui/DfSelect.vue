<script setup lang="ts">
import { computed } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import { cn } from '@/lib/cn'

defineOptions({ inheritAttrs: false })

export interface DfSelectOption {
  value: string | number
  label: string
  disabled?: boolean
}

const model = defineModel<string | number>({ default: '' })

const props = withDefaults(defineProps<{
  size?: 'xs' | 'sm' | 'md'
  disabled?: boolean
  ariaLabel?: string
  options?: DfSelectOption[]
  class?: string
}>(), {
  size: 'sm',
  disabled: false,
})

const LAYOUT_CLASS_PATTERN = /^(?:[\w-]+:)*(?:w-|min-w-|max-w-|basis-|flex-(?:1|auto|initial|none)$|grow$|shrink$)/
const layoutClass = computed(() => {
  const tokens = String(props.class || '').split(/\s+/).filter(Boolean)
  return tokens.filter(token => LAYOUT_CLASS_PATTERN.test(token)).join(' ')
})

const wrapperClass = computed(() => cn(
  'relative inline-flex items-center',
  layoutClass.value || 'w-full',
))

const selectClass = computed(() => cn(
  'df-select-native w-full appearance-none [-webkit-appearance:none] border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/90 text-[var(--text-primary)] outline-none transition-colors focus:border-[var(--accent-border)] focus:ring-2 focus:ring-[var(--accent-soft)] disabled:opacity-50 cursor-pointer py-0 pr-8 leading-normal',
  props.size === 'xs' && 'h-8 pl-2.5 rounded-lg text-[16px] sm:text-xs',
  props.size === 'sm' && 'h-9 pl-3 rounded-xl text-[16px] sm:text-[13px]',
  props.size === 'md' && 'h-10 pl-3.5 rounded-xl text-[16px] sm:text-[14px]',
  props.class,
))
</script>

<template>
  <div :class="wrapperClass">
    <select v-bind="$attrs" v-model="model" :disabled="disabled" :aria-label="ariaLabel" :class="selectClass">
      <template v-if="options && options.length">
        <option
          v-for="opt in options"
          :key="String(opt.value)"
          :value="opt.value"
          :disabled="opt.disabled"
        >
          {{ opt.label }}
        </option>
      </template>
      <slot v-else />
    </select>
    <ChevronDown class="pointer-events-none absolute right-2.5 h-3.5 w-3.5 text-[var(--text-muted)]" />
  </div>
</template>

<style scoped>
.df-select-native {
  appearance: none;
  -webkit-appearance: none;
  -moz-appearance: none;
  background-image: none;
  white-space: nowrap;
}
.df-select-native::picker-icon {
  display: none;
}
.df-select-native::-ms-expand {
  display: none;
}
</style>
