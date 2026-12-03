<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { NIcon } from 'naive-ui'
import { ChevronBackOutline, ChevronForwardOutline, CloseOutline } from '@vicons/ionicons5'
import type { HonorsBadgeDefinition, HonorsPublicCampaign } from '@/api/honors'
import { useLocale } from '@/composables/useLocale'
import { buildBadgeFrontSvg } from './badgeArtwork'

const props = withDefaults(
  defineProps<{
    campaigns: HonorsPublicCampaign[]
    ownedBadgeIds: ReadonlySet<string>
    redeemUrl: string
    badgeName: (badgeId: string) => string
    catalog?: HonorsBadgeDefinition[]
  }>(),
  {
    catalog: () => [],
  },
)

const { t, locale } = useLocale()

// Slugs closed with `×` on this device. Owning every badge of a campaign always
// wins over this list: there is nothing left to claim, whatever was dismissed.
const DISMISSED_KEY = 'diceframe:honors:dismissedCampaigns'

function readDismissedSlugs(): Set<string> {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return new Set()
    const raw = window.localStorage.getItem(DISMISSED_KEY)
    if (!raw) return new Set()
    const parsed: unknown = JSON.parse(raw)
    return new Set(Array.isArray(parsed) ? parsed.filter((slug): slug is string => typeof slug === 'string') : [])
  } catch {
    return new Set()
  }
}

const dismissedSlugs = ref(readDismissedSlugs())
const copiedCode = ref('')
let copiedTimer: ReturnType<typeof setTimeout> | null = null

onBeforeUnmount(() => {
  if (copiedTimer) clearTimeout(copiedTimer)
})

const catalogMap = computed(() => {
  const map = new Map<string, HonorsBadgeDefinition>()
  for (const item of props.catalog) map.set(item.id, item)
  return map
})

const visibleCampaigns = computed(() =>
  props.campaigns.filter(
    campaign =>
      !campaign.badge_ids.every(badgeId => props.ownedBadgeIds.has(badgeId)) &&
      !dismissedSlugs.value.has(campaign.slug),
  ),
)

const index = ref(0)
// The list can shrink under the cursor (a dismissal, a refreshed wall); keep it in range.
const currentIndex = computed(() => Math.min(index.value, Math.max(visibleCampaigns.value.length - 1, 0)))
const current = computed(() => visibleCampaigns.value[currentIndex.value])

const title = computed(() => {
  const campaign = current.value
  if (!campaign) return ''
  const [preferred, fallback] =
    locale.value === 'zh-CN' ? [campaign.title_zh, campaign.title_en] : [campaign.title_en, campaign.title_zh]
  return preferred || fallback
})

const summary = computed(() => {
  const campaign = current.value
  if (!campaign) return ''
  const [preferred, fallback] =
    locale.value === 'zh-CN' ? [campaign.summary_zh, campaign.summary_en] : [campaign.summary_en, campaign.summary_zh]
  return preferred || fallback
})

const unownedBadgeIds = computed(() => {
  const campaign = current.value
  if (!campaign) return []
  return campaign.badge_ids.filter(badgeId => !props.ownedBadgeIds.has(badgeId))
})

const glyphBadges = computed<HonorsBadgeDefinition[]>(() => {
  const out: HonorsBadgeDefinition[] = []
  for (const bid of unownedBadgeIds.value.slice(0, 3)) {
    const def = catalogMap.value.get(bid)
    if (def) out.push(def)
  }
  return out
})

const overflowGlyphCount = computed(() => Math.max(0, unownedBadgeIds.value.length - 3))

const claimableText = computed(() => {
  if (!unownedBadgeIds.value.length) return ''
  const names = unownedBadgeIds.value.map(badgeId => props.badgeName(badgeId))
  return t('honorsCampaignTipClaimable', {
    badges: new Intl.ListFormat(locale.value, { style: 'narrow' }).format(names),
  })
})

const expiryText = computed(() => {
  const ts = current.value?.expires_at
  if (!ts) return t('honorsCampaignOngoing')
  const d = new Date(ts * 1000)
  const date = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`
  return t('honorsCampaignUntil', { date })
})

const isStarCampaign = computed(() => Boolean(current.value?.badge_ids.includes('stargazer')))
const isSelfClaim = computed(() => Boolean(current.value?.claim || !current.value?.code))

const honorsPageUrl = computed(() => {
  const base = props.redeemUrl.replace(/\/redeem\/?$/, '')
  return locale.value === 'zh-CN' ? `${base}/honors` : `${base}/en/honors`
})

const claimHref = computed(() => {
  if (isStarCampaign.value) {
    // Star campaigns unlock their public code on the website after visiting the GitHub repo;
    // never pre-fill ?code= here or the website's Star unlock step would be bypassed.
    return honorsPageUrl.value
  }
  if (isSelfClaim.value) {
    return props.redeemUrl
  }
  return `${props.redeemUrl}?code=${encodeURIComponent(current.value?.code || '')}`
})

const ctaLabel = computed(() => {
  if (isStarCampaign.value) return t('honorsCampaignStarGo')
  if (unownedBadgeIds.value.length > 1) {
    return t('honorsCampaignClaimAll', { count: unownedBadgeIds.value.length })
  }
  return t('honorsCampaignTipGo')
})

function glyphSvg(badge: HonorsBadgeDefinition): string {
  return buildBadgeFrontSvg(badge, locale.value, `camp-${badge.id}`, true)
}

async function copyCode(code: string) {
  if (!code) return
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(code)
    }
    copiedCode.value = code
    if (copiedTimer) clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => {
      if (copiedCode.value === code) copiedCode.value = ''
    }, 2000)
  } catch {
    // Ignore clipboard rejection in restricted contexts
  }
}

function step(delta: number) {
  const total = visibleCampaigns.value.length
  if (total > 0) index.value = (currentIndex.value + delta + total) % total
}

function dismiss() {
  const slug = current.value?.slug
  if (!slug) return
  const next = new Set(dismissedSlugs.value)
  next.add(slug)
  dismissedSlugs.value = next
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(DISMISSED_KEY, JSON.stringify([...next]))
    }
  } catch {
    // Ignore storage failures in private browsing / test environments
  }
}
</script>

<template>
  <div v-if="current" class="honors-campaign-tip" data-testid="honors-campaign-banner">
    <div class="camp-top-row">
      <span class="camp-pill camp-pill-live">{{ t('honorsCampaignLiveBadge') }}</span>
      <span class="camp-pill camp-pill-expiry">{{ expiryText }}</span>
      <span class="camp-controls">
        <span v-if="visibleCampaigns.length > 1" class="tip-pager">
          <button type="button" class="tip-btn" :aria-label="t('honorsCampaignTipPrev')" @click="step(-1)">
            <NIcon :component="ChevronBackOutline" :size="13" />
          </button>
          <span class="tip-counter">{{ currentIndex + 1 }}/{{ visibleCampaigns.length }}</span>
          <button type="button" class="tip-btn" :aria-label="t('honorsCampaignTipNext')" @click="step(1)">
            <NIcon :component="ChevronForwardOutline" :size="13" />
          </button>
        </span>
        <button type="button" class="tip-btn" :aria-label="t('honorsCampaignTipDismiss')" @click="dismiss">
          <NIcon :component="CloseOutline" :size="14" />
        </button>
      </span>
    </div>

    <div class="camp-main-row">
      <div class="camp-info">
        <span v-if="glyphBadges.length" class="camp-glyph-stack" aria-hidden="true">
          <span v-for="badge in glyphBadges" :key="badge.id" class="camp-glyph">
            <img v-if="badge.image_url" :src="badge.image_url" alt="">
            <span v-else class="camp-glyph-svg" v-html="glyphSvg(badge)" />
          </span>
          <span v-if="overflowGlyphCount > 0" class="camp-glyph-more">+{{ overflowGlyphCount }}</span>
        </span>

        <div class="camp-copy">
          <div class="camp-title-line">
            <strong class="camp-title">{{ title }}</strong>
            <span class="camp-claimable-sep" aria-hidden="true"> · </span>
            <span class="camp-claimable">{{ claimableText }}</span>
          </div>
          <p v-if="summary" class="camp-summary">{{ summary }}</p>
          <div v-if="unownedBadgeIds.length" class="camp-badge-pills">
            <span v-for="badgeId in unownedBadgeIds" :key="badgeId" class="camp-badge-pill">
              {{ badgeName(badgeId) }}
            </span>
          </div>
        </div>
      </div>

      <div class="camp-actions">
        <div
          v-if="!isStarCampaign && !isSelfClaim && current.code"
          class="camp-code-box"
          data-testid="honors-campaign-code-box"
        >
          <span class="camp-code-label">{{ t('honorsCampaignCodeLabel') }}</span>
          <code class="camp-code-value">{{ current.code }}</code>
          <button
            type="button"
            class="camp-copy-btn"
            data-testid="honors-campaign-copy-code"
            @click="copyCode(current.code)"
          >
            {{ copiedCode === current.code ? `✓ ${t('honorsCampaignCopiedCode')}` : t('honorsCampaignCopyCode') }}
          </button>
        </div>

        <a
          class="tip-link camp-cta"
          :href="claimHref"
          target="_blank"
          rel="noopener noreferrer"
        >
          {{ ctaLabel }}
        </a>
      </div>
    </div>
  </div>
</template>

<style scoped>
.honors-campaign-tip {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px solid rgba(182, 141, 58, 0.55);
  background: linear-gradient(135deg, #0b1929 0%, #102337 100%);
  color: #edf5f7;
  box-shadow: 0 8px 24px rgba(6, 15, 26, 0.22);
}

.camp-top-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.camp-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 11px;
  line-height: 18px;
  white-space: nowrap;
}

.camp-pill-live {
  border: 1px solid rgba(227, 190, 104, 0.5);
  background: rgba(227, 190, 104, 0.14);
  color: #f7dc92;
  font-weight: 600;
}

.camp-pill-expiry {
  border: 1px solid #2d4c63;
  background: #14293d;
  color: #9ec4d0;
}

.camp-controls {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.tip-pager {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.tip-counter {
  font-size: 11px;
  color: #9ec4d0;
  font-variant-numeric: tabular-nums;
}

.tip-btn {
  width: 24px;
  height: 24px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  color: #9ec4d0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: background 0.15s ease, color 0.15s ease;
}

.tip-pager .tip-btn {
  border-color: #2d4c63;
  background: #14293d;
  color: #cfe3ea;
}

.tip-btn:hover {
  color: #ffffff;
  background: rgba(255, 255, 255, 0.12);
}

.tip-btn:focus-visible {
  outline: 2px solid #e3be68;
  outline-offset: 1px;
}

.camp-main-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.camp-info {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  flex: 1 1 280px;
}

.camp-glyph-stack {
  position: relative;
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}

.camp-glyph {
  width: 48px;
  height: 48px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  filter: drop-shadow(0 4px 10px rgba(0, 0, 0, 0.35));
}

.camp-glyph + .camp-glyph {
  margin-left: -14px;
}

.camp-glyph img,
.camp-glyph-svg,
.camp-glyph-svg :deep(svg) {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: contain;
}

.camp-glyph-more {
  position: absolute;
  right: -6px;
  bottom: -2px;
  padding: 0 5px;
  border-radius: 999px;
  background: #e3be68;
  color: #0b1826;
  font-size: 10px;
  font-weight: 700;
  line-height: 16px;
}

.camp-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.camp-title-line {
  font-size: 14px;
  line-height: 1.4;
  color: #fff7e2;
  word-break: break-word;
}

.camp-title {
  font-weight: 600;
}

.camp-claimable-sep,
.camp-claimable {
  font-size: 12px;
  color: #9ec4d0;
  font-weight: 400;
}

.camp-summary {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: #b9d0d8;
}

.camp-badge-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 2px;
}

.camp-badge-pill {
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid #2d4c63;
  background: #14293d;
  color: #cfe3ea;
  font-size: 11px;
  line-height: 18px;
}

.camp-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  max-width: 100%;
}

.camp-code-box {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  border-radius: 8px;
  border: 1px solid #2a465c;
  background: #07131f;
  font-size: 12px;
  max-width: 100%;
}

.camp-code-label {
  color: #8fb2be;
  font-size: 11px;
}

.camp-code-value {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: #f7dc92;
  word-break: break-all;
}

.camp-copy-btn {
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid #2d4c63;
  background: #14293d;
  color: #cfe3ea;
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.15s ease;
}

.camp-copy-btn:hover {
  background: #1d3954;
}

.camp-cta {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 8px 16px;
  border-radius: 8px;
  background: #e3be68;
  color: #0b1826;
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.2);
  transition: background 0.15s ease;
}

.camp-cta:hover {
  background: #efd085;
}

.camp-cta:focus-visible {
  outline: 2px solid #fff7e2;
  outline-offset: 2px;
}
</style>
