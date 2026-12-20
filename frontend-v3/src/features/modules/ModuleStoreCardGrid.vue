<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { ArrowRight, CloudDownload, Heart, Package, ScrollText, ShieldCheck, Star } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { ModuleMarketItem } from './api'

defineProps<{
  items: ModuleMarketItem[]
  popularShelf: ModuleMarketItem[]
  showPopularShelf: boolean
  loading: boolean
  busyId: string
}>()

const emit = defineEmits<{
  detail: [item: ModuleMarketItem]
  install: [item: ModuleMarketItem]
}>()

const { t } = useAppLocale()

function shortRuleset(target: string): string {
  const s = String(target || '').trim()
  return s.includes(':') ? s.split(':').slice(1).join(':') : s
}
</script>

<template>
  <!-- Popular Downloads Shelf when browsing unfiltered -->
  <section v-if="showPopularShelf && popularShelf.length > 2" class="space-y-2.5">
    <h3 class="df-display text-sm font-bold text-[var(--text-primary)]">{{ t('modShelfPopular') }}</h3>
    <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
      <article
        v-for="item in popularShelf.slice(0, 3)"
        :key="`pop-${item.id}`"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 flex items-center justify-between gap-3 hover:border-[var(--accent-border)] transition-colors cursor-pointer"
        @click="emit('detail', item)"
      >
        <div class="min-w-0 space-y-0.5">
          <strong class="block text-sm font-bold text-[var(--text-primary)] truncate">{{ item.name }}</strong>
          <p class="text-[11.5px] text-[var(--text-muted)] line-clamp-1">{{ item.description || t('noDescription') }}</p>
        </div>
        <span class="shrink-0 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-mono text-[11px] inline-flex items-center gap-1">
          <CloudDownload class="h-3 w-3" />{{ item.stats?.downloads_total || 0 }}
        </span>
      </article>
    </div>
  </section>

  <div v-if="!loading && !items.length" class="df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">
    {{ t('noResults') }}
  </div>
  <div v-else class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
    <article
      v-for="item in items"
      :key="item.id"
      class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors cursor-pointer"
      @click="emit('detail', item)"
    >
      <div class="space-y-2">
        <div class="flex items-start justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <span class="h-9 w-9 rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] grid place-items-center text-[var(--accent-strong)] shrink-0">
              <ScrollText v-if="item.content_profile === 'adventure-module'" class="h-4 w-4" />
              <Package v-else class="h-4 w-4" />
            </span>
            <div class="min-w-0">
              <h3 class="df-display text-[16px] font-bold text-[var(--text-primary)] truncate">{{ item.name }}</h3>
              <p class="text-[11px] font-mono text-[var(--text-muted)] truncate">v{{ item.latest_version || item.version }} · {{ item.author || item.id }}</p>
            </div>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <span v-if="item.installed && item.update_available" class="px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[10.5px] font-semibold text-[var(--warning)]">
              v{{ item.installed_version || item.version }} → v{{ item.latest_version }}
            </span>
            <span v-else-if="item.trust_level === 'official' || item.trust_level === 'verified'" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[10.5px] text-[var(--accent-strong)]">
              <ShieldCheck class="h-3 w-3" />{{ item.trust_level }}
            </span>
          </div>
        </div>
        <p class="text-xs text-[var(--text-secondary)] line-clamp-3 leading-relaxed">{{ item.description || t('noDescription') }}</p>
        <div class="flex flex-wrap items-center gap-1.5 text-[10.5px]">
          <span v-for="rt in (item.ruleset_targets || []).slice(0, 2)" :key="rt" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-mono">{{ shortRuleset(rt) }}</span>
          <span v-for="tag in (item.tags || []).slice(0, 3)" :key="tag" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">#{{ tag }}</span>
        </div>
      </div>

      <div class="flex items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]" @click.stop>
        <div class="flex items-center gap-2.5 text-[11px] text-[var(--text-muted)] font-mono">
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
            :loading="busyId === item.id"
            :disabled="item.installed && !item.update_available"
            @click="emit('install', item)"
          >
            <CloudDownload class="h-3 w-3" />
            <span>{{ item.installed ? (item.update_available ? t('modUpdateAll') : t('installed')) : t('install') }}</span>
          </DfButton>
        </div>
      </div>
    </article>
  </div>
</template>
