<script setup lang="ts">
import { computed } from 'vue'
import { Copy, Globe, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  tunnelInfo: Record<string, unknown> | null
  loading?: boolean
  surface?: 'panel' | 'glass'
}>(), {
  loading: false,
  surface: 'panel',
})

const emit = defineEmits<{
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const publicUrl = computed(() => String(props.tunnelInfo?.public_url || props.tunnelInfo?.url || '').trim())

async function copyUrl() {
  if (!publicUrl.value) return
  if (await copyToClipboard(publicUrl.value)) toast.success(t('copied'))
}
</script>

<template>
  <section
    :class="surface === 'glass'
      ? 'df-glass-panel rounded-2xl p-4 space-y-2.5'
      : 'rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3'"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-sm font-semibold inline-flex items-center gap-2">
        <Globe class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ t('tunnelTitle') }}</span>
      </h3>
      <div class="flex items-center gap-2">
        <span
          class="px-2 py-0.5 rounded-full text-[11px] font-medium"
          :class="publicUrl
            ? 'bg-[var(--success-soft)] text-[var(--success)]'
            : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
        >
          {{ publicUrl ? t('tunnelStatusActive') : t('tunnelStatusIdle') }}
        </span>
        <DfButton size="xs" variant="outline" :loading="loading" @click="emit('refresh')">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>
    </div>
    <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ t('tunnelPluginManagedHint') }}</p>
    <div
      v-if="publicUrl"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2"
    >
      <span class="text-xs font-mono text-[var(--accent-strong)] truncate">{{ publicUrl }}</span>
      <DfButton size="xs" variant="outline" @click="copyUrl">
        <Copy class="h-3 w-3" />
        <span>{{ t('copy') }}</span>
      </DfButton>
    </div>
  </section>
</template>
