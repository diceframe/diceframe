<script setup lang="ts">
import StoreCover from './StoreCover.vue'
import { RouterLink } from 'vue-router'
import { ArrowRight, CloudDownload, Heart, Package, ScrollText, ShieldCheck, Star } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { useAppLocale } from '@/lib/i18n'
import { canApplyMarketVersion } from './marketActions'
import { localCompatBadgeClass, localCompatBadgeKey, localCompatStatus, marketItemKey } from './marketCompat'
import type { ModuleMarketItem } from './api'

const props = defineProps<{
  items: ModuleMarketItem[]
  coverUrls?: Record<string, string>
  loading: boolean
  busyIds: string[]
}>()

const emit = defineEmits<{
  detail: [item: ModuleMarketItem]
  install: [item: ModuleMarketItem]
}>()

const { t } = useAppLocale()

function isBusy(id: string): boolean {
  return props.busyIds.includes(id)
}

function shortRuleset(target: string): string {
  const s = String(target || '').trim()
  return s.includes(':') ? s.split(':').slice(1).join(':') : s
}

</script>

<template>
  <div v-if="!loading && !items.length" class="df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">
    {{ t('noResults') }}
  </div>
  <div v-else class="grid grid-cols-[repeat(auto-fill,minmax(min(100%,18rem),1fr))] gap-4">
    <article
      v-for="item in items"
      :key="marketItemKey(item)"
      class="group relative overflow-hidden rounded-2xl flex flex-col min-w-0 border transition-all cursor-pointer min-h-[210px] df-glass-panel border-[var(--border-subtle)] hover:border-[var(--accent-border)]"
      @click="emit('detail', item)"
    >
      <StoreCover :row="item" :installed-url="coverUrls?.[item.id]" />
      <div class="flex-1 space-y-2.5 p-4">
        <div class="flex items-start justify-between gap-2">
          <div class="flex items-center gap-2.5 min-w-0">
            <span
              class="h-9 w-9 rounded-xl border grid place-items-center text-[var(--accent-strong)] shrink-0 bg-[var(--accent-soft)] border-[var(--accent-border)]"
            >
              <ScrollText v-if="item.content_profile === 'adventure-module'" class="h-4 w-4" />
              <Package v-else class="h-4 w-4" />
            </span>
            <div class="min-w-0">
              <h3 class="df-display text-[16px] font-bold truncate text-[var(--text-primary)]">
                {{ item.name }}
              </h3>
              <p class="text-[11px] font-mono truncate text-[var(--text-muted)]">
                v{{ item.latest_version || item.version }} · {{ item.author || item.id }}
              </p>
            </div>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <span v-if="item.installed && item.update_available" class="px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[10.5px] font-semibold text-[var(--warning)]">
              v{{ item.installed_version || item.version }} → v{{ item.latest_version }}
            </span>
            <span
              v-else-if="item.trust_level === 'official' || item.trust_level === 'verified'"
              class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] text-[var(--accent-strong)] bg-[var(--accent-soft)]"
            >
              <ShieldCheck class="h-3 w-3" />{{ item.trust_level }}
            </span>
          </div>
        </div>
        <p class="text-xs line-clamp-3 leading-relaxed text-[var(--text-secondary)]">
          {{ item.description || t('noDescription') }}
        </p>
        <div class="flex flex-wrap items-center gap-1.5 text-[10.5px]">
          <span
            class="px-2 py-0.5 rounded font-semibold"
            :class="localCompatBadgeClass(localCompatStatus(item))"
            :data-testid="`module-compat-${marketItemKey(item)}`"
          >
            {{ t(localCompatBadgeKey(localCompatStatus(item))) }}
          </span>
          <span
            v-if="item.source_id && item.source_id !== 'official' && item.source_id !== 'marketplace'"
            class="px-2 py-0.5 rounded font-mono text-[var(--text-secondary)] bg-[var(--bg-surface-2)] border border-[var(--border-subtle)]"
          >
            {{ item.source_id }}
          </span>
          <span
            v-for="lg in (item.languages || []).slice(0, 2)"
            :key="`lang-${lg}`"
            class="px-2 py-0.5 rounded font-mono text-[var(--info)] bg-[var(--info-soft)]"
          >
            {{ lg }}
          </span>
          <span
            v-for="rt in (item.ruleset_targets || []).slice(0, 2)"
            :key="rt"
            class="px-2 py-0.5 rounded font-mono text-[var(--accent-strong)] bg-[var(--bg-surface-2)]"
          >
            {{ shortRuleset(rt) }}
          </span>
          <span
            v-for="tag in (item.tags || []).slice(0, 3)"
            :key="tag"
            class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]"
          >
            #{{ tag }}
          </span>
        </div>
      </div>

      <div
        class="relative z-10 flex items-center justify-between gap-2 mx-4 pt-3 pb-4 border-t flex-wrap border-[var(--border-subtle)]"
        @click.stop
      >
        <div class="flex items-center gap-2.5 text-[11px] font-mono text-[var(--text-muted)]">
          <span v-if="item.stats?.downloads_total" class="inline-flex items-center gap-1"><CloudDownload class="h-3 w-3" />{{ item.stats.downloads_total }}</span>
          <span v-if="item.stats?.likes" class="inline-flex items-center gap-1 text-rose-400"><Heart class="h-3 w-3" />{{ item.stats.likes }}</span>
          <span v-if="item.stats?.rating_average || item.stars" class="inline-flex items-center gap-1 text-[var(--accent-strong)]"><Star class="h-3 w-3" />{{ item.stats?.rating_average ? item.stats.rating_average.toFixed(1) : item.stars }}</span>
        </div>
        <div class="flex items-center gap-1.5">
          <RouterLink v-if="item.installed" :to="{ name: 'module-detail', params: { moduleId: item.id } }">
            <DfButton size="xs" variant="outline"><span>{{ t('open') }}</span><ArrowRight class="h-3 w-3" /></DfButton>
          </RouterLink>
          <DfButton
            size="xs"
            :variant="item.installed && !item.update_available ? 'outline' : 'primary'"
            :loading="isBusy(item.id)"
            :disabled="isBusy(item.id) || !canApplyMarketVersion(item)"
            @click="emit('install', item)"
          >
            <CloudDownload class="h-3 w-3" />
            <span>{{ item.installed ? (item.update_available ? t('update') : t('installed')) : t('install') }}</span>
          </DfButton>
        </div>
      </div>
      <div v-if="isBusy(item.id)" class="relative z-10 mt-2.5 space-y-1" @click.stop>
        <span class="text-[10.5px] font-medium text-[var(--accent-strong)]">
          {{ t(item.installed && item.update_available ? 'updateInProgress' : 'installInProgress') }}
        </span>
        <DfProgressBar :label="t(item.installed && item.update_available ? 'updateInProgress' : 'installInProgress')" />
      </div>
    </article>
  </div>
</template>
