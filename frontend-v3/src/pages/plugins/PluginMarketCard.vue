<script setup lang="ts">
import { computed } from 'vue'
import { CloudDownload, Star } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { useAppLocale } from '@/lib/i18n'
import type { MarketplaceItem } from '@/api/types'
import type { PluginUpdateInfo } from './pluginCatalog'

const props = defineProps<{
  item: MarketplaceItem
  busy: boolean
  taskRunning: boolean
  updateInfo?: PluginUpdateInfo
}>()

const emit = defineEmits<{
  detail: [item: MarketplaceItem]
  install: [item: MarketplaceItem]
}>()

const { t } = useAppLocale()
const isInstalled = computed(() => Boolean(props.updateInfo?.isInstalled ?? props.item.installed))
const displayVersion = computed(() => props.updateInfo?.latestVersion || props.item.version || '-')
</script>

<template>
  <article
    class="rounded-xl border bg-[var(--bg-surface-1)] p-4 flex flex-col justify-between gap-3.5 hover:border-[var(--accent-border)] transition-colors cursor-pointer"
    :class="isInstalled && updateInfo?.hasUpdate ? 'border-[var(--warning)]/45' : 'border-[var(--border-subtle)]'"
    @click="emit('detail', item)"
  >
    <div class="space-y-2">
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0">
          <div class="flex items-center gap-1.5 flex-wrap">
            <h3 class="text-[14px] font-semibold text-[var(--text-primary)] truncate">{{ item.name || item.id }}</h3>
            <span
              v-if="isInstalled && updateInfo?.hasUpdate"
              class="px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[10.5px] font-semibold text-[var(--warning)] shrink-0"
            >
              {{ updateInfo.latestVersion && updateInfo.latestVersion !== updateInfo.installedVersion
                ? `v${updateInfo.installedVersion || '?'} → v${updateInfo.latestVersion}`
                : t('updateAvailable') }}
            </span>
          </div>
          <p class="text-[11.5px] text-[var(--text-muted)] truncate">{{ item.id }} · {{ displayVersion }}</p>
        </div>
        <span v-if="item.stars || item.stats?.rating_average" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[11px] text-[var(--accent-strong)] shrink-0">
          <Star class="h-3 w-3" />{{ item.stars || item.stats?.rating_average }}
        </span>
      </div>
      <p class="text-xs text-[var(--text-secondary)] line-clamp-3 leading-relaxed">{{ item.description || t('noDescription') }}</p>
      <p v-if="updateInfo?.needsCoreUpdate" class="text-[11px] text-[var(--warning)]">
        {{ t('pluginNeedsCoreUpdate', { version: updateInfo.minAppVersion || '' }) }}
      </p>
      <p v-else-if="updateInfo?.verificationError" class="text-[11px] text-[var(--warning)]">
        {{ updateInfo.verificationError }}
      </p>
    </div>
    <div class="flex items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]" @click.stop>
      <DfButton
        size="xs"
        :variant="isInstalled && !updateInfo?.hasUpdate ? 'outline' : 'primary'"
        :disabled="taskRunning || Boolean(updateInfo?.blockedReason) || (isInstalled && !updateInfo?.hasUpdate)"
        :loading="taskRunning || busy"
        class="flex-1"
        @click="emit('install', item)"
      >
        <CloudDownload class="h-3.5 w-3.5" />
        <span>{{ isInstalled ? (updateInfo?.hasUpdate ? t('update') : t('installed')) : t('install') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" @click="emit('detail', item)">{{ t('open') }}</DfButton>
    </div>
    <div v-if="taskRunning" class="space-y-1">
      <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t(isInstalled ? 'updateInProgress' : 'installInProgress') }}</span>
      <DfProgressBar :label="t(isInstalled ? 'updateInProgress' : 'installInProgress')" />
    </div>
  </article>
</template>
