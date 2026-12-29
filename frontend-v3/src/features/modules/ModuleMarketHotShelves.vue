<script setup lang="ts">
import { canApplyMarketVersion } from './marketActions'
import { computed } from 'vue'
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

const newestItems = computed(() => pickHotShelfItems(props.items, 'newest', locale.value, 3))
const popularItems = computed(() => pickHotShelfItems(props.items, 'downloads', locale.value, 3))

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

function coverOf(item: ModuleMarketItem): string {
  const local = props.coverUrls?.[item.id]
  if (local) return local
  const remote = String(item.cover_url || '').trim()
  return /^https?:\/\//i.test(remote) ? remote : ''
}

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

      <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
        <article
          v-for="(item, idx) in shelf.items"
          :key="`${shelf.id}-${item.id}`"
          class="group relative overflow-hidden rounded-2xl border p-4 flex flex-col justify-between gap-3 transition-all cursor-pointer min-h-[146px]"
          :class="coverOf(item)
            ? 'df-on-media border-white/15 hover:border-[var(--accent-border)] shadow-md'
            : 'df-glass-panel border-[var(--border-subtle)] hover:border-[var(--accent-border)]'"
          @click="emit('detail', item)"
        >
          <template v-if="coverOf(item)">
            <img
              :src="coverOf(item)"
              :alt="item.name"
              loading="lazy"
              class="pointer-events-none absolute inset-0 w-full h-full object-cover transition-transform duration-500 group-hover:scale-105"
            >
            <div
              class="pointer-events-none absolute inset-0 bg-gradient-to-t from-[var(--overlay-scrim-base)]/95 via-[var(--overlay-scrim-base)]/74 to-[var(--overlay-scrim-base)]/48"
              aria-hidden="true"
            />
          </template>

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
                  class="h-7 w-7 rounded-lg border grid place-items-center text-[var(--accent-strong)] shrink-0"
                  :class="coverOf(item) ? 'bg-black/45 border-white/20' : 'bg-[var(--accent-soft)] border-[var(--accent-border)]'"
                >
                  <ScrollText v-if="item.content_profile === 'adventure-module'" class="h-3.5 w-3.5" />
                  <Package v-else class="h-3.5 w-3.5" />
                </span>
                <div class="min-w-0">
                  <h4 class="df-display text-[14.5px] font-bold truncate" :class="coverOf(item) ? 'text-white' : 'text-[var(--text-primary)]'">
                    {{ item.name }}
                  </h4>
                  <span class="block text-[10.5px] font-mono truncate" :class="coverOf(item) ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">
                    v{{ item.latest_version || item.version }}
                    <template v-if="shortDate(item.published_at)"> · {{ shortDate(item.published_at) }}</template>
                  </span>
                </div>
              </div>
              <span
                v-if="item.languages?.length"
                class="px-1.5 py-0.5 rounded font-mono text-[10px] shrink-0"
                :class="coverOf(item) ? 'bg-black/45 text-slate-100 border border-white/15' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
              >
                {{ item.languages.slice(0, 2).join('/') }}
              </span>
            </div>
            <p class="text-[11.5px] leading-relaxed line-clamp-2" :class="coverOf(item) ? 'text-slate-100/90' : 'text-[var(--text-secondary)]'">
              {{ item.description || t('noDescription') }}
            </p>
          </div>

          <div
            class="relative z-10 flex items-center justify-between gap-2 pt-2 border-t"
            :class="coverOf(item) ? 'border-white/15' : 'border-[var(--border-subtle)]'"
            @click.stop
          >
            <div class="flex items-center gap-2 text-[11px] font-mono" :class="coverOf(item) ? 'text-slate-200/85' : 'text-[var(--text-muted)]'">
              <span v-if="item.stats?.downloads_total" class="inline-flex items-center gap-1"><CloudDownload class="h-3 w-3" />{{ item.stats.downloads_total }}</span>
              <span v-if="item.stats?.likes" class="inline-flex items-center gap-1 text-rose-400"><Heart class="h-3 w-3" />{{ item.stats.likes }}</span>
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
        </article>
      </div>
    </section>
  </div>
</template>
