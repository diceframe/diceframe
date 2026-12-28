<script setup lang="ts">
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { cn } from '@/lib/cn'

const open = defineModel<boolean>('open', { default: false })

withDefaults(defineProps<{
  side?: 'top' | 'right' | 'bottom' | 'left'
  align?: 'start' | 'center' | 'end'
  sideOffset?: number
  width?: string
  contentClass?: string
}>(), {
  side: 'bottom',
  align: 'end',
  sideOffset: 6,
  width: '',
  contentClass: '',
})
</script>

<template>
  <PopoverRoot v-model:open="open">
    <PopoverTrigger as-child>
      <slot name="trigger" />
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        :side="side"
        :align="align"
        :side-offset="sideOffset"
        :collision-padding="8"
        :class="cn(
          'z-[var(--z-popover)] rounded-xl border border-[var(--border-default)] bg-[var(--bg-popover,var(--bg-surface-1))] backdrop-blur-2xl p-1.5 shadow-[0_20px_50px_rgba(0,0,0,0.52)] outline-none max-w-[calc(100vw-16px)] max-h-[min(70dvh,var(--reka-popover-content-available-height))] overflow-y-auto',
          width,
          contentClass,
        )"
      >
        <slot />
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
