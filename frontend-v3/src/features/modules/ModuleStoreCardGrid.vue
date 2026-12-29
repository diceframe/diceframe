<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { ArrowRight, CloudDownload, Heart, Package, ScrollText, ShieldCheck, Star } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { useAppLocale } from '@/lib/i18n'
import { canApplyMarketVersion } from './marketActions'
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

function coverOf(item: ModuleMarketItem): string {
  const local = props.coverUrls?.[item.id]
  if (local) return local
  const remote = String(item.cover_url || '').trim()
  return /^https?:\/\//i.test(remote) ? remote : ''
}
</script>

<template>
  <div v-if="!loading && !items.length" class="df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">
    {{ t('noResults') }}
  </div>
  <div v-else class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
    <article
      v-for="item in items"
      :key="item.id"
      class="group relative overflow-hidden rounded-2xl p-5 flex flex-col justify-between gap-4 border transition-all cursor-pointer min-h-[210px]"
      :class="coverOf(item)
        ? 'df-on-media border-white/15 hover:border-[var(--accent-border)] shadow-lg'
        : 'df-glass-panel border-[var(--border-subtle)] hover:border-[var(--accent-border)]'"
      @click="emit('detail', item)"
    >
      <!-- Full-bleed Cover Artwork Backdrop when pack ships a cover -->
      <template v-if="coverOf(item)">
        <img
          :src="coverOf(item)"
          :alt="item.name"
          loading="lazy"
          class="pointer-events-none absolute inset-0 w-full h-full object-cover transition-transform duration-500 group-hover:scale-105"
        >
        <div
          class="pointer-events-none absolute inset-0 bg-gradient-to-t from-[var(--overlay-scrim-base)]/95 via-[var(--overlay-scrim-base)]/72 to-[var(--overlay-scrim-base)]/45"
          aria-hidden="true"
        />
      </template>
      <!-- Subtle decorative corner icon when no cover image is available -->
      <div
        v-else
        class="pointer-events-none absolute -right-3 -bottom-3 opacity-[0.06] text-[var(--accent-strong)]"
        aria-hidden="true"
      >
        <ScrollText v-if="item.content_profile === 'adventure-module'" class="h-24 w-24 -rotate-12" />
        <Package v-else class="h-24 w-24 -rotate-12" />
      </div>

      <div class="relative z-10 space-y-2.5">
        <div class="flex items-start justify-between gap-2">
          <div class="flex items-center gap-2.5 min-w-0">
            <span
              class="h-9 w-9 rounded-xl border grid place-items-center text-[var(--accent-strong)] shrink-0"
              :class="coverOf(item) ? 'bg-black/45 border-white/20 backdrop-blur-sm' : 'bg-[var(--accent-soft)] border-[var(--accent-border)]'"
            >
              <ScrollText v-if="item.content_profile === 'adventure-module'" class="h-4 w-4" />
              <Package v-else class="h-4 w-4" />
            </span>
            <div class="min-w-0">
              <h3 class="df-display text-[16px] font-bold truncate" :class="coverOf(item) ? 'text-white drop-shadow-sm' : 'text-[var(--text-primary)]'">
                {{ item.name }}
              </h3>
              <p class="text-[11px] font-mono truncate" :class="coverOf(item) ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">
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
              class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] text-[var(--accent-strong)]"
              :class="coverOf(item) ? 'bg-black/50 border border-[var(--accent-border)]/70 backdrop-blur-sm' : 'bg-[var(--accent-soft)]'"
            >
              <ShieldCheck class="h-3 w-3" />{{ item.trust_level }}
            </span>
          </div>
        </div>
        <p class="text-xs line-clamp-3 leading-relaxed" :class="coverOf(item) ? 'text-slate-100/90' : 'text-[var(--text-secondary)]'">
          {{ item.description || t('noDescription') }}
        </p>
        <div class="flex flex-wrap items-center gap-1.5 text-[10.5px]">
          <span
            v-for="lg in (item.languages || []).slice(0, 2)"
            :key="`lang-${lg}`"
            class="px-2 py-0.5 rounded font-mono text-[var(--info)]"
            :class="coverOf(item) ? 'bg-black/45 border border-white/15 backdrop-blur-sm' : 'bg-[var(--info-soft)]'"
          >
            {{ lg }}
          </span>
          <span
            v-for="rt in (item.ruleset_targets || []).slice(0, 2)"
            :key="rt"
            class="px-2 py-0.5 rounded font-mono text-[var(--accent-strong)]"
            :class="coverOf(item) ? 'bg-black/45 border border-white/15 backdrop-blur-sm' : 'bg-[var(--bg-surface-2)]'"
          >
            {{ shortRuleset(rt) }}
          </span>
          <span
            v-for="tag in (item.tags || []).slice(0, 3)"
            :key="tag"
            class="px-2 py-0.5 rounded"
            :class="coverOf(item) ? 'bg-black/40 text-slate-200 border border-white/10' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
          >
            #{{ tag }}
          </span>
        </div>
      </div>

      <div
        class="relative z-10 flex items-center justify-between gap-2 pt-3 border-t"
        :class="coverOf(item) ? 'border-white/15' : 'border-[var(--border-subtle)]'"
        @click.stop
      >
        <div class="flex items-center gap-2.5 text-[11px] font-mono" :class="coverOf(item) ? 'text-slate-200/85' : 'text-[var(--text-muted)]'">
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
