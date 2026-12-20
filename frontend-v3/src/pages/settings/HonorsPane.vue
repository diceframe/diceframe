<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ChevronDown, ChevronLeft, ChevronRight, Copy, ExternalLink, KeyRound, Lock, RefreshCw, Sparkles, Star, Trash2, Trophy } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import BadgeInspectModal from '@/features/honors/BadgeInspectModal.vue'
import { systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import {
  buildBadgeFrontSvg,
  resolveLocalizedText,
  type HonorsActiveCredential,
  type HonorsBadgeDefinition,
  type HonorsPublicCampaign,
  type HonorsStateResponse,
  type HonorsWallItem,
  type HonorsWallResponse,
} from '@/features/honors/badgeArtwork'
import { copyToClipboard } from '@/lib/browser'
import { useHonorsDisplay } from '@/composables/useHonorsDisplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const { locale, t } = useAppLocale()
const toast = useToastStore()
const { showHonorsInPlay: showInPlay, setShowHonorsInPlay, syncHonorsDisplay } = useHonorsDisplay()

const loading = ref(false)
const busy = ref(false)
const stateData = ref<HonorsStateResponse | null>(null)
const wallData = ref<HonorsWallResponse | null>(null)
const honorToken = ref('')
const tokenEditorOpen = ref(false)
const showcaseFilter = ref<'all' | 'owned' | string>('all')
const wallSearch = ref('')
const wallBadgeFilter = ref('')
const wallPage = ref(1)
const WALL_LIMIT = 24

const inspecting = ref<HonorsBadgeDefinition | null>(null)
const cardTilts = ref<Record<string, { rx: number; ry: number; lx: number; ly: number }>>({})
const heroTilt = ref({ rx: 0, ry: 0 })

const active = computed<HonorsActiveCredential | null>(() => stateData.value?.active || null)
const ownedSet = computed(() => new Set(active.value?.badges || []))
const redeemUrl = computed(() => stateData.value?.redeem_url || 'https://diceframe.com/redeem')
const campaigns = computed<HonorsPublicCampaign[]>(() => wallData.value?.campaigns || [])

const catalog = computed<HonorsBadgeDefinition[]>(() => {
  const fromState = stateData.value?.catalog || []
  const fromWall = wallData.value?.catalog || []
  const merged = new Map<string, HonorsBadgeDefinition>()
  for (const b of [...fromState, ...fromWall]) merged.set(b.id, b)
  for (const bid of active.value?.badges || []) {
    if (!merged.has(bid)) {
      merged.set(bid, { id: bid, category: 'milestone', shape: 'coin', wall_mode: 'listed', theme: 'bronze', name: { 'zh-CN': bid, en: bid } })
    }
  }
  return [...merged.values()]
    .filter(b => !b.hide_when_locked || ownedSet.value.has(b.id))
    .sort((a, b) => Number(ownedSet.value.has(b.id)) - Number(ownedSet.value.has(a.id)))
})

const catalogById = computed(() => new Map(catalog.value.map(b => [b.id, b])))
const featuredBadge = computed<HonorsBadgeDefinition | null>(() => {
  if (active.value?.featured_badge_id && catalogById.value.has(active.value.featured_badge_id)) {
    return catalogById.value.get(active.value.featured_badge_id)!
  }
  const firstOwned = catalog.value.find(b => ownedSet.value.has(b.id))
  return firstOwned || catalog.value[0] || null
})

const progressPct = computed(() =>
  catalog.value.length ? Math.round((ownedSet.value.size / catalog.value.length) * 100) : 0,
)

const categories = computed(() => {
  const set = new Set<string>()
  for (const b of catalog.value) set.add(b.category || 'milestone')
  return [...set]
})

const filteredBadges = computed(() => {
  if (showcaseFilter.value === 'all') return catalog.value
  if (showcaseFilter.value === 'owned') return catalog.value.filter(b => ownedSet.value.has(b.id))
  return catalog.value.filter(b => (b.category || 'milestone') === showcaseFilter.value)
})

const wallItems = computed<HonorsWallItem[]>(() => wallData.value?.items || [])
const wallTotal = computed(() => Number(wallData.value?.total ?? wallItems.value.length))
const wallTotalPages = computed(() => Math.max(1, Math.ceil(wallTotal.value / WALL_LIMIT)))
const wallCounters = computed(() => Object.entries(wallData.value?.counters || {}).filter(([, n]) => Number(n) > 0))

function badgeTitle(b: HonorsBadgeDefinition): string {
  return resolveLocalizedText(b.name, locale.value, b.id)
}
function badgeSubtitle(b: HonorsBadgeDefinition): string {
  return resolveLocalizedText(b.subtitle, locale.value, '')
}
function categoryLabel(cat: string): string {
  const map: Record<string, string> = {
    milestone: t('honorsCatMilestone'),
    creation: t('honorsCatCreation'),
    community: t('honorsCatCommunity'),
    tribute: t('honorsCatTribute'),
  }
  return map[cat] || cat
}
function toggleShowInPlay(val: boolean) {
  setShowHonorsInPlay(val)
}

function onHeroMove(e: PointerEvent) {
  const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
  const nx = (e.clientX - rect.left) / rect.width - 0.5
  const ny = (e.clientY - rect.top) / rect.height - 0.5
  heroTilt.value = { rx: -ny * 26, ry: nx * 26 }
}
function onCardMove(id: string, e: PointerEvent) {
  const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
  const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
  const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
  cardTilts.value = { ...cardTilts.value, [id]: { rx: -(ny - 0.5) * 18, ry: (nx - 0.5) * 18, lx: nx * 100, ly: ny * 100 } }
}
function clearCardTilt(id: string) {
  if (!(id in cardTilts.value)) return
  const next = { ...cardTilts.value }
  delete next[id]
  cardTilts.value = next
}

async function loadWall(page = wallPage.value) {
  wallPage.value = page
  try {
    wallData.value = await systemApi.honorsWall({ page, limit: WALL_LIMIT, q: wallSearch.value.trim() || undefined, badge: wallBadgeFilter.value || undefined }) as unknown as HonorsWallResponse
  } catch { /* offline fallback */ }
}

async function load() {
  loading.value = true
  try {
    const [st, wall] = await Promise.allSettled([
      systemApi.honorsState(),
      systemApi.honorsWall({ page: wallPage.value, limit: WALL_LIMIT, q: wallSearch.value.trim() || undefined, badge: wallBadgeFilter.value || undefined }),
    ])
    if (st.status === 'fulfilled') {
      stateData.value = st.value as unknown as HonorsStateResponse
      syncHonorsDisplay({ active: stateData.value?.active, catalog: stateData.value?.catalog })
    }
    if (wall.status === 'fulfilled') wallData.value = wall.value as unknown as HonorsWallResponse
    if (!active.value) tokenEditorOpen.value = true
  } finally { loading.value = false }
}

async function activateToken() {
  if (!honorToken.value.trim()) return
  busy.value = true
  try {
    stateData.value = await systemApi.honorsActivate(honorToken.value.trim()) as unknown as HonorsStateResponse
    syncHonorsDisplay({ active: stateData.value?.active, catalog: stateData.value?.catalog })
    honorToken.value = ''
    tokenEditorOpen.value = false
    toast.success(t('honorsActivatedToast', { name: stateData.value?.active?.name || '' }))
    await loadWall(1)
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function setFeatured(badgeId: string) {
  busy.value = true
  try {
    stateData.value = await systemApi.honorsFeatured(badgeId) as unknown as HonorsStateResponse
    syncHonorsDisplay({ active: stateData.value?.active, catalog: stateData.value?.catalog })
    toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function clearCredential() {
  const ok = await toast.confirm({ title: t('honorsClearAction'), content: t('honorsClearConfirm'), danger: true })
  if (!ok) return
  busy.value = true
  try {
    stateData.value = await systemApi.honorsClear() as unknown as HonorsStateResponse
    syncHonorsDisplay({ active: stateData.value?.active, catalog: stateData.value?.catalog })
    tokenEditorOpen.value = true
    toast.success(t('deleted'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function copyCampaignCode(code: string) {
  if (await copyToClipboard(code)) toast.success(t('copied'))
}

onMounted(load)
</script>

<template>
  <div class="space-y-5">
    <!-- Grand Collector's Sanctuary Pedestal Hero -->
    <section class="df-honors-hero df-on-media relative overflow-hidden rounded-2xl border border-[var(--accent-border)]/70 p-5 sm:p-6">
      <div class="df-hero-radial pointer-events-none" />
      <div class="relative z-10 grid grid-cols-1 md:grid-cols-[172px_minmax(0,1fr)] gap-6 items-center">
        <!-- Interactive 3D Floating Featured Medallion -->
        <button
          v-if="featuredBadge"
          type="button"
          class="df-hero-pedestal mx-auto w-[164px] h-[164px] rounded-2xl border border-white/15 bg-black/35 flex flex-col items-center justify-center p-3 cursor-pointer relative group"
          @pointermove="onHeroMove"
          @pointerleave="heroTilt = { rx: 0, ry: 0 }"
          @click="inspecting = featuredBadge"
        >
          <div class="df-hero-halo pointer-events-none" />
          <div
            class="df-hero-badge w-28 h-28"
            :class="{ 'is-idle-float': heroTilt.rx === 0 && heroTilt.ry === 0, 'grayscale opacity-50': !ownedSet.has(featuredBadge.id) }"
            :style="heroTilt.rx !== 0 || heroTilt.ry !== 0 ? { transform: `perspective(800px) rotateX(${heroTilt.rx}deg) rotateY(${heroTilt.ry}deg) scale(1.06)` } : undefined"
          >
            <img v-if="featuredBadge.image_url" :src="featuredBadge.image_url" :alt="badgeTitle(featuredBadge)" class="w-full h-full object-contain drop-shadow-2xl" />
            <div v-else class="w-full h-full drop-shadow-2xl" v-html="buildBadgeFrontSvg(featuredBadge, locale, 'hero-featured', false)" />
          </div>
          <span class="mt-1.5 text-[10.5px] font-medium text-[var(--accent-strong)] truncate max-w-[144px]">
            {{ badgeTitle(featuredBadge) }}
          </span>
        </button>
        <div v-else class="mx-auto w-[148px] h-[148px] rounded-2xl border border-white/15 bg-black/35 grid place-items-center">
          <Trophy class="h-10 w-10 text-[var(--accent-strong)]" />
        </div>

        <!-- Holder Plaque, Collection Progress & Actions -->
        <div class="space-y-3.5 min-w-0">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="text-[10.5px] font-mono uppercase tracking-[0.2em] text-[var(--accent-strong)]">DICEFRAME HONORS</span>
                <span v-if="active?.id" class="px-2 py-0.5 rounded-full bg-white/10 font-mono text-[10.5px] text-slate-200">{{ active.id }}</span>
              </div>
              <h3 class="df-display text-2xl font-bold text-white truncate mt-0.5">
                {{ active ? active.name : t('honorsCabinetTitle') }}
              </h3>
              <p class="text-xs text-slate-300 mt-0.5">{{ t('honorsCabinetSubtitle') }}</p>
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <a
                :href="redeemUrl"
                target="_blank"
                rel="noopener"
                class="h-8 px-3 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5 hover:brightness-115"
              >
                <span>{{ t('honorsRedeemLink') }}</span>
                <ExternalLink class="h-3.5 w-3.5" />
              </a>
              <DfButton size="xs" variant="outline" @click="tokenEditorOpen = !tokenEditorOpen">
                <KeyRound class="h-3.5 w-3.5" />
                <ChevronDown class="h-3 w-3 transition-transform" :class="tokenEditorOpen ? 'rotate-180' : ''" />
              </DfButton>
              <DfButton size="xs" variant="outline" :loading="loading" @click="load"><RefreshCw class="h-3.5 w-3.5" /></DfButton>
              <DfButton v-if="active" size="xs" variant="danger" :loading="busy" @click="clearCredential">
                <Trash2 class="h-3.5 w-3.5" />
              </DfButton>
            </div>
          </div>

          <!-- Progress Bar + In-Play Visibility Toggle -->
          <div class="grid grid-cols-1 sm:grid-cols-[minmax(0,1fr)_auto] gap-3 items-center pt-1">
            <div class="space-y-1.5">
              <div class="flex items-center justify-between text-[11px]">
                <span class="text-slate-300">{{ t('honorsBadgeOwned') }}</span>
                <span class="font-mono font-semibold text-[var(--accent-strong)]">{{ ownedSet.size }} / {{ catalog.length }} ({{ progressPct }}%)</span>
              </div>
              <div class="h-2 rounded-full bg-white/10 overflow-hidden">
                <div class="h-full rounded-full bg-gradient-to-r from-[var(--accent-deep)] via-[var(--accent)] to-[var(--accent-strong)] transition-all duration-500" :style="{ width: `${progressPct}%` }" />
              </div>
            </div>
            <label class="inline-flex items-center gap-2 text-xs text-slate-200 px-3 py-1.5 rounded-xl bg-white/6 border border-white/12">
              <span>{{ t('honorsShowInPlay') }}</span>
              <DfSwitch :model-value="showInPlay" @update:model-value="toggleShowInPlay" />
            </label>
          </div>

          <!-- Collapsible Token Activation Bar -->
          <div v-if="tokenEditorOpen" class="flex flex-col sm:flex-row gap-2 pt-2 border-t border-white/12">
            <DfInput v-model="honorToken" :placeholder="t('honorCodePlaceholder')" class="flex-1" @keydown.enter.prevent="activateToken" />
            <DfButton size="sm" variant="primary" :loading="busy" :disabled="!honorToken.trim()" @click="activateToken">
              <Sparkles class="h-3.5 w-3.5" /><span>{{ t('activateHonor') }}</span>
            </DfButton>
          </div>

          <!-- Public Campaigns -->
          <div v-if="campaigns.length" class="space-y-1.5">
            <div
              v-for="camp in campaigns"
              :key="camp.slug"
              class="rounded-xl border border-[var(--accent-border)]/50 bg-black/30 px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <div>
                <strong class="text-[var(--accent-strong)]">{{ locale.startsWith('zh') ? camp.title_zh : camp.title_en }}</strong>
                <p class="text-[11px] text-slate-300">{{ locale.startsWith('zh') ? camp.summary_zh : camp.summary_en }}</p>
              </div>
              <DfButton v-if="camp.code" size="xs" variant="outline" @click="copyCampaignCode(camp.code)">
                <Copy class="h-3 w-3" /><span class="font-mono">{{ camp.code }}</span>
              </DfButton>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Museum Badge Showcase Cabinet (3D Interactive Tilting Cards) -->
    <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-1.5 text-xs">
          <button
            type="button"
            class="h-7 px-3 rounded-lg border cursor-pointer transition-colors"
            :class="showcaseFilter === 'all' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="showcaseFilter = 'all'"
          >
            {{ t('all') }} ({{ catalog.length }})
          </button>
          <button
            type="button"
            class="h-7 px-3 rounded-lg border cursor-pointer transition-colors"
            :class="showcaseFilter === 'owned' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="showcaseFilter = 'owned'"
          >
            {{ t('honorsBadgeOwned') }} ({{ ownedSet.size }})
          </button>
          <button
            v-for="cat in categories"
            :key="cat"
            type="button"
            class="h-7 px-3 rounded-lg border cursor-pointer transition-colors"
            :class="showcaseFilter === cat ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="showcaseFilter = cat"
          >
            {{ categoryLabel(cat) }}
          </button>
        </div>
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('honorsClickToInspect3d') }}</span>
      </div>

      <div v-if="filteredBadges.length" class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3.5">
        <button
          v-for="b in filteredBadges"
          :key="b.id"
          type="button"
          class="df-badge-card group relative rounded-2xl border p-4 flex flex-col items-center text-center gap-2.5 cursor-pointer overflow-hidden"
          :class="ownedSet.has(b.id)
            ? 'is-owned border-[var(--accent-border)]/75 bg-gradient-to-b from-[var(--bg-surface-2)] to-[var(--bg-surface-1)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 opacity-75 hover:opacity-100'"
          :style="cardTilts[b.id] ? { transform: `perspective(760px) rotateX(${cardTilts[b.id].rx}deg) rotateY(${cardTilts[b.id].ry}deg) translateY(-3px)` } : undefined"
          @pointermove="onCardMove(b.id, $event)"
          @pointerleave="clearCardTilt(b.id)"
          @click="inspecting = b"
        >
          <div
            v-if="cardTilts[b.id]"
            class="pointer-events-none absolute inset-0"
            :style="{ background: `radial-gradient(circle at ${cardTilts[b.id].lx}% ${cardTilts[b.id].ly}%, rgba(248,202,122,0.22), transparent 62%)` }"
          />
          <span
            v-if="active?.featured_badge_id === b.id"
            class="absolute top-2.5 right-2.5 px-1.5 py-0.5 rounded-full bg-[var(--accent)] text-[var(--accent-fg)] text-[10px] font-bold inline-flex items-center gap-0.5 shadow"
          >
            <Star class="h-2.5 w-2.5" />
          </span>
          <span v-else-if="!ownedSet.has(b.id)" class="absolute top-2.5 right-2.5 text-[var(--text-muted)]">
            <Lock class="h-3.5 w-3.5" />
          </span>
          <span
            v-if="ownedSet.has(b.id) && active?.editions?.[b.id]"
            class="absolute top-2.5 left-2.5 px-1.5 py-0.5 rounded bg-[var(--accent-soft)] font-mono text-[9.5px] text-[var(--accent-strong)]"
          >
            #{{ String(active.editions[b.id]).padStart(4, '0') }}
          </span>

          <div
            class="df-card-medallion relative w-24 h-24 mt-1 transition-transform duration-300 group-hover:scale-108"
            :class="ownedSet.has(b.id) ? '' : 'grayscale opacity-50'"
          >
            <img v-if="b.image_url" :src="b.image_url" :alt="badgeTitle(b)" class="w-full h-full object-contain drop-shadow-xl" />
            <div v-else class="w-full h-full drop-shadow-xl" v-html="buildBadgeFrontSvg(b, locale, `cab-${b.id}`, false)" />
          </div>

          <div class="space-y-0.5 min-w-0 w-full relative z-10">
            <strong class="block df-display text-[13.5px] font-bold text-[var(--text-primary)] truncate">{{ badgeTitle(b) }}</strong>
            <span class="block text-[10.5px] text-[var(--text-muted)] truncate">{{ badgeSubtitle(b) || categoryLabel(b.category || 'milestone') }}</span>
          </div>
        </button>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)] text-center py-8">{{ t('honorsEmptyWall') }}</p>
    </section>

    <!-- Community Honors Wall (with Badge Filter & Server Pagination) -->
    <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3.5">
      <div class="flex flex-wrap items-center justify-between gap-2.5">
        <div class="flex items-center gap-2">
          <Trophy class="h-4 w-4 text-[var(--accent-strong)]" />
          <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('honorsWallTitle') }}</h4>
          <span class="text-xs font-mono text-[var(--text-muted)]">({{ wallTotal }})</span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <select
            v-model="wallBadgeFilter"
            class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-xs text-[var(--text-primary)] outline-none"
            @change="loadWall(1)"
          >
            <option value="">{{ t('all') }}</option>
            <option v-for="b in catalog" :key="b.id" :value="b.id">{{ badgeTitle(b) }}</option>
          </select>
          <DfInput v-model="wallSearch" :placeholder="t('search')" class="w-44" @keydown.enter.prevent="loadWall(1)" />
        </div>
      </div>

      <div v-if="wallCounters.length" class="flex flex-wrap gap-1.5">
        <span
          v-for="[bid, count] in wallCounters"
          :key="bid"
          class="px-2.5 py-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-[11px] text-[var(--text-secondary)] inline-flex items-center gap-1.5"
        >
          <span>{{ catalogById.get(bid) ? badgeTitle(catalogById.get(bid)!) : bid }}</span>
          <strong class="font-mono text-[var(--accent-strong)]">{{ count }}</strong>
        </span>
      </div>

      <div v-if="wallItems.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
        <article
          v-for="item in wallItems"
          :key="item.id"
          class="rounded-xl border px-3.5 py-2.5 flex items-center justify-between gap-2.5 text-xs"
          :class="item.is_self ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/35' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60'"
        >
          <div class="min-w-0">
            <strong class="block text-[var(--text-primary)] truncate">{{ item.name }}</strong>
            <span class="text-[10.5px] font-mono text-[var(--text-muted)]">{{ item.id }}</span>
          </div>
          <div class="flex items-center gap-1 shrink-0">
            <button
              v-for="bid in (item.badges || []).slice(0, 4)"
              :key="bid"
              type="button"
              class="w-7 h-7 rounded-full overflow-hidden hover:scale-115 transition-transform cursor-pointer"
              :title="catalogById.get(bid) ? badgeTitle(catalogById.get(bid)!) : bid"
              @click="inspecting = catalogById.get(bid) || null"
            >
              <img v-if="catalogById.get(bid)?.image_url" :src="catalogById.get(bid)!.image_url" alt="" class="w-full h-full object-contain" />
              <div v-else-if="catalogById.get(bid)" class="w-full h-full" v-html="buildBadgeFrontSvg(catalogById.get(bid)!, locale, `w-${item.id}-${bid}`, true)" />
            </button>
          </div>
        </article>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)] text-center py-6">{{ t('honorsEmptyWall') }}</p>

      <div v-if="wallTotalPages > 1" class="flex items-center justify-end gap-2 pt-1 text-xs">
        <DfButton size="xs" variant="outline" :disabled="wallPage <= 1" @click="loadWall(wallPage - 1)"><ChevronLeft class="h-3.5 w-3.5" /></DfButton>
        <span class="font-mono text-[var(--text-muted)]">{{ wallPage }} / {{ wallTotalPages }}</span>
        <DfButton size="xs" variant="outline" :disabled="wallPage >= wallTotalPages" @click="loadWall(wallPage + 1)"><ChevronRight class="h-3.5 w-3.5" /></DfButton>
      </div>
    </section>

    <BadgeInspectModal
      :open="Boolean(inspecting)"
      :badge="inspecting"
      :active="active"
      :owned="Boolean(inspecting && ownedSet.has(inspecting.id))"
      :is-featured="Boolean(inspecting && active?.featured_badge_id === inspecting.id)"
      :featured-busy="busy"
      @close="inspecting = null"
      @set-featured="setFeatured"
    />
  </div>
</template>

<style scoped>
.df-honors-hero { background: radial-gradient(ellipse 85% 95% at 15% 25%, rgba(223, 160, 72, 0.24), transparent 62%), linear-gradient(135deg, #0d1424 0%, #141d31 52%, #0a101d 100%); box-shadow: 0 22px 48px -24px rgba(0, 0, 0, 0.72), inset 0 1px 0 rgba(255, 255, 255, 0.12); }
.df-hero-radial { position: absolute; inset: 0; background: radial-gradient(circle at 88% 18%, rgba(96, 145, 240, 0.16), transparent 46%); }
.df-hero-halo { position: absolute; width: 118px; height: 118px; border-radius: 9999px; background: radial-gradient(circle, rgba(248, 202, 122, 0.34), transparent 70%); filter: blur(14px); }
.df-hero-badge { position: relative; z-index: 10; transition: transform 0.18s ease-out; will-change: transform; }
.df-hero-badge.is-idle-float { animation: df-hero-sway 6.4s ease-in-out infinite; }
.df-badge-card { transition: transform 0.18s ease-out, border-color 0.2s ease, box-shadow 0.2s ease; will-change: transform; }
.df-badge-card.is-owned:hover { box-shadow: 0 16px 32px -16px rgba(223, 160, 72, 0.36); }
@keyframes df-hero-sway {
  0%, 100% { transform: perspective(800px) rotateY(-10deg) translateY(0px); }
  50% { transform: perspective(800px) rotateY(10deg) translateY(-4px); }
}
</style>
