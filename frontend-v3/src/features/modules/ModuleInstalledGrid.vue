<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { ArrowRight, CloudDownload, Package, ScrollText } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { canApplyMarketVersion } from './marketActions'
import { useAppLocale } from '@/lib/i18n'
import type { ModuleMarketItem, ModuleSummary } from './api'

const props = defineProps<{
  items: ModuleSummary[]
  coverUrls: Record<string, string>
  updatesById?: Record<string, ModuleMarketItem>
  busyIds?: string[]
  loading: boolean
}>()

const emit = defineEmits<{
  update: [item: ModuleMarketItem]
}>()

const { t } = useAppLocale()
function isBusy(id: string): boolean {
  return Boolean(props.busyIds?.includes(id))
}
function updateOf(id: string): ModuleMarketItem | undefined {
  const updates = props.updatesById
  return updates && Object.hasOwn(updates, id) ? updates[id] : undefined
}
</script>

<template>
  <div v-if="!loading && !items.length" class="df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">
    {{ t('noResults') }}
  </div>
  <div v-else class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
    <RouterLink
      v-for="mod in items"
      :key="mod.id"
      :to="{ name: 'module-detail', params: { moduleId: mod.id } }"
      class="group relative overflow-hidden rounded-2xl p-5 flex flex-col justify-between gap-4 border transition-all min-h-[188px]"
      :class="coverUrls[mod.id]
        ? 'df-on-media border-white/15 hover:border-[var(--accent-border)] shadow-lg'
        : 'df-glass-panel border-[var(--border-subtle)] hover:border-[var(--accent-border)]'"
    >
      <template v-if="coverUrls[mod.id]">
        <img
          :src="coverUrls[mod.id]"
          :alt="mod.name"
          loading="lazy"
          class="pointer-events-none absolute inset-0 w-full h-full object-cover transition-transform duration-500 group-hover:scale-105"
        >
        <div
          class="pointer-events-none absolute inset-0 bg-gradient-to-t from-[var(--overlay-scrim-base)]/95 via-[var(--overlay-scrim-base)]/72 to-[var(--overlay-scrim-base)]/45"
          aria-hidden="true"
        />
      </template>
      <div
        v-else
        class="pointer-events-none absolute -right-3 -bottom-3 opacity-[0.06] text-[var(--accent-strong)]"
        aria-hidden="true"
      >
        <ScrollText v-if="mod.content_profile === 'adventure-module'" class="h-24 w-24 -rotate-12" />
        <Package v-else class="h-24 w-24 -rotate-12" />
      </div>

      <div class="relative z-10 space-y-2">
        <div class="flex items-start justify-between gap-2">
          <div class="min-w-0">
            <h3 class="df-display text-[16px] font-bold truncate" :class="coverUrls[mod.id] ? 'text-white drop-shadow-sm' : 'text-[var(--text-primary)]'">
              {{ mod.name }}
            </h3>
            <p class="text-[11px] font-mono truncate" :class="coverUrls[mod.id] ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">
              v{{ mod.version }} · {{ mod.id }}
            </p>
          </div>
          <div class="flex flex-wrap items-center justify-end gap-1.5 shrink-0">
            <span
              v-if="updateOf(mod.id)"
              data-testid="module-installed-update-badge"
              class="px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[10.5px] font-semibold font-mono text-[var(--warning)]"
            >
              v{{ mod.version }} → v{{ updateOf(mod.id)?.latest_version || updateOf(mod.id)?.version }}
            </span>
            <span
              class="px-2 py-0.5 rounded-full text-[10.5px] font-semibold shrink-0"
              :class="mod.enabled !== false
                ? (coverUrls[mod.id] ? 'bg-emerald-500/25 text-emerald-200 border border-emerald-400/35' : 'bg-[var(--success-soft)] text-[var(--success)]')
                : (coverUrls[mod.id] ? 'bg-black/45 text-slate-300 border border-white/15' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]')"
            >
              {{ mod.enabled !== false ? t('ready') : t('paused') }}
            </span>
          </div>
        </div>
        <p class="text-xs line-clamp-3 leading-relaxed" :class="coverUrls[mod.id] ? 'text-slate-100/90' : 'text-[var(--text-secondary)]'">
          {{ mod.description || t('noDescription') }}
        </p>
      </div>
      <div
        class="relative z-10 flex items-center justify-between gap-2 pt-3 border-t text-[11px] text-[var(--accent-strong)] font-semibold"
        :class="coverUrls[mod.id] ? 'border-white/15' : 'border-[var(--border-subtle)]'"
      >
        <span>{{ mod.adventure_count ? `${mod.adventure_count} ${t('adventuresLibrary')}` : t('modInstalledTab') }}</span>
        <div class="flex items-center gap-2 shrink-0">
          <DfButton
            v-if="updateOf(mod.id) && canApplyMarketVersion(updateOf(mod.id)!)"
            size="xs"
            variant="primary"
            data-testid="module-installed-update-btn"
            :loading="isBusy(mod.id)"
            :disabled="isBusy(mod.id)"
            @click.prevent.stop="emit('update', updateOf(mod.id)!)"
          >
            <CloudDownload class="h-3.5 w-3.5" />
            <span>{{ t('update') }}</span>
          </DfButton>
          <span class="inline-flex items-center gap-1">{{ t('open') }} <ArrowRight class="h-3.5 w-3.5" /></span>
        </div>
      </div>
      <div v-if="isBusy(mod.id)" class="relative z-10 space-y-1">
        <span class="text-[11px] font-medium" :class="coverUrls[mod.id] ? 'text-amber-200' : 'text-[var(--accent-strong)]'">
          {{ t('updateInProgress') }}
        </span>
        <DfProgressBar :label="t('updateInProgress')" />
      </div>
    </RouterLink>
  </div>
</template>
