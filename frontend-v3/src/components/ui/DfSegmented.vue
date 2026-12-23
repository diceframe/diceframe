<script setup lang="ts">
import { ref, type Component } from 'vue'
import { cn } from '@/lib/cn'

export interface DfSegmentedOption {
  id: string
  label: string
  disabled?: boolean
  icon?: Component
}

const model = defineModel<string>({ required: true })

const props = withDefaults(defineProps<{
  options: DfSegmentedOption[]
  size?: 'sm' | 'md'
  ariaLabel?: string
  class?: string
}>(), {
  size: 'md',
})

const groupRef = ref<HTMLElement | null>(null)

function select(option: DfSegmentedOption) {
  if (option.disabled || model.value === option.id) return
  model.value = option.id
}

const NAV_KEYS = new Set(['ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp', 'Home', 'End'])

function onKeydown(event: KeyboardEvent) {
  if (!NAV_KEYS.has(event.key)) return
  const root = groupRef.value
  const currentTarget = event.currentTarget as HTMLButtonElement | null
  if (!root || !currentTarget) return

  const buttons = Array.from(
    root.querySelectorAll<HTMLButtonElement>('button[data-df-segmented-option]:not(:disabled)'),
  )
  const current = buttons.indexOf(currentTarget)
  if (current === -1) return

  event.preventDefault()
  let next: number
  if (event.key === 'Home') next = 0
  else if (event.key === 'End') next = buttons.length - 1
  else if (event.key === 'ArrowRight' || event.key === 'ArrowDown') next = (current + 1) % buttons.length
  else next = (current - 1 + buttons.length) % buttons.length

  const target = buttons[next]
  if (!target) return
  const option = props.options.find(item => item.id === target.dataset.dfSegmentedOption)
  if (!option || option.disabled) return

  target.focus()
  if (model.value !== option.id) model.value = option.id
}
</script>

<template>
  <div
    ref="groupRef"
    role="group"
    :aria-label="ariaLabel || undefined"
    :class="cn('inline-flex flex-wrap items-center gap-1', $props.class)"
  >
    <button
      v-for="option in options"
      :key="option.id"
      type="button"
      :disabled="option.disabled"
      :aria-pressed="model === option.id"
      :data-df-segmented-option="option.id"
      class="inline-flex select-none items-center justify-center gap-1.5 rounded-lg border font-semibold transition-colors cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)] disabled:opacity-45 disabled:cursor-not-allowed"
      :class="[
        size === 'sm' ? 'h-7 px-2.5 text-[11.5px]' : 'h-8 px-3 text-xs',
        model === option.id
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]',
      ]"
      @click="select(option)"
      @keydown="onKeydown"
    >
      <component
        :is="option.icon"
        v-if="option.icon"
        class="h-3.5 w-3.5 shrink-0"
        aria-hidden="true"
      />
      <span class="truncate">{{ option.label }}</span>
    </button>
  </div>
</template>
