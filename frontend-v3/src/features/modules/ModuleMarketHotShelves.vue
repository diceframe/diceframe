<script setup lang="ts">
import MarketInstallProgress from '@/components/MarketInstallProgress.vue'
import StoreCover from './StoreCover.vue'
import { canApplyMarketVersion } from './marketActions'
import { computed, type ComponentPublicInstance } from 'vue'
import { useGridColumnCount } from '@/composables/useGridColumnCount'
import { ArrowRight, Clock, CloudDownload, Flame, Heart, Package, ScrollText, Star } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { ModuleMarketItem } from './api'
import { pickHotShelfItems, type ModuleSortMode } from './moduleSort'

const props = defineProps<{
  items: ModuleMarketItem[]
  coverUrls?: Record<string, string>
  busyIds: string[]
}>()

const emit = defineEmits<{
  detail: [item: ModuleMarketItem]
  install: [item: ModuleMarketItem]
  'see-all': [mode: ModuleSortMode]
}>()

const { locale, t } = useAppLocale()

const { grid, columns } = useGridColumnCount()
function bindGrid(element: Element | ComponentPublicInstance | null) {
  grid.value = element instanceof HTMLElement ? element : null
}

const newestItems = computed(() => pickHotShelfItems(props.items, 'newest', locale.value, columns.value))
const popularItems = computed(() => pickHotShelfItems(props.items, 'downloads', locale.value, columns.value))

const shelves = computed(() => ([
  {
    id: 'newest' as const,
    title: t('modShelfNewest'),
    subtitle: t('modShelfNewestHint'),
    icon: Clock,
    items: newestItems.value,
    ranked: false,
  },
  {
    id: 'downloads' as const,
    title: t('modShelfMostDownloaded'),
    subtitle: t('modShelfMostDownloadedHint'),
    icon: Flame,
    items: popularItems.value,
    ranked: true,
  },
]).filter(shelf => shelf.items.length > 0))


function shortDate(raw?: string): string {
  if (!raw) return ''
  const parsed = Date.parse(raw)
  if (!Number.isFinite(parsed)) return ''
  return new Date(parsed).toISOString().slice(0, 10)
}
</script>

<template>
  <div v-if="shelves.length" class="space-y-5" data-testid="module-hot-shelves">
    <section v-for="shelf in shelves" :key="shelf.id" class="space-y-2.5">
      <header class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0">
          <span class="h-7 w-7 rounded-lg border border-[var(--accent-border)]/60 bg-[var(--accent-soft)] grid place-items-center text-[var(--accent-strong)] shrink-0">
            <component :is="shelf.icon" class="h-3.5 w-3.5" />
          </span>
          <div class="min-w-0">
            <h3 class="text-sm font-bold text-[var(--text-primary)] truncate">{{ shelf.title }}</h3>
            <p class="text-[11px] text-[var(--text-muted)] truncate">{{ shelf.subtitle }}</p>
          </div>
        </div>
        <DfButton size="xs" variant="ghost" @click="emit('see-all', shelf.id)">
          <span>{{ t('modShelfViewAll') }}</span>
          <ArrowRight class="h-3.5 w-3.5" />
        </DfButton>
      </header>

      <div :ref="shelf.id === 'newest' ? bindGrid : undefined" class="grid grid-cols-[repeat(auto-fill,minmax(min(100%,18rem),1fr))] gap-3">
        <article
          v-for="(item, idx) in shelf.items"
          :key="`${shelf.id}-${item.id}`"
          class="group relative overflow-hidden rounded-2xl border p-4 flex flex-col justify-between gap-3 transition-all cursor-pointer min-h-[146px] bg-[var(--bg-surface-1)] border-[var(--border-subtle)] hover:border-[var(--accent-border)] shadow-md"
          @click="emit('detail', item)"
        >
          <StoreCover backdrop :row="item" :installed-url="coverUrls?.[item.id]" />
          <div
            class="pointer-events-none absolute inset-0 bg-gradient-to-t from-[var(--bg-surface-1)]/95 via-[var(--bg-surface-1)]/85 to-[var(--bg-surface-1)]/80"
            aria-hidden="true"
          />

          <div class="relative z-10 space-y-1.5">
            <div class="flex items-start justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                <span
                  v-if="shelf.ranked"
                  class="h-6 min-w-6 px-1.5 rounded-md border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-mono text-[11px] font-bold grid place-items-center shrink-0"
                >
                  #{{ idx + 1 }}
                </span>
                <span
                  v-else
                  class="h-7 w-7 rounded-lg border grid place-items-center text-[var(--accent-strong)] shrink-0 bg-[var(--bg-surface-2)] border-[var(--accent-border)]"
                >
                  <ScrollText v-if="item.content_profile === 'adventure-module'" class="h-3.5 w-3.5" />
                  <Package v-else class="h-3.5 w-3.5" />
                </span>
                <div class="min-w-0">
                  <h4 class="df-display text-[14.5px] font-bold truncate text-[var(--text-primary)]">
                    {{ item.name }}
                  </h4>
                  <span class="block text-[10.5px] font-mono truncate text-[var(--text-secondary)]">
                    v{{ item.latest_version || item.version }}
                    <template v-if="shortDate(item.published_at)"> · {{ shortDate(item.published_at) }}</template>
                  </span>
                </div>
              </div>
              <span
                v-if="item.languages?.length"
                class="px-1.5 py-0.5 rounded font-mono text-[10px] shrink-0 bg-[var(--bg-surface-2)] text-[var(--text-secondary)] border border-[var(--border-subtle)]"
              >
                {{ item.languages.slice(0, 2).join('/') }}
              </span>
            </div>
            <p class="text-[11.5px] leading-relaxed line-clamp-2 text-[var(--text-secondary)]">
              {{ item.description || t('noDescription') }}
            </p>
          </div>

          <div
            class="relative z-10 flex items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)]"
            @click.stop
          >
            <div class="flex items-center gap-2 text-[11px] font-mono text-[var(--text-secondary)]">
              <span v-if="item.stats?.downloads_total" class="inline-flex items-center gap-1"><CloudDownload class="h-3 w-3" />{{ item.stats.downloads_total }}</span>
              <span v-if="item.stats?.likes" class="inline-flex items-center gap-1 text-[var(--danger)]"><Heart class="h-3 w-3" />{{ item.stats.likes }}</span>
              <span v-if="item.stats?.rating_average || item.stars" class="inline-flex items-center gap-1 text-[var(--accent-strong)]"><Star class="h-3 w-3" />{{ item.stats?.rating_average ? item.stats.rating_average.toFixed(1) : item.stars }}</span>
            </div>
            <DfButton
              size="xs"
              :variant="item.installed && !item.update_available ? 'outline' : 'primary'"
              :loading="busyIds.includes(item.id)"
              :disabled="busyIds.includes(item.id) || !canApplyMarketVersion(item)"
              @click="emit('install', item)"
            >
              <CloudDownload class="h-3 w-3" />
              <span>{{ item.installed ? (item.update_available ? t('update') : t('installed')) : t('install') }}</span>
            </DfButton>
          </div>
          <MarketInstallProgress v-if="busyIds.includes(item.id)" class="relative z-10" :transfer-key="item.id" :label="t(item.installed ? 'updateInProgress' : 'installInProgress')" />
        </article>
      </div>
    </section>
  </div>
</template>
