<script setup lang="ts">
import StoreCover from './StoreCover.vue'
import { canApplyMarketVersion, isMarketVersionBlocked } from './marketActions'
import { localCompatBadgeClass, localCompatBadgeKey, localCompatStatus } from './marketCompat'
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { AlertTriangle, ArrowRight, CloudDownload, ExternalLink, Globe, Heart, Loader2, ShieldCheck, Star, Tag, User } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { normalizeLocale, useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { useToastStore } from '@/stores/useToastStore'
import type { ModuleMarketItem } from './api'
import ModuleMarketLanguagePreview from './ModuleMarketLanguagePreview.vue'

const props = defineProps<{
  installedUrl?: string
  item: ModuleMarketItem | null
  busy?: boolean
}>()

const emit = defineEmits<{
  close: []
  install: [item: ModuleMarketItem]
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const loadingHub = ref(false)
const actionBusy = ref('')
const readmeText = ref('')
const repoUrl = ref('')
const liked = ref(false)
const likesCount = ref(0)
const ownRating = ref<number | null>(null)
const ratingAvg = ref(0)
const ratingCount = ref(0)
const downloadsTotal = ref(0)

function shortRuleset(target: string): string {
  const s = String(target || '').trim()
  return s.includes(':') ? s.split(':').slice(1).join(':') : s
}

function pickSafeHttpUrl(...candidates: unknown[]): string {
  for (const candidate of candidates) {
    const raw = String(candidate || '').trim()
    if (/^https?:\/\//i.test(raw)) return raw
  }
  return ''
}

watch(
  () => props.item,
  async (item) => {
    readmeText.value = ''
    repoUrl.value = pickSafeHttpUrl(item?.repository_url, item?.homepage, item?.release_url)
    liked.value = false
    ownRating.value = null
    likesCount.value = Number(item?.stats?.likes || 0)
    ratingAvg.value = Number(item?.stats?.rating_average || item?.stars || 0)
    ratingCount.value = 0
    downloadsTotal.value = Number(item?.stats?.downloads_total || 0)
    if (!item?.id) return

    loadingHub.value = true
    try {
      const [detailRes, readmeRes, ratingsRes] = await Promise.allSettled([
        pluginsApi.hubDetail(item.id),
        pluginsApi.hubReadme(item.id),
        pluginsApi.hubRatings(item.id),
      ])
      if (props.item?.id !== item.id) return
      if (detailRes.status === 'fulfilled') {
        const d = detailRes.value as Record<string, unknown>
        const stats = (d.stats && typeof d.stats === 'object' ? d.stats : {}) as Record<string, unknown>
        if (typeof stats.downloads_total === 'number') downloadsTotal.value = stats.downloads_total
        if (typeof stats.likes === 'number') likesCount.value = stats.likes
        if (typeof stats.rating_average === 'number') ratingAvg.value = stats.rating_average
        if (typeof stats.rating_count === 'number') ratingCount.value = stats.rating_count
        if (typeof d.liked === 'boolean') liked.value = d.liked
        const nextRepoUrl = pickSafeHttpUrl(d.repository_url, d.homepage, d.release_url)
        if (nextRepoUrl) repoUrl.value = nextRepoUrl
      }
      if (readmeRes.status === 'fulfilled') {
        const rv = readmeRes.value
        const md = typeof rv.markdown === 'string' && rv.markdown.trim()
          ? rv.markdown
          : typeof rv.readme === 'string' && rv.readme.trim()
            ? rv.readme
            : typeof rv.content === 'string' && rv.content.trim()
              ? rv.content
              : ''
        readmeText.value = md
      }
      if (ratingsRes.status === 'fulfilled') {
        const r = ratingsRes.value as Record<string, unknown>
        const own = (r.own_rating as Record<string, unknown> | undefined)?.stars ?? r.user_rating ?? null
        ownRating.value = own === null || own === undefined ? null : Number(own)
        const summary = (r.summary || r.rating_summary) as Record<string, unknown> | undefined
        if (summary) {
          if (typeof summary.average === 'number') ratingAvg.value = summary.average
          if (typeof summary.count === 'number') ratingCount.value = summary.count
        }
      }
    } finally {
      if (props.item?.id === item.id) loadingHub.value = false
    }
  },
  { immediate: true },
)

const showLanguagePreview = computed(() => {
  const item = props.item
  if (!item || isMarketVersionBlocked(item)) return false
  const hasAdventure = item.content_profile === 'adventure-module' || (item.adventure_count ?? 0) > 0
  const langs = (item.languages || []).map(l => String(l || '').trim()).filter(Boolean)
  return hasAdventure && langs.length > 0 && !langs.some(language => normalizeLocale(language) === locale.value)
})
const renderedReadme = computed(() => {
  if (!readmeText.value && showLanguagePreview.value) return ''
  return renderMarkdown(readmeText.value || props.item?.description || t('noDescription'))
})

async function toggleLike() {
  if (!props.item?.id || actionBusy.value) return
  const next = !liked.value
  actionBusy.value = 'like'
  try {
    const res = await pluginsApi.likePlugin(props.item.id, next)
    liked.value = res.liked ?? next
    likesCount.value = res.likes_count ?? Math.max(0, likesCount.value + (next ? 1 : -1))
    toast.success(next ? t('likedSuccess') : t('hubUnlike'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = ''
  }
}

async function setRating(stars: number | null) {
  if (!props.item?.id || actionBusy.value) return
  actionBusy.value = 'rate'
  try {
    if (stars === null) {
      await pluginsApi.deletePluginRating(props.item.id)
      ownRating.value = null
      toast.success(t('hubClearRating'))
    } else {
      const res = await pluginsApi.ratePlugin(props.item.id, stars)
      ownRating.value = stars
      const summary = res.summary as Record<string, unknown> | undefined
      if (summary) {
        if (typeof summary.average === 'number') ratingAvg.value = summary.average
        if (typeof summary.count === 'number') ratingCount.value = summary.count
      }
      toast.success(`★ ${stars}`)
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = ''
  }
}
</script>

<template>
  <DfModal :open="Boolean(item)" :title="item?.name || ''" width="max-w-3xl" @close="emit('close')">
    <div v-if="item" class="space-y-4 text-xs">
      <StoreCover class="rounded-xl" :row="item" :installed-url="installedUrl" />
      <!-- Badges & Telemetry -->
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <span
            v-if="item.trust_level === 'official' || item.trust_level === 'verified'"
            class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-strong)] font-semibold"
          >
            <ShieldCheck class="h-3.5 w-3.5" />
            <span>{{ item.trust_level }}</span>
          </span>
          <span class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-2)] font-mono text-[var(--text-secondary)]">
            v{{ item.latest_version || item.version }}
          </span>
          <span
            v-if="item.installed && item.update_available"
            data-testid="module-detail-update-badge"
            class="px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[var(--warning)] font-semibold font-mono text-[10.5px]"
          >
            {{ item.installed_version && (item.latest_version || item.version) && item.installed_version !== (item.latest_version || item.version)
              ? `v${item.installed_version} → v${item.latest_version || item.version}`
              : t('updateAvailable') }}
          </span>
          <span v-if="item.author" class="inline-flex items-center gap-1 text-[var(--text-muted)]">
            <User class="h-3.5 w-3.5" />{{ item.author }}
          </span>
          <span class="inline-flex items-center gap-1 text-[var(--text-secondary)] font-mono">
            <CloudDownload class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ downloadsTotal }}
          </span>
          <span class="inline-flex items-center gap-1 text-rose-400 font-mono">
            <Heart class="h-3.5 w-3.5" />{{ likesCount }}
          </span>
          <span class="inline-flex items-center gap-1 text-[var(--accent-strong)] font-mono">
            <Star class="h-3.5 w-3.5" />{{ ratingAvg ? ratingAvg.toFixed(1) : '—' }}<template v-if="ratingCount"> ({{ ratingCount }})</template>
          </span>
        </div>
      </div>

      <!-- Interactive Like & Star Rating Bar -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-[var(--text-muted)]">{{ t('hubRateAction') }}:</span>
          <div class="inline-flex items-center gap-0.5">
            <button
              v-for="s in [1, 2, 3, 4, 5]"
              :key="s"
              type="button"
              :disabled="actionBusy === 'rate'"
              class="h-9 w-9 sm:h-7 sm:w-7 rounded-md grid place-items-center cursor-pointer transition-colors hover:bg-[var(--bg-hover)]"
              :class="(ownRating || 0) >= s ? 'text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
              :aria-label="`${s}★`"
              @click="setRating(s)"
            >
              <Star class="h-4 w-4" :fill="(ownRating || 0) >= s ? 'currentColor' : 'none'" />
            </button>
          </div>
          <button
            v-if="ownRating !== null"
            type="button"
            class="text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] underline cursor-pointer"
            @click="setRating(null)"
          >
            {{ t('hubClearRating') }}
          </button>
        </div>

        <DfButton size="xs" :variant="liked ? 'accent-soft' : 'outline'" :loading="actionBusy === 'like'" @click="toggleLike">
          <Heart class="h-3.5 w-3.5" :fill="liked ? 'currentColor' : 'none'" />
          <span>{{ liked ? t('hubUnlike') : t('hubLikeAction') }} ({{ likesCount }})</span>
        </DfButton>
      </div>

      <!-- Compatibility / Verification Warning -->
      <div
        v-if="isMarketVersionBlocked(item)"
        class="rounded-xl border border-[var(--warning)]/45 bg-[var(--warning-soft)] px-3.5 py-2.5 flex items-start gap-2 text-[var(--warning)]"
      >
        <AlertTriangle class="h-4 w-4 shrink-0 mt-0.5" />
        <span>{{ item.verification_error || t(item.needs_core_update ? 'modNeedsCoreUpdate' : 'unavailable') }}</span>
      </div>

      <!-- Read-only Local Compatibility & Source -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 px-3.5 py-2.5 space-y-1.5 text-[11px]" data-testid="module-detail-compat">
        <div class="flex flex-wrap items-center gap-2">
          <span class="px-2 py-0.5 rounded font-semibold" :class="localCompatBadgeClass(localCompatStatus(item))">
            {{ t(localCompatBadgeKey(localCompatStatus(item))) }}
          </span>
          <span v-if="item.source_id" class="font-mono text-[var(--text-secondary)]">
            {{ t('modCompatSourceLabel') }}: {{ item.source_id }}
          </span>
        </div>
        <p v-if="item.local_compatibility?.missing_runtimes?.length" class="text-[var(--danger)] font-mono">
          {{ t('modCompatMissingRuntimes', { list: item.local_compatibility.missing_runtimes.join(', ') }) }}
        </p>
        <p v-if="item.local_compatibility?.incompatible_runtimes?.length" class="text-[var(--danger)] font-mono">
          {{ item.local_compatibility.incompatible_runtimes.map(r => `${r.id} (${r.installed_version} < ${r.minimum_version})`).join(', ') }}
        </p>
        <p v-if="localCompatStatus(item) === 'unknown'" class="text-[var(--text-muted)]">
          {{ t('modCompatDeclaredTagsHint') }}
        </p>
      </div>

      <!-- Ruleset Targets, Languages & Tags -->
      <div v-if="item.ruleset_targets?.length || item.languages?.length || item.tags?.length" class="flex flex-wrap items-center gap-2">
        <span
          v-for="rt in item.ruleset_targets || []"
          :key="rt"
          class="px-2 py-0.5 rounded-md bg-[var(--accent-soft)] border border-[var(--accent-border)]/50 font-mono text-[11px] text-[var(--accent-strong)]"
        >
          {{ shortRuleset(rt) }}
        </span>
        <span
          v-for="lang in item.languages || []"
          :key="lang"
          class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]"
        >
          <Globe class="h-3 w-3" />{{ lang }}
        </span>
        <span
          v-for="tag in item.tags || []"
          :key="tag"
          class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]"
        >
          <Tag class="h-2.5 w-2.5" />{{ tag }}
        </span>
      </div>

      <ModuleMarketLanguagePreview v-if="showLanguagePreview" :key="item.id" :item="item" />

      <!-- Full Markdown README -->
      <section v-if="renderedReadme || (loadingHub && !showLanguagePreview)" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-4 space-y-2">
        <div class="flex items-center justify-between text-[11px] font-semibold text-[var(--text-muted)]">
          <span>README</span>
          <span v-if="loadingHub" class="inline-flex items-center gap-1"><Loader2 class="h-3 w-3 animate-spin" />{{ t('loading') }}</span>
        </div>
        <div class="df-prose text-[13px] md:max-h-[38vh] md:overflow-y-auto pr-1" v-html="renderedReadme" />
      </section>

      <div v-if="busy && item" class="space-y-1">
        <span class="text-[11px] font-medium text-[var(--accent-strong)]">
          {{ t(item.installed && item.update_available ? 'updateInProgress' : 'installInProgress') }}
        </span>
        <DfProgressBar :label="t(item.installed && item.update_available ? 'updateInProgress' : 'installInProgress')" />
      </div>

      <div class="text-[11px] font-mono text-[var(--text-muted)]">ID: {{ item.id }}</div>
    </div>

    <template #footer>
      <a
        v-if="repoUrl"
        :href="repoUrl"
        target="_blank"
        rel="noopener noreferrer"
        data-testid="module-market-open-repo"
        class="inline-flex items-center justify-center gap-2 h-10 px-4 rounded-xl text-[14px] font-medium transition-all select-none whitespace-nowrap border bg-[var(--glass-bg)] text-[var(--text-secondary)] border-[var(--border-default)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] hover:bg-[var(--bg-hover)]"
      >
        <ExternalLink class="h-4 w-4 shrink-0" />
        <span>{{ t('openRepository') }}</span>
      </a>
      <RouterLink v-if="item?.installed" :to="{ name: 'module-detail', params: { moduleId: item.id } }" @click="emit('close')">
        <DfButton variant="outline"><span>{{ t('open') }}</span><ArrowRight class="h-4 w-4" /></DfButton>
      </RouterLink>
      <DfButton
        v-if="item"
        variant="primary"
        :loading="busy"
        :disabled="busy || !canApplyMarketVersion(item)"
        @click="emit('install', item)"
      >
        <CloudDownload class="h-4 w-4" />
        <span>{{ item.installed ? (item.update_available ? t('update') : t('installed')) : t('install') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
