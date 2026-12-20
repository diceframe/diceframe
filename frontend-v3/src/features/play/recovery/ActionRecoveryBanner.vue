<script setup lang="ts">
import { AlertTriangle, RefreshCw, Pencil } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  message: string
  requiresRefresh: boolean
}>()

const emit = defineEmits<{
  refresh: []
  focus: []
}>()

const { t } = useAppLocale()
</script>

<template>
  <div
    class="rounded-xl border border-[var(--accent-border)] border-l-[3px] border-l-[var(--warning)] bg-[var(--warning-soft)] px-3.5 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 text-xs"
    data-testid="action-recovery"
    role="alert"
    aria-live="polite"
  >
    <div class="flex items-start gap-2 min-w-0 text-[var(--text-primary)]">
      <AlertTriangle class="h-4 w-4 text-[var(--warning)] shrink-0 mt-0.5" />
      <p class="leading-relaxed break-words">{{ message }}</p>
    </div>
    <div class="flex items-center gap-1.5 shrink-0">
      <DfButton v-if="requiresRefresh" size="xs" variant="primary" data-testid="action-recovery-refresh" @click="emit('refresh')">
        <RefreshCw class="h-3.5 w-3.5" />
        <span>{{ t('actionRecoveryRefresh') }}</span>
      </DfButton>
      <DfButton v-else size="xs" variant="outline" data-testid="action-recovery-focus" @click="emit('focus')">
        <Pencil class="h-3.5 w-3.5" />
        <span>{{ t('actionRecoveryEdit') }}</span>
      </DfButton>
    </div>
  </div>
</template>
