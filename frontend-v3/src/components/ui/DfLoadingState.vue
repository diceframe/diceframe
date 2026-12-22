<script setup lang="ts">
import { computed } from 'vue'
import { AlertTriangle, Clock, RefreshCw } from 'lucide-vue-next'
import DfButton from './DfButton.vue'
import { useDeferredLoading } from '@/composables/useDeferredLoading'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  loading: boolean
  loaded: boolean
  error?: string
  variant?: 'cards' | 'list' | 'split' | 'play' | 'form'
  count?: number
  delayMs?: number
  slowMs?: number
  minHeight?: string
}>(), {
  error: '',
  variant: 'cards',
  count: 6,
  delayMs: 150,
  slowMs: 4000,
  minHeight: 'min-h-[260px]',
})

const emit = defineEmits<{
  retry: []
}>()

const { t } = useAppLocale()
const pendingInitial = computed(() => !props.loaded && props.loading)
const showError = computed(() => !props.loaded && !props.loading && Boolean(props.error))
const { showSkeleton, isSlow } = useDeferredLoading(pendingInitial, {
  delayMs: props.delayMs,
  slowMs: props.slowMs,
})
const items = computed(() => Array.from({ length: Math.max(1, props.count) }, (_, i) => i))
</script>

<template>
  <!-- Initial load failed: calm recovery card with retry -->
  <div
    v-if="showError"
    class="rounded-2xl border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--bg-surface-1)]/90 p-6 sm:p-8 flex flex-col items-center justify-center text-center gap-3.5"
    :class="minHeight"
  >
    <div class="h-11 w-11 rounded-2xl bg-[var(--danger-soft)] text-[var(--danger)] grid place-items-center">
      <AlertTriangle class="h-5 w-5" />
    </div>
    <div class="space-y-1 max-w-md">
      <p class="text-sm font-semibold text-[var(--text-primary)]">{{ t('loadingFailedTitle') }}</p>
      <p class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ error }}</p>
    </div>
    <div class="flex flex-wrap items-center justify-center gap-2 pt-1">
      <DfButton size="sm" variant="primary" @click="emit('retry')">
        <RefreshCw class="h-3.5 w-3.5" />
        <span>{{ t('loadingRetryNow') }}</span>
      </DfButton>
      <slot name="error-actions" />
    </div>
  </div>

  <!-- Initial load in progress: silent during first 150ms, then layout-matched skeleton + slow escape hatch -->
  <div v-else-if="!loaded" class="space-y-4" :class="minHeight" aria-busy="true">
    <template v-if="showSkeleton">
      <!-- Cards grid skeleton -->
      <div v-if="variant === 'cards'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 animate-pulse">
        <div
          v-for="idx in items"
          :key="idx"
          class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-4 space-y-3"
        >
          <div class="h-28 rounded-xl bg-[var(--bg-surface-2)]/85" />
          <div class="h-4 w-2/3 rounded-md bg-[var(--bg-surface-2)]/90" />
          <div class="h-3 w-full rounded-md bg-[var(--bg-surface-2)]/65" />
          <div class="flex items-center gap-2 pt-1">
            <div class="h-5 w-16 rounded-md bg-[var(--bg-surface-2)]/70" />
            <div class="h-5 w-20 rounded-md bg-[var(--bg-surface-2)]/70" />
          </div>
        </div>
      </div>

      <!-- List rows skeleton -->
      <div v-else-if="variant === 'list'" class="space-y-2.5 animate-pulse">
        <div
          v-for="idx in items"
          :key="idx"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-4 flex items-center justify-between gap-4"
        >
          <div class="space-y-2 flex-1">
            <div class="h-4 w-1/3 rounded-md bg-[var(--bg-surface-2)]/90" />
            <div class="h-3 w-2/3 rounded-md bg-[var(--bg-surface-2)]/65" />
          </div>
          <div class="h-8 w-20 rounded-lg bg-[var(--bg-surface-2)]/75 shrink-0" />
        </div>
      </div>

      <!-- Split 2-column workspace / wizard skeleton -->
      <div v-else-if="variant === 'split'" class="grid grid-cols-1 lg:grid-cols-[260px_minmax(0,1fr)] gap-5 animate-pulse">
        <div class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-4 space-y-3">
          <div class="h-4 w-1/2 rounded-md bg-[var(--bg-surface-2)]/90" />
          <div v-for="idx in 4" :key="idx" class="h-10 rounded-xl bg-[var(--bg-surface-2)]/70" />
        </div>
        <div class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-5 space-y-4">
          <div class="h-5 w-1/3 rounded-md bg-[var(--bg-surface-2)]/90" />
          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            <div v-for="idx in 6" :key="idx" class="h-24 rounded-xl bg-[var(--bg-surface-2)]/70" />
          </div>
          <div class="h-24 rounded-xl bg-[var(--bg-surface-2)]/60" />
        </div>
      </div>

      <!-- Play tabletop skeleton -->
      <div v-else-if="variant === 'play'" class="h-full min-h-[70vh] flex flex-col gap-3 p-4 animate-pulse">
        <div class="h-14 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75" />
        <div class="flex-1 grid grid-cols-1 md:grid-cols-[300px_minmax(0,1fr)] gap-3">
          <div class="hidden md:block rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-4 space-y-3">
            <div class="flex items-center gap-3">
              <div class="h-12 w-12 rounded-full bg-[var(--bg-surface-2)]/85" />
              <div class="space-y-2 flex-1">
                <div class="h-4 w-2/3 rounded bg-[var(--bg-surface-2)]/85" />
                <div class="h-3 w-1/2 rounded bg-[var(--bg-surface-2)]/65" />
              </div>
            </div>
            <div class="h-24 rounded-xl bg-[var(--bg-surface-2)]/70" />
            <div class="h-32 rounded-xl bg-[var(--bg-surface-2)]/65" />
          </div>
          <div class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-5 flex flex-col justify-between gap-4">
            <div class="space-y-3">
              <div class="h-4 w-1/4 rounded bg-[var(--bg-surface-2)]/85" />
              <div class="h-24 rounded-xl bg-[var(--bg-surface-2)]/70" />
              <div class="h-20 w-5/6 rounded-xl bg-[var(--bg-surface-2)]/60" />
            </div>
            <div class="h-16 rounded-xl bg-[var(--bg-surface-2)]/75" />
          </div>
        </div>
      </div>

      <!-- Form / settings skeleton -->
      <div v-else class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-5 space-y-4 animate-pulse">
        <div class="h-5 w-1/4 rounded-md bg-[var(--bg-surface-2)]/90" />
        <div v-for="idx in items" :key="idx" class="space-y-2">
          <div class="h-3.5 w-32 rounded bg-[var(--bg-surface-2)]/80" />
          <div class="h-10 rounded-xl bg-[var(--bg-surface-2)]/65" />
        </div>
      </div>

      <!-- Slow-response escape hatch (>4s) -->
      <div
        v-if="isSlow"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/90 px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs"
      >
        <span class="inline-flex items-center gap-2 text-[var(--text-secondary)]">
          <Clock class="h-3.5 w-3.5 text-[var(--warning)] shrink-0" />
          <span>{{ t('loadingSlowHint') }}</span>
        </span>
        <DfButton size="xs" variant="outline" @click="emit('retry')">
          <RefreshCw class="h-3 w-3" />
          <span>{{ t('loadingRetryNow') }}</span>
        </DfButton>
      </div>
    </template>
  </div>

  <!-- Loaded content -->
  <slot v-else />
</template>
