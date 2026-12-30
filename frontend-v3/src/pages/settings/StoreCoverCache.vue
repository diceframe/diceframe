<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RefreshCw, Trash2 } from 'lucide-vue-next'
import { errorMessage } from '@/api/client'
import DfButton from '@/components/ui/DfButton.vue'
import { communityStores, type CoverUsage } from '@/features/modules/communityStores'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { formatRuntimeBytes } from './settingsFormat'

const { t } = useAppLocale()
const toast = useToastStore()
const usage = ref<CoverUsage>()
const busy = ref(false)
const error = ref('')

async function refresh() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { usage.value = await communityStores.coverUsage() }
  catch (err) { error.value = errorMessage(err) }
  finally { busy.value = false }
}

async function clear() {
  if (busy.value || !usage.value?.files) return
  if (!await toast.confirm({
    title: t('coverClear'), content: t('coverClearNotice'), confirmText: t('coverClear'), danger: true,
  })) return
  if (busy.value) return
  busy.value = true
  try {
    const next = await communityStores.clearCovers()
    usage.value = next
    const result = t('coverFreed', { size: formatRuntimeBytes(next.removed_bytes), count: next.removed_files })
    if (next.failed_files) toast.warning(result + ' · ' + t('coverFailed', { count: next.failed_files }))
    else toast.success(result)
  } catch (err) { toast.error(errorMessage(err)) }
  finally { busy.value = false }
}
onMounted(refresh)
</script>

<template>
  <div class="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5" data-testid="store-cover-cache">
    <div class="min-w-0 flex-1 basis-56">
      <strong class="block text-[13px] font-semibold">{{ t('coverCacheTitle') }}</strong>
      <small class="text-xs text-[var(--text-muted)]" role="status">
        {{ error || (usage ? t('coverUsage', { count: usage.files, size: formatRuntimeBytes(usage.bytes), limit: formatRuntimeBytes(usage.limit_bytes) }) : t('loading')) }}
      </small>
    </div>
    <div class="flex items-center gap-2">
      <DfButton variant="ghost" size="xs" :aria-label="t('refresh')" :title="t('refresh')" :disabled="busy" @click="refresh">
        <RefreshCw class="h-3.5 w-3.5" :class="{ 'animate-spin': busy }" />
      </DfButton>
      <DfButton size="xs" variant="outline" :disabled="busy || !!error || !usage?.files" data-testid="clear-store-covers" @click="clear">
        <Trash2 class="h-3.5 w-3.5" />{{ t('coverClear') }}
      </DfButton>
    </div>
  </div>
</template>
