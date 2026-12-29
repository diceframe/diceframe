<script setup lang="ts">
import type { Component } from 'vue'
import { TabsList, TabsRoot, TabsTrigger } from 'reka-ui'
import { cn } from '@/lib/cn'

export interface DfTabItem {
  id: string
  label: string
  icon?: Component
  count?: number
  disabled?: boolean
}

const model = defineModel<string>({ required: true })

withDefaults(defineProps<{
  items: DfTabItem[]
  size?: 'xs' | 'sm'
  class?: string
}>(), {
  size: 'sm',
})
</script>

<template>
  <TabsRoot v-model="model" class="max-w-full">
    <TabsList
      :class="cn(
        'inline-flex max-w-full overflow-x-auto df-no-scrollbar sm:flex-wrap items-center gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/80 p-1',
        $props.class,
      )"
    >
      <TabsTrigger
        v-for="item in items"
        :key="item.id"
        :value="item.id"
        :disabled="item.disabled"
        class="inline-flex shrink-0 whitespace-nowrap items-center justify-center gap-1.5 rounded-lg font-semibold transition-colors cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)] disabled:opacity-45 disabled:cursor-not-allowed data-[state=active]:bg-[var(--bg-active)] data-[state=active]:text-[var(--accent-strong)] data-[state=active]:border data-[state=active]:border-[var(--accent-border)]/70 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
        :class="size === 'xs' ? 'h-8 sm:h-7 px-2.5 text-[11.5px]' : 'h-9 sm:h-8 px-3 text-xs'"
      >
        <component :is="item.icon" v-if="item.icon" class="h-3.5 w-3.5 shrink-0" />
        <span class="truncate">{{ item.label }}</span>
        <span v-if="item.count !== undefined" class="font-mono text-[10.5px] opacity-80">({{ item.count }})</span>
      </TabsTrigger>
    </TabsList>
  </TabsRoot>
</template>
