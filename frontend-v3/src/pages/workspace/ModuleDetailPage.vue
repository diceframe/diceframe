<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  CloudDownload,
  Copy,
  FileCode2,
  Package,
  Play,
  Power,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  Trash2,
} from 'lucide-vue-next'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import ModuleForkReviewModal from './ModuleForkReviewModal.vue'
import { modulesFeatureApi, type ModuleDetail } from '@/features/modules/api'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import { pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const moduleId = computed(() => String(route.params.moduleId || ''))
const detail = ref<ModuleDetail | null>(null)
const compatibility = ref<{ blockers: string[]; warnings: string[] } | null>(null)
const usages = ref<Array<{ adventure_id: string; games: Array<{ game_key: string; run_id: string }> }>>([])
const resources = ref<Array<Record<string, unknown>>>([])
const readmeMarkdown = ref('')
const coverUrl = ref('')
const loading = ref(false)
const busy = ref(false)

// Readable Lorebook preview
const lorebookPreview = ref<{ name: string; entries: Array<Record<string, unknown>>; hiddenCount: number } | null>(null)
// Resource Reader & Reviewed Fork modal
const activeResource = ref<{ path: string; selector: unknown; kind?: string; content: string } | null>(null)
const forkReviewSelector = ref<unknown | null>(null)

const adventures = computed(() => detail.value?.adventures || [])
const lorebooks = computed(() => detail.value?.lorebooks || [])
const boundGames = computed(() => detail.value?.bound_games || [])
const isDisabled = computed(() => detail.value?.enabled === false || detail.value?.status === 'disabled')

function actionBlockedReason(action: 'disable' | 'uninstall' | 'update'): string {
  const guard = detail.value?.actions?.[action]
  return guard && !guard.allowed ? guard.reason || t('modBoundGamesTitle') : ''
}

async function load() {
  if (!moduleId.value) return
  loading.value = true
  try {
    const [d, c, u, r, docRes] = await Promise.allSettled([
      modulesFeatureApi.detail(moduleId.value),
      modulesFeatureApi.compatibility(moduleId.value),
      modulesFeatureApi.usages(moduleId.value),
      modulesFeatureApi.listResources(moduleId.value),
      pluginsApi.docs(moduleId.value).catch(() => pluginsApi.hubReadme(moduleId.value)),
    ])
    if (d.status === 'fulfilled') {
      detail.value = d.value.module || null
      if (detail.value?.cover) {
        const path = `/modules/${encodeURIComponent(detail.value.id)}/cover?v=${encodeURIComponent(detail.value.version || '1')}`
        void resolveAuthBlobUrl(path).then((url) => { coverUrl.value = url }).catch(() => { coverUrl.value = '' })
      } else {
        coverUrl.value = ''
      }
    } else toast.error(errorMessage(d.reason))
    if (c.status === 'fulfilled') {
      compatibility.value = { blockers: c.value.blockers || [], warnings: c.value.warnings || [] }
    }
    if (u.status === 'fulfilled') usages.value = u.value.usages || []
    if (r.status === 'fulfilled') resources.value = r.value.resources || []
    if (docRes.status === 'fulfilled') {
      const rec = docRes.value as Record<string, unknown>
      const pick = [rec.markdown, rec.docs, rec.readme, rec.content].find(v => typeof v === 'string' && v.trim())
      readmeMarkdown.value = typeof pick === 'string' ? pick : ''
    } else {
      readmeMarkdown.value = ''
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

async function toggleEnabled() {
  if (!detail.value) return
  busy.value = true
  try {
    if (isDisabled.value) await modulesFeatureApi.enable(moduleId.value)
    else await modulesFeatureApi.disable(moduleId.value)
    toast.success(t('saved'))
    await load()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function updateMod() {
  busy.value = true
  try {
    await modulesFeatureApi.update(moduleId.value)
    toast.success(t('saved'))
    await load()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function uninstallMod() {
  const ok = await toast.confirm({ title: t('delete'), content: String(detail.value?.name || moduleId.value), danger: true })
  if (!ok) return
  busy.value = true
  try {
    await modulesFeatureApi.uninstall(moduleId.value, false)
    toast.success(t('deleted'))
    void router.push('/modules')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function openLorebook(lb: NonNullable<ModuleDetail['lorebooks']>[number]) {
  const key = lb.key || lb.id
  if (!key) return
  try {
    const res = await modulesFeatureApi.lorebookContent(moduleId.value, key)
    const body = res.content || res
    lorebookPreview.value = {
      name: body.name || lb.name || key,
      entries: body.entries || [],
      hiddenCount: Number(body.hidden_entries ?? body.hidden_count ?? 0),
    }
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function openResource(resItem: Record<string, unknown>) {
  const path = String(resItem.path || resItem.key || resItem.name || '')
  const selector = resItem.selector ?? { kind: resItem.kind, key: resItem.key || resItem.path || resItem.name }
  if (!path && !resItem.selector) return
  try {
    const res = await modulesFeatureApi.readResource(moduleId.value, selector)
    const content = typeof res.content === 'string' ? res.content : JSON.stringify(res.content ?? res.resource ?? res, null, 2)
    activeResource.value = { path: path || String(resItem.kind || ''), selector, kind: String(resItem.kind || ''), content }
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function openForkReview() {
  if (!activeResource.value) return
  forkReviewSelector.value = activeResource.value.selector
  activeResource.value = null
}

onMounted(load)
</script>

<template>
  <DfPageShell
    eyebrow="CONTENT PACK"
    :title="String(detail?.name || moduleId)"
    :subtitle="detail?.version ? `v${detail.version}${detail.author ? ` · ${detail.author}` : ''}` : ''"
  >
    <template #leading>
      <DfButton size="icon" variant="outline" @click="router.push('/modules')">
        <ArrowLeft class="h-4 w-4" />
      </DfButton>
    </template>
    <template #actions>
      <DfButton size="sm" variant="accent-soft" @click="router.push({ path: '/create', query: { module_id: moduleId } })">
        <Play class="h-4 w-4" />
        <span>{{ t('modFreeLaunch') }}</span>
      </DfButton>
      <DfButton
        size="sm"
        variant="outline"
        :loading="busy"
        :disabled="Boolean(actionBlockedReason('update'))"
        :title="actionBlockedReason('update')"
        @click="updateMod"
      >
        <CloudDownload class="h-4 w-4" />
        <span>{{ t('modUpdateAll') }}</span>
      </DfButton>
      <DfButton
        size="sm"
        variant="outline"
        :loading="busy"
        :disabled="!isDisabled && Boolean(actionBlockedReason('disable'))"
        :title="actionBlockedReason('disable')"
        @click="toggleEnabled"
      >
        <Power class="h-4 w-4" />
        <span>{{ isDisabled ? t('resume') : t('pause') }}</span>
      </DfButton>
      <DfButton
        size="sm"
        variant="danger"
        :loading="busy"
        :disabled="Boolean(actionBlockedReason('uninstall'))"
        :title="actionBlockedReason('uninstall')"
        @click="uninstallMod"
      >
        <Trash2 class="h-4 w-4" />
        <span>{{ t('delete') }}</span>
      </DfButton>
      <DfButton size="sm" :loading="loading" @click="load"><RefreshCw class="h-4 w-4" /></DfButton>
    </template>

    <!-- Module Cover Hero Banner (when pack ships assets/ cover) -->
    <section
      v-if="coverUrl && detail"
      class="df-on-media relative overflow-hidden rounded-2xl border border-white/15 min-h-[180px] p-6 flex items-end shadow-lg"
    >
      <img :src="coverUrl" :alt="detail.name" class="pointer-events-none absolute inset-0 w-full h-full object-cover">
      <div class="pointer-events-none absolute inset-0 bg-gradient-to-t from-[var(--overlay-scrim-base)]/92 via-[var(--overlay-scrim-base)]/55 to-transparent" aria-hidden="true" />
      <div class="relative z-10 space-y-1 max-w-2xl">
        <h2 class="df-display text-xl font-bold text-white drop-shadow-sm">{{ detail.name }}</h2>
        <p v-if="detail.description" class="text-xs text-slate-100/90 leading-relaxed line-clamp-3">{{ detail.description }}</p>
      </div>
    </section>

    <!-- Compatibility & Bound Saves Guard Banner -->
    <section v-if="compatibility && (compatibility.blockers.length || compatibility.warnings.length)" class="rounded-2xl border border-[var(--warning)]/45 bg-[var(--warning-soft)] p-4 space-y-2 text-xs">
      <div class="flex items-center justify-between gap-2">
        <strong class="inline-flex items-center gap-1.5 text-[var(--warning)]">
          <AlertTriangle class="h-4 w-4" />
          {{ t('modCompatibilityTitle') }}
        </strong>
        <DfButton size="xs" variant="outline" @click="router.push('/plugins')">{{ t('settingsSectionPlugins') }}</DfButton>
      </div>
      <ul v-if="compatibility.blockers.length" class="list-disc pl-5 text-[var(--danger)] space-y-0.5">
        <li v-for="(b, i) in compatibility.blockers" :key="i">{{ b }}</li>
      </ul>
      <ul v-if="compatibility.warnings.length" class="list-disc pl-5 text-[var(--text-secondary)] space-y-0.5">
        <li v-for="(w, i) in compatibility.warnings" :key="i">{{ w }}</li>
      </ul>
    </section>

    <section v-if="boundGames.length || usages.length" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2 text-xs">
      <strong class="inline-flex items-center gap-1.5 text-[var(--text-primary)]">
        <ShieldCheck class="h-4 w-4 text-[var(--accent-strong)]" />
        {{ t('modBoundGamesTitle') }} ({{ boundGames.length || usages.reduce((acc, u) => acc + u.games.length, 0) }})
      </strong>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="g in boundGames"
          :key="g.game_key"
          type="button"
          class="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] font-mono text-[11px] text-[var(--accent-strong)] hover:border-[var(--accent-border)] cursor-pointer"
          @click="router.push({ name: 'play', query: { game: g.game_key } })"
        >
          {{ g.game_key }}
        </button>
      </div>
    </section>

    <section v-if="readmeMarkdown" class="df-glass-panel rounded-2xl p-5 space-y-2.5">
      <h2 class="df-display text-base font-bold text-[var(--text-primary)] inline-flex items-center gap-2">
        <BookOpen class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>README</span>
      </h2>
      <div class="df-prose text-[13px] max-h-[360px] overflow-y-auto pr-1" v-html="renderMarkdown(readmeMarkdown)" />
    </section>

    <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <!-- Adventures with Direct Deep-Link Launch -->
      <section class="df-glass-panel rounded-2xl p-5 space-y-3">
        <h2 class="df-display text-base font-bold text-[var(--text-primary)] inline-flex items-center gap-2">
          <ScrollText class="h-4 w-4 text-[var(--accent-strong)]" />
          {{ t('adventuresLibrary') }} ({{ adventures.length }})
        </h2>
        <p v-if="!adventures.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-for="(adv, i) in adventures" :key="i" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 flex items-start justify-between gap-3">
          <div class="min-w-0">
            <strong class="block text-sm font-semibold text-[var(--text-primary)]">{{ adv.name || adv.adventure_id }}</strong>
            <p v-if="adv.summary" class="text-xs text-[var(--text-muted)] mt-1">{{ adv.summary }}</p>
          </div>
          <DfButton
            size="xs"
            variant="primary"
            class="shrink-0"
            @click="router.push({ path: '/create', query: { module_id: moduleId, adventure_id: adv.adventure_id } })"
          >
            <Play class="h-3 w-3" />
            <span>{{ t('modLaunchAdventure') }}</span>
          </DfButton>
        </div>
      </section>

      <!-- Readable Lorebooks Viewer -->
      <section class="df-glass-panel rounded-2xl p-5 space-y-3">
        <h2 class="df-display text-base font-bold text-[var(--text-primary)] inline-flex items-center gap-2">
          <BookOpen class="h-4 w-4 text-[var(--accent-strong)]" />
          {{ t('lorebook') }} ({{ lorebooks.length }})
        </h2>
        <p v-if="!lorebooks.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <button
          v-for="(lb, i) in lorebooks"
          :key="i"
          type="button"
          class="w-full text-left rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] p-3.5 flex items-center justify-between gap-2 cursor-pointer"
          @click="openLorebook(lb)"
        >
          <div class="min-w-0">
            <strong class="block text-sm font-semibold text-[var(--text-primary)] truncate">{{ lb.name || lb.id }}</strong>
            <span v-if="lb.description" class="text-xs text-[var(--text-muted)] line-clamp-1">{{ lb.description }}</span>
          </div>
          <span class="text-[11px] font-mono text-[var(--accent-strong)] shrink-0">{{ lb.entry_count ?? '' }}</span>
        </button>

        <div v-if="lorebookPreview" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-1)] p-3.5 space-y-2 text-xs max-h-64 overflow-y-auto">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <strong class="text-[var(--accent-strong)]">{{ lorebookPreview.name }} ({{ lorebookPreview.entries.length }})</strong>
            <span v-if="lorebookPreview.hiddenCount > 0" class="px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[var(--warning)] text-[10.5px] font-medium">
              {{ t('modHiddenEntriesCount', { count: lorebookPreview.hiddenCount }) }}
            </span>
          </div>
          <article v-for="(ent, idx) in lorebookPreview.entries.slice(0, 20)" :key="idx" class="rounded-lg bg-[var(--bg-surface-2)] p-2.5 space-y-0.5">
            <strong class="text-[var(--text-primary)]">{{ ent.title || ent.name || ent.id }}</strong>
            <p class="text-[var(--text-secondary)] line-clamp-3">{{ ent.content }}</p>
          </article>
        </div>
      </section>
    </div>

    <!-- Package Resource Browser & Fork -->
    <section v-if="resources.length" class="df-glass-panel rounded-2xl p-5 space-y-3">
      <h3 class="df-display text-base font-bold text-[var(--text-primary)] inline-flex items-center gap-2">
        <Package class="h-4 w-4 text-[var(--accent-strong)]" />
        {{ t('modResourcesTitle') }} ({{ resources.length }})
      </h3>
      <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5 text-xs">
        <button
          v-for="(resItem, i) in resources"
          :key="i"
          type="button"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] hover:border-[var(--accent-border)] px-3 py-2.5 flex items-center gap-2 text-left cursor-pointer"
          @click="openResource(resItem)"
        >
          <FileCode2 class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <span class="font-mono truncate flex-1">{{ resItem.path || resItem.title || resItem.name }}</span>
        </button>
      </div>
    </section>

    <!-- Resource Preview + Fork to Local Copy Modal -->
    <DfModal :open="Boolean(activeResource)" :title="activeResource?.path || ''" width="max-w-2xl" @close="activeResource = null">
      <pre v-if="activeResource" class="max-h-[55vh] overflow-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/75 p-3.5 font-mono text-xs text-[var(--text-secondary)] whitespace-pre-wrap">{{ activeResource.content }}</pre>
      <template #footer>
        <DfButton variant="ghost" @click="activeResource = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" @click="openForkReview">
          <Copy class="h-3.5 w-3.5" />
          <span>{{ t('modForkAction') }}</span>
        </DfButton>
      </template>
    </DfModal>

    <ModuleForkReviewModal
      :open="Boolean(forkReviewSelector)"
      :module-id="moduleId"
      :selector="forkReviewSelector"
      @close="forkReviewSelector = null"
      @saved="load"
    />
  </DfPageShell>
</template>
