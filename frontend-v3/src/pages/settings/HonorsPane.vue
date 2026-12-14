<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Copy, ExternalLink, Lock, RefreshCw, Sparkles, Star, Trash2, Trophy } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import {
  buildBadgeBackSvg,
  buildBadgeFrontSvg,
  resolveLocalizedText,
  type HonorsActiveCredential,
  type HonorsBadgeDefinition,
  type HonorsPublicCampaign,
  type HonorsStateResponse,
  type HonorsWallItem,
  type HonorsWallResponse,
} from '@/features/honors/badgeArtwork'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const { locale, t } = useAppLocale()
const toast = useToastStore()

const loading = ref(false)
const busy = ref(false)
const stateData = ref<HonorsStateResponse | null>(null)
const wallData = ref<HonorsWallResponse | null>(null)
const honorToken = ref('')
const showcaseFilter = ref<'all' | 'owned' | string>('all')
const wallSearch = ref('')

const inspecting = ref<HonorsBadgeDefinition | null>(null)
const badgeFlipped = ref(false)
const badgeTilt = ref({ x: 0, y: 0 })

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
      merged.set(bid, {
        id: bid,
        category: 'milestone',
        shape: 'coin',
        wall_mode: 'listed',
        theme: 'bronze',
        name: { 'zh-CN': bid, en: bid },
      })
    }
  }
  return [...merged.values()]
    .filter(b => !b.hide_when_locked || ownedSet.value.has(b.id))
    .sort((a, b) => Number(ownedSet.value.has(b.id)) - Number(ownedSet.value.has(a.id)))
})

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

const catalogById = computed(() => new Map(catalog.value.map(b => [b.id, b])))

const wallItems = computed<HonorsWallItem[]>(() => {
  const raw = wallData.value?.items || []
  const q = wallSearch.value.trim().toLowerCase()
  if (!q) return raw
  return raw.filter(item => `${item.name} ${item.id} ${(item.badges || []).join(' ')}`.toLowerCase().includes(q))
})

function badgeTitle(b: HonorsBadgeDefinition): string {
  return resolveLocalizedText(b.name, locale.value, b.id)
}

function badgeDesc(b: HonorsBadgeDefinition): string {
  return resolveLocalizedText(b.description, locale.value, '')
}

function badgeHint(b: HonorsBadgeDefinition): string {
  return resolveLocalizedText(b.obtain_hint, locale.value, '')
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

async function load() {
  loading.value = true
  try {
    const [st, wall] = await Promise.allSettled([
      systemApi.honorsState(),
      systemApi.honorsWall({ page: 1, limit: 48 }),
    ])
    if (st.status === 'fulfilled') stateData.value = st.value as unknown as HonorsStateResponse
    if (wall.status === 'fulfilled') wallData.value = wall.value as unknown as HonorsWallResponse
  } finally {
    loading.value = false
  }
}

async function activateToken() {
  if (!honorToken.value.trim()) return
  busy.value = true
  try {
    stateData.value = await systemApi.honorsActivate(honorToken.value.trim()) as unknown as HonorsStateResponse
    honorToken.value = ''
    toast.success(t('honorsActivatedToast', { name: stateData.value?.active?.name || '' }))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function setFeatured(badgeId: string) {
  busy.value = true
  try {
    stateData.value = await systemApi.honorsFeatured(badgeId) as unknown as HonorsStateResponse
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function clearCredential() {
  const ok = await toast.confirm({ title: t('honorsClearAction'), content: t('honorsClearConfirm'), danger: true })
  if (!ok) return
  busy.value = true
  try {
    stateData.value = await systemApi.honorsClear() as unknown as HonorsStateResponse
    toast.success(t('deleted'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

function openInspect(b: HonorsBadgeDefinition) {
  inspecting.value = b
  badgeFlipped.value = false
  badgeTilt.value = { x: 0, y: 0 }
}

function onBadgeMouseMove(e: MouseEvent) {
  const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
  const x = (e.clientX - rect.left) / rect.width - 0.5
  const y = (e.clientY - rect.top) / rect.height - 0.5
  badgeTilt.value = { x: -y * 22, y: x * 22 }
}

function copyCampaignCode(code: string) {
  void navigator.clipboard.writeText(code)
  toast.success(t('copied'))
}

onMounted(load)
</script>

<template>
  <div class="space-y-4">
    <!-- Plaque Header & Token Activation -->
    <section class="rounded-xl border border-[var(--accent-border)] bg-gradient-to-br from-[var(--bg-surface-2)] to-[var(--bg-surface-1)] p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <div class="df-medallion h-11 w-11 rounded-2xl grid place-items-center shrink-0">
            <Trophy class="h-5 w-5" />
          </div>
          <div>
            <h3 class="df-display text-lg font-bold text-[var(--text-primary)]">
              {{ active ? active.name : t('honorsCabinetTitle') }}
            </h3>
            <p class="text-xs text-[var(--text-muted)]">
              {{ active ? `${active.id} · ${ownedSet.size} / ${catalog.length}` : t('honorsCabinetSubtitle') }}
            </p>
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <a
            :href="redeemUrl"
            target="_blank"
            rel="noopener"
            class="h-8 px-3 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-medium text-[var(--accent-strong)] inline-flex items-center gap-1.5 hover:brightness-110"
          >
            <span>{{ t('honorsRedeemLink') }}</span>
            <ExternalLink class="h-3.5 w-3.5" />
          </a>
          <DfButton size="xs" variant="outline" :loading="loading" @click="load"><RefreshCw class="h-3.5 w-3.5" /></DfButton>
          <DfButton v-if="active" size="xs" variant="danger" :loading="busy" @click="clearCredential">
            <Trash2 class="h-3.5 w-3.5" /><span>{{ t('honorsClearAction') }}</span>
          </DfButton>
        </div>
      </div>

      <div class="flex flex-col sm:flex-row gap-2">
        <DfInput v-model="honorToken" :placeholder="t('honorCodePlaceholder')" class="flex-1" @keydown.enter.prevent="activateToken" />
        <DfButton size="sm" variant="primary" :loading="busy" :disabled="!honorToken.trim()" @click="activateToken">
          <Sparkles class="h-3.5 w-3.5" /><span>{{ t('activateHonor') }}</span>
        </DfButton>
      </div>

      <!-- Public Campaigns Banner -->
      <div v-if="campaigns.length" class="space-y-1.5 pt-1">
        <div
          v-for="camp in campaigns"
          :key="camp.slug"
          class="rounded-xl border border-[var(--accent-border)]/50 bg-[var(--accent-soft)]/35 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
        >
          <div>
            <strong class="text-[var(--accent-strong)]">{{ locale.startsWith('zh') ? camp.title_zh : camp.title_en }}</strong>
            <p class="text-[11px] text-[var(--text-secondary)]">{{ locale.startsWith('zh') ? camp.summary_zh : camp.summary_en }}</p>
          </div>
          <DfButton v-if="camp.code" size="xs" variant="outline" @click="copyCampaignCode(camp.code)">
            <Copy class="h-3 w-3" /><span class="font-mono">{{ camp.code }}</span>
          </DfButton>
        </div>
      </div>
    </section>

    <!-- Full Badge Showcase Cabinet (Real SVG & Artwork) -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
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
            {{ t('honorsFilterOwned') }} ({{ ownedSet.size }})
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
      </div>

      <p v-if="!filteredBadges.length" class="py-10 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>

      <div v-else class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3.5">
        <article
          v-for="b in filteredBadges"
          :key="b.id"
          class="group rounded-2xl border p-4 flex flex-col items-center text-center gap-2.5 transition-all cursor-pointer"
          :class="ownedSet.has(b.id)
            ? 'border-[var(--accent-border)] bg-[var(--bg-surface-2)]/85 hover:shadow-lg hover:-translate-y-0.5'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 opacity-75 hover:opacity-100'"
          @click="openInspect(b)"
        >
          <div class="relative h-24 w-24 shrink-0" :class="ownedSet.has(b.id) ? '' : 'grayscale opacity-75'">
            <img v-if="b.image_url" :src="b.image_url" :alt="badgeTitle(b)" class="w-full h-full object-contain drop-shadow-md" />
            <div v-else class="w-full h-full drop-shadow-md" v-html="buildBadgeFrontSvg(b, locale, `card-${b.id}`)" />
            <span
              v-if="active?.featured_badge_id === b.id"
              class="absolute -top-1 -right-1 h-5 w-5 rounded-full bg-[var(--accent)] text-[var(--accent-fg)] grid place-items-center shadow"
              :title="t('honorsFeaturedBadge')"
            >
              <Star class="h-3 w-3" />
            </span>
            <span
              v-else-if="!ownedSet.has(b.id)"
              class="absolute -bottom-0.5 -right-0.5 h-5 w-5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[var(--text-muted)] grid place-items-center"
            >
              <Lock class="h-2.5 w-2.5" />
            </span>
          </div>

          <div class="space-y-1 min-w-0 w-full">
            <strong class="block text-xs font-bold text-[var(--text-primary)] truncate">{{ badgeTitle(b) }}</strong>
            <p class="text-[11px] text-[var(--text-muted)] line-clamp-2 min-h-[2.2em]">
              {{ ownedSet.has(b.id) ? (badgeDesc(b) || badgeHint(b)) : (badgeHint(b) || badgeDesc(b)) }}
            </p>
          </div>

          <DfButton
            v-if="ownedSet.has(b.id) && active?.featured_badge_id !== b.id"
            size="xs"
            variant="outline"
            class="w-full mt-auto"
            :loading="busy"
            @click.stop="setFeatured(b.id)"
          >
            <Star class="h-3 w-3" /><span>{{ t('honorsSetFeatured') }}</span>
          </DfButton>
        </article>
      </div>
    </section>

    <!-- Community Honors Wall -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('honorsWallTitle') }} ({{ wallItems.length }})</h4>
        <DfInput v-model="wallSearch" :placeholder="t('search')" class="w-56" />
      </div>
      <p v-if="!wallItems.length" class="text-xs text-[var(--text-muted)] py-4 text-center">{{ t('none') }}</p>
      <div v-else class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 max-h-72 overflow-y-auto">
        <article
          v-for="entry in wallItems"
          :key="entry.id"
          class="rounded-xl border px-3 py-2.5 flex items-center justify-between gap-2 text-xs"
          :class="entry.is_self ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/40' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70'"
        >
          <div class="min-w-0">
            <strong class="block text-[var(--text-primary)] truncate">{{ entry.name }}</strong>
            <small class="font-mono text-[10.5px] text-[var(--text-muted)]">{{ entry.id }}</small>
          </div>
          <div class="flex items-center gap-1 shrink-0">
            <div
              v-for="bid in (entry.badges || []).slice(0, 4)"
              :key="bid"
              class="h-6 w-6 shrink-0"
              :title="catalogById.get(bid) ? badgeTitle(catalogById.get(bid)!) : bid"
            >
              <img v-if="catalogById.get(bid)?.image_url" :src="catalogById.get(bid)!.image_url" alt="" class="w-full h-full object-contain" />
              <div v-else-if="catalogById.get(bid)" class="w-full h-full" v-html="buildBadgeFrontSvg(catalogById.get(bid)!, locale, `w-${entry.id}-${bid}`, true)" />
            </div>
          </div>
        </article>
      </div>
    </section>

    <!-- 3D Tilt & Flip Badge Inspector -->
    <DfModal :open="Boolean(inspecting)" :title="inspecting ? badgeTitle(inspecting) : t('honorsBadgeDefaultTitle')" width="420px" @close="inspecting = null">
      <div v-if="inspecting" class="py-3 flex flex-col items-center gap-4 text-center">
        <div
          class="h-52 w-52 cursor-pointer transition-transform duration-150 select-none"
          :style="{ transform: `perspective(900px) rotateX(${badgeTilt.x}deg) rotateY(${badgeTilt.y}deg)` }"
          @mousemove="onBadgeMouseMove"
          @mouseleave="badgeTilt = { x: 0, y: 0 }"
          @click="badgeFlipped = !badgeFlipped"
        >
          <template v-if="!badgeFlipped">
            <img v-if="inspecting.image_url" :src="inspecting.image_url" :alt="badgeTitle(inspecting)" class="w-full h-full object-contain drop-shadow-2xl" />
            <div v-else class="w-full h-full drop-shadow-2xl" v-html="buildBadgeFrontSvg(inspecting, locale, `insp-f-${inspecting.id}`)" />
          </template>
          <div
            v-else
            class="w-full h-full drop-shadow-2xl"
            v-html="buildBadgeBackSvg(inspecting, {
              holderName: active?.name || 'DiceFrame',
              holderId: active?.id || inspecting.id,
              issuedLabel: active?.editions?.[inspecting.id] ? `#${active.editions[inspecting.id]}` : inspecting.id.toUpperCase(),
              awardedPrefix: t('honorsCabinetTitle'),
              uid: `insp-b-${inspecting.id}`,
            })"
          />
        </div>
        <div class="space-y-1.5 text-xs">
          <p class="text-[var(--text-primary)] leading-relaxed">{{ badgeDesc(inspecting) || t('honorsCabinetSubtitle') }}</p>
          <p v-if="badgeHint(inspecting)" class="text-[11px] text-[var(--accent-strong)]">{{ badgeHint(inspecting) }}</p>
          <p class="text-[11px] text-[var(--text-muted)]">{{ t('honorsFlipHint') }}</p>
        </div>
      </div>
    </DfModal>
  </div>
</template>
