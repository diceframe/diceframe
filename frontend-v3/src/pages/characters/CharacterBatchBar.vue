<script setup lang="ts">
import { Download, Share2, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  selectedCount: number
  busy?: boolean
}>()

const emit = defineEmits<{
  'select-all': []
  clear: []
  share: []
  unshare: []
  export: []
  delete: []
}>()

const { t } = useAppLocale()
</script>

<template>
  <div
    class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
    data-testid="character-batch-bar"
  >
    <div class="flex items-center gap-2">
      <strong class="text-[var(--accent-strong)]">{{ selectedCount }}</strong>
      <button type="button" class="underline cursor-pointer" @click="emit('select-all')">
        {{ t('selectAll') }}
      </button>
      <button type="button" class="underline cursor-pointer" @click="emit('clear')">
        {{ t('clearSelection') }}
      </button>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <DfButton
        size="xs"
        variant="accent-soft"
        :disabled="!selectedCount || busy"
        :loading="busy"
        data-testid="batch-share-enable"
        @click="emit('share')"
      >
        <Share2 class="h-3.5 w-3.5" />
        <span>{{ t('cardBatchShareEnable') }}</span>
      </DfButton>
      <DfButton
        size="xs"
        variant="outline"
        :disabled="!selectedCount || busy"
        :loading="busy"
        data-testid="batch-share-disable"
        @click="emit('unshare')"
      >
        <Share2 class="h-3.5 w-3.5 opacity-60" />
        <span>{{ t('cardBatchShareDisable') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" :disabled="!selectedCount || busy" @click="emit('export')">
        <Download class="h-3.5 w-3.5" />
        <span>{{ t('export') }}</span>
      </DfButton>
      <DfButton size="xs" variant="danger" :disabled="!selectedCount || busy" @click="emit('delete')">
        <Trash2 class="h-3.5 w-3.5" />
        <span>{{ t('deleteSelected') }}</span>
      </DfButton>
    </div>
  </div>
</template>
