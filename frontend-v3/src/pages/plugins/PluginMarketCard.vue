<script setup lang="ts">
import { CloudDownload, Star } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { useAppLocale } from '@/lib/i18n'
import type { MarketplaceItem } from '@/api/types'

defineProps<{
  item: MarketplaceItem
  busy: boolean
  taskRunning: boolean
}>()

const emit = defineEmits<{
  detail: [item: MarketplaceItem]
  install: [item: MarketplaceItem]
}>()

const { t } = useAppLocale()
</script>

<template>
  <article class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 flex flex-col justify-between gap-3.5 hover:border-[var(--accent-border)] transition-colors cursor-pointer" @click="emit('detail', item)">
    <div class="space-y-2">
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0">
          <h3 class="text-[14px] font-semibold text-[var(--text-primary)] truncate">{{ item.name || item.id }}</h3>
          <p class="text-[11.5px] text-[var(--text-muted)] truncate">{{ item.id }} · {{ item.version || '-' }}</p>
        </div>
        <span v-if="item.stars || item.stats?.rating_average" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[11px] text-[var(--accent-strong)] shrink-0">
          <Star class="h-3 w-3" />{{ item.stars || item.stats?.rating_average }}
        </span>
      </div>
      <p class="text-xs text-[var(--text-secondary)] line-clamp-3 leading-relaxed">{{ item.description || t('noDescription') }}</p>
    </div>
    <div class="flex items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]" @click.stop>
      <DfButton size="xs" :variant="item.installed ? 'outline' : 'primary'" :disabled="item.installed || taskRunning" :loading="taskRunning || busy" class="flex-1" @click="emit('install', item)">
        <CloudDownload class="h-3.5 w-3.5" /><span>{{ item.installed ? t('installed') : t('install') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" @click="emit('detail', item)">{{ t('open') }}</DfButton>
    </div>
    <div v-if="taskRunning" class="space-y-1">
      <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t('installInProgress') }}</span>
      <DfProgressBar :label="t('installInProgress')" />
    </div>
  </article>
</template>
