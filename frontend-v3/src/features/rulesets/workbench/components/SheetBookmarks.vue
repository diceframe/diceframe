<script setup lang="ts">
import type { ComponentPublicInstance } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import type { BookmarkItem } from '../sheetPages'
import type { WorkbenchPage } from '../uiState'

const props = defineProps<{
  items: BookmarkItem[]
  modelValue: WorkbenchPage
  compact?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [page: WorkbenchPage]
}>()

const { t } = useAppLocale()

const buttons: Array<HTMLButtonElement | null> = []

function setButtonRef(el: Element | ComponentPublicInstance | null, index: number): void {
  buttons[index] = el instanceof HTMLButtonElement ? el : null
}

function select(page: WorkbenchPage): void {
  if (page !== props.modelValue) emit('update:modelValue', page)
}

function onKeydown(event: KeyboardEvent, index: number): void {
  const last = props.items.length - 1
  let target: number
  if (event.key === 'ArrowRight') target = Math.min(last, index + 1)
  else if (event.key === 'ArrowLeft') target = Math.max(0, index - 1)
  else if (event.key === 'Home') target = 0
  else if (event.key === 'End') target = last
  else return
  event.preventDefault()
  const item = props.items[target]
  if (!item) return
  buttons[target]?.focus()
  select(item.page)
}
</script>

<template>
  <div
    role="tablist"
    aria-orientation="horizontal"
    :class="compact ? 'flex flex-nowrap items-center gap-1 overflow-x-auto pb-1' : 'flex flex-wrap items-center gap-1'"
  >
    <button
      v-for="(item, index) in items"
      :key="item.page"
      :ref="(el) => setButtonRef(el, index)"
      type="button"
      role="tab"
      :aria-selected="item.page === modelValue ? 'true' : 'false'"
      :tabindex="item.page === modelValue ? 0 : -1"
      :data-testid="`sheet-bookmark-${item.page}`"
      :data-empty="item.empty ? 'true' : 'false'"
      :data-active="item.page === modelValue ? 'true' : 'false'"
      class="inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)]"
      :class="item.page === modelValue
        ? 'border-[var(--accent-border)] bg-[var(--bg-active)] text-[var(--accent-strong)]'
        : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
      @click="select(item.page)"
      @keydown="onKeydown($event, index)"
    >
      <span class="font-semibold">{{ t(item.labelKey) }}</span>
      <span data-testid="sheet-bookmark-count" class="font-mono text-[11px] text-[var(--text-muted)]">{{ item.filled }}/{{ item.total }}</span>
      <span v-if="item.empty" data-testid="sheet-bookmark-empty" class="text-[11px] text-[var(--text-muted)]">{{ t('workbenchSheet.bookmarkEmpty') }}</span>
      <span v-if="item.issueCount > 0" data-testid="sheet-bookmark-issue" class="text-[11px] text-[var(--accent-strong)]">{{ t('workbenchSheet.bookmarkIssue', { count: item.issueCount }) }}</span>
      <span v-if="item.newCount > 0" data-testid="sheet-bookmark-new" class="text-[11px] text-[var(--accent-strong)]">{{ t('workbenchSheet.bookmarkNew', { count: item.newCount }) }}</span>
    </button>
  </div>
</template>
