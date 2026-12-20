<script setup lang="ts">
import { Eye, UserCheck } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  delegate: boolean
}>()

const emit = defineEmits<{
  'toggle-delegate': []
}>()

const { t } = useAppLocale()
</script>

<template>
  <div
    class="rounded-xl border px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
    :class="delegate
      ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
      : 'border-[var(--info)]/45 bg-[var(--info-soft)] text-[var(--text-primary)]'"
    role="status"
    data-testid="host-preview-notice"
  >
    <div class="flex items-center gap-2 min-w-0">
      <UserCheck v-if="delegate" class="h-4 w-4 shrink-0 text-[var(--accent-strong)]" />
      <Eye v-else class="h-4 w-4 shrink-0 text-[var(--info)]" />
      <span class="leading-snug">{{ delegate ? t('hostPreviewDelegating') : t('hostPreviewHint') }}</span>
    </div>
    <DfButton size="xs" :variant="delegate ? 'outline' : 'primary'" @click="emit('toggle-delegate')">
      {{ delegate ? t('disableDelegate') : t('enableDelegate') }}
    </DfButton>
  </div>
</template>
