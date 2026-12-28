<script setup lang="ts">
import { computed } from 'vue'
import { AlertTriangle, CloudDownload, ExternalLink, Heart, Puzzle, Star } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'

export interface HubDetailPayload {
  id: string
  name?: string
  version?: string
  latest_version?: string
  installed?: boolean
  installed_version?: string
  installable?: boolean
  has_update?: boolean
  needs_core_update?: boolean
  min_app_version?: string
  verification_error?: string
  plugin_type?: string
  category?: string
  description?: string
  readme?: string
  author?: unknown
  license?: string
  repository_url?: string
  homepage?: string
  liked?: boolean
  own_rating?: number | null
  stats?: {
    downloads_total?: number
    downloads_30d?: number
    installs_total?: number
    likes?: number
    rating_average?: number
    rating_count?: number
  }
  rating_summary?: {
    average?: number
    count?: number
    distribution?: Record<string, number>
  }
  security?: {
    install_allowed?: boolean
    blocking_reasons?: string[]
  }
}

const props = defineProps<{
  item: HubDetailPayload | null
  loading?: boolean
  busy?: string
  pluginTypeLabel: (raw?: string) => string
}>()

const emit = defineEmits<{
  close: []
  install: [item: HubDetailPayload]
  rate: [id: string, stars: number | null]
  toggleLike: [id: string, nextLiked: boolean]
}>()

const { t } = useAppLocale()

const displayVersion = computed(() => props.item?.latest_version || props.item?.version || '-')
const installDisabled = computed(() => Boolean(
  !props.item
  || props.busy === props.item.id
  || props.item.installable === false
  || props.item.needs_core_update
  || props.item.verification_error
  || props.item.security?.install_allowed === false,
))

const authorText = computed(() => {
  const a = props.item?.author
  if (typeof a === 'string' && a.trim()) return a.trim()
  if (a && typeof a === 'object') {
    const rec = a as Record<string, unknown>
    for (const k of ['name', 'login', 'id']) {
      if (typeof rec[k] === 'string' && String(rec[k]).trim()) return String(rec[k]).trim()
    }
  }
  return '-'
})

const repoUrl = computed(() => {
  const raw = String(props.item?.repository_url || props.item?.homepage || '').trim()
  return /^https?:\/\//i.test(raw) ? raw : ''
})

const renderedReadme = computed(() => {
  const raw = props.item?.readme
  const text = typeof raw === 'string' && raw.trim()
    ? raw
    : typeof props.item?.description === 'string' && props.item.description.trim()
      ? props.item.description
      : t('noDescription')
  return renderMarkdown(text)
})

const ratingAvg = computed(() => {
  const val = props.item?.rating_summary?.average ?? props.item?.stats?.rating_average ?? 0
  return Number.isFinite(Number(val)) ? Number(val).toFixed(1) : '0.0'
})

const ratingCount = computed(() => props.item?.rating_summary?.count ?? props.item?.stats?.rating_count ?? 0)
const distribution = computed(() => props.item?.rating_summary?.distribution || null)
</script>

<template>
  <DfModal :open="Boolean(item)" :title="String(item?.name || item?.id || '')" width="max-w-3xl" @close="emit('close')">
    <div v-if="item" class="space-y-4 text-xs">
      <!-- Hero -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-start gap-3 min-w-0 flex-1">
          <span class="h-10 w-10 rounded-xl bg-[var(--accent-soft)] text-[var(--accent-strong)] grid place-items-center shrink-0">
            <Puzzle class="h-5 w-5" />
          </span>
          <div class="min-w-0 space-y-1">
            <div class="flex flex-wrap items-center gap-2">
              <strong class="text-sm font-bold text-[var(--text-primary)] truncate">{{ item.name || item.id }}</strong>
              <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[10.5px]">v{{ displayVersion }}</span>
              <span
                v-if="item.installed && item.has_update"
                class="px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[var(--warning)] font-semibold text-[10.5px]"
              >
                {{ item.installed_version && displayVersion !== '-' && item.installed_version !== displayVersion
                  ? `v${item.installed_version} → v${displayVersion}`
                  : t('updateAvailable') }}
              </span>
              <span v-if="item.plugin_type || item.category" class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] text-[10.5px]">
                {{ pluginTypeLabel(item.plugin_type || item.category) }}
              </span>
            </div>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ item.description || t('noDescription') }}</p>
            <p v-if="item.needs_core_update" class="text-[11px] text-[var(--warning)]">
              {{ t('pluginNeedsCoreUpdate', { version: item.min_app_version || '' }) }}
            </p>
            <p v-else-if="item.verification_error" class="text-[11px] text-[var(--warning)]">
              {{ item.verification_error }}
            </p>
          </div>
        </div>
        <DfButton
          v-if="!item.installed || item.has_update"
          size="sm"
          variant="primary"
          :disabled="installDisabled"
          :loading="busy === item.id"
          @click="emit('install', item)"
        >
          <CloudDownload class="h-3.5 w-3.5" />
          <span>{{ item.installed ? t('update') : t('install') }}</span>
        </DfButton>
        <DfButton v-else size="sm" variant="outline" disabled>{{ t('installed') }}</DfButton>
      </div>

      <div v-if="busy === item.id" class="space-y-1">
        <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t(item.installed ? 'updateInProgress' : 'installInProgress') }}</span>
        <DfProgressBar :label="t(item.installed ? 'updateInProgress' : 'installInProgress')" />
      </div>

      <!-- Security Block Notice -->
      <div v-if="item.security?.install_allowed === false" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-3 flex items-start gap-2 text-[var(--danger)]">
        <AlertTriangle class="h-4 w-4 shrink-0 mt-0.5" />
        <div>
          <strong class="block">{{ t('hubInstallBlocked') }}</strong>
          <p class="text-[11px]">{{ (item.security.blocking_reasons || []).join(' · ') }}</p>
        </div>
      </div>

      <!-- Two-column Metadata + README -->
      <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
        <aside class="space-y-3">
          <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2.5">
            <h4 class="font-semibold text-[var(--text-primary)]">{{ t('hubStatistics') }}</h4>
            <div class="grid grid-cols-2 gap-2 text-center">
              <div class="rounded-lg bg-[var(--bg-surface-2)] p-2">
                <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('hubDownloads') }}</div>
                <strong class="text-sm font-mono">{{ item.stats?.downloads_total ?? 0 }}</strong>
              </div>
              <div class="rounded-lg bg-[var(--bg-surface-2)] p-2">
                <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('hubRatingAverage') }}</div>
                <strong class="text-sm font-mono">{{ ratingAvg }}</strong>
              </div>
              <div class="rounded-lg bg-[var(--bg-surface-2)] p-2">
                <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('hubLikes') }}</div>
                <strong class="text-sm font-mono">{{ item.stats?.likes ?? 0 }}</strong>
              </div>
              <div class="rounded-lg bg-[var(--bg-surface-2)] p-2">
                <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('hubRatingCount') }}</div>
                <strong class="text-sm font-mono">{{ ratingCount }}</strong>
              </div>
            </div>

            <div v-if="distribution" class="flex flex-wrap gap-1.5 text-[10.5px] text-[var(--text-muted)]">
              <span v-for="s in [5, 4, 3, 2, 1]" :key="s" class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] font-mono">
                {{ s }}★ {{ distribution[String(s)] ?? 0 }}
              </span>
            </div>

            <div class="pt-2 border-t border-[var(--border-subtle)] space-y-2">
              <DfButton
                size="xs"
                :variant="item.liked ? 'accent-soft' : 'outline'"
                class="w-full"
                :loading="busy === `like:${item.id}`"
                @click="emit('toggleLike', item.id, !item.liked)"
              >
                <Heart class="h-3.5 w-3.5" :class="item.liked ? 'fill-current text-[var(--danger)]' : 'text-[var(--danger)]'" />
                <span>{{ item.liked ? t('hubUnlike') : t('hubLike') }}</span>
              </DfButton>
              <div class="flex items-center justify-between gap-1">
                <span class="text-[11px] text-[var(--text-muted)]">{{ t('hubYourRating') }}</span>
                <div class="flex items-center gap-0.5">
                  <button
                    v-for="n in 5"
                    :key="n"
                    type="button"
                    class="h-9 w-9 sm:h-7 sm:w-7 rounded-md grid place-items-center cursor-pointer transition-transform hover:scale-110"
                    :class="Number(item.own_rating || 0) >= n ? 'text-amber-400' : 'text-[var(--text-muted)]'"
                    :aria-label="`${n}★`"
                    @click="emit('rate', item.id, n)"
                  >
                    <Star class="h-3.5 w-3.5" :class="Number(item.own_rating || 0) >= n ? 'fill-current' : ''" />
                  </button>
                  <button
                    v-if="item.own_rating"
                    type="button"
                    class="ml-1 text-[10.5px] text-[var(--text-muted)] hover:text-[var(--danger)] underline cursor-pointer"
                    @click="emit('rate', item.id, null)"
                  >
                    {{ t('hubClearRating') }}
                  </button>
                </div>
              </div>
            </div>
          </section>

          <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-1.5">
            <h4 class="font-semibold text-[var(--text-primary)]">{{ t('hubBasicInfo') }}</h4>
            <dl class="space-y-1 text-[11px]">
              <div class="flex justify-between gap-2"><dt class="text-[var(--text-muted)]">{{ t('author') }}</dt><dd class="truncate">{{ authorText }}</dd></div>
              <div class="flex justify-between gap-2"><dt class="text-[var(--text-muted)]">ID</dt><dd class="font-mono truncate">{{ item.id }}</dd></div>
              <div class="flex justify-between gap-2"><dt class="text-[var(--text-muted)]">{{ t('hubLicenseLabel') }}</dt><dd class="truncate">{{ item.license || '-' }}</dd></div>
            </dl>
            <a
              v-if="repoUrl"
              :href="repoUrl"
              target="_blank"
              rel="noopener noreferrer"
              class="mt-2 inline-flex w-full items-center justify-center gap-1.5 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--accent-strong)] hover:border-[var(--accent-border)] font-medium"
            >
              <ExternalLink class="h-3.5 w-3.5" />
              <span>{{ t('openRepository') }}</span>
            </a>
          </section>
        </aside>

        <main class="md:col-span-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4">
          <div v-if="loading" class="py-10 text-center text-[var(--text-muted)]">{{ t('loading') }}</div>
          <div v-else class="df-prose text-xs md:max-h-[55vh] md:overflow-y-auto" v-html="renderedReadme" />
        </main>
      </div>
    </div>
    <template #footer>
      <DfButton size="sm" variant="ghost" @click="emit('close')">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
