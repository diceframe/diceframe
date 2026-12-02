<script setup lang="ts">
import { computed, ref } from 'vue'
import { NIcon } from 'naive-ui'
import { ChevronBackOutline, ChevronForwardOutline, CloseOutline } from '@vicons/ionicons5'
import type { HonorsPublicCampaign } from '@/api/honors'
import { useLocale } from '@/composables/useLocale'

const props = defineProps<{
  campaigns: HonorsPublicCampaign[]
  ownedBadgeIds: ReadonlySet<string>
  redeemUrl: string
  badgeName: (badgeId: string) => string
}>()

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

const claimableText = computed(() => {
  const campaign = current.value
  if (!campaign) return ''
  const names = campaign.badge_ids
    .filter(badgeId => !props.ownedBadgeIds.has(badgeId))
    .map(badgeId => props.badgeName(badgeId))
  return t('honorsCampaignTipClaimable', {
    badges: new Intl.ListFormat(locale.value, { style: 'narrow' }).format(names),
  })
})

const lineText = computed(() => `${title.value} · ${claimableText.value}`)
const isStarCampaign = computed(() => Boolean(current.value?.badge_ids.includes('stargazer')))
const claimHref = computed(() => {
  if (isStarCampaign.value) {
    // Star campaigns unlock their public code on the website after visiting the GitHub repo;
    // never pre-fill ?code= here or the website's Star unlock step would be bypassed.
    return props.redeemUrl.replace(/\/redeem\/?$/, '/honors')
  }
  return `${props.redeemUrl}?code=${encodeURIComponent(current.value?.code || '')}`
})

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
  <div v-if="current" class="honors-campaign-tip">
    <!-- 单行克制活动提示：没有可领取（或已全部关闭）的活动时整行不渲染 -->
    <span class="tip-mark" aria-hidden="true">✦</span>
    <span class="tip-text" :title="lineText">{{ title }} · {{ claimableText }}</span>
    <span v-if="visibleCampaigns.length > 1" class="tip-pager">
      <span class="tip-counter">{{ currentIndex + 1 }}/{{ visibleCampaigns.length }}</span>
      <button type="button" class="tip-btn" :aria-label="t('honorsCampaignTipPrev')" @click="step(-1)">
        <NIcon :component="ChevronBackOutline" :size="13" />
      </button>
      <button type="button" class="tip-btn" :aria-label="t('honorsCampaignTipNext')" @click="step(1)">
        <NIcon :component="ChevronForwardOutline" :size="13" />
      </button>
    </span>
    <a class="tip-link" :href="claimHref" target="_blank" rel="noopener noreferrer">{{ t('honorsCampaignTipGo') }}</a>
    <button type="button" class="tip-btn" :aria-label="t('honorsCampaignTipDismiss')" @click="dismiss">
      <NIcon :component="CloseOutline" :size="13" />
    </button>
  </div>
</template>

<style scoped>
.honors-campaign-tip {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 38px;
  padding: 0 6px 0 12px;
  border-radius: var(--df-radius-sm, 8px);
  border: 1px solid var(--df-border-soft);
  background: color-mix(in srgb, var(--df-surface-2) 72%, transparent);
  color: var(--df-text-secondary);
  font-size: 12px;
  line-height: 18px;
  white-space: nowrap;
}

.tip-mark {
  flex-shrink: 0;
  color: var(--df-accent);
}

.tip-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

.tip-pager {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 2px;
}

.tip-counter {
  margin-right: 2px;
  color: var(--df-text-muted);
  font-variant-numeric: tabular-nums;
}

.tip-btn {
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--df-text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}

.tip-btn:hover {
  color: var(--df-text);
  background: color-mix(in srgb, var(--df-accent) 12%, transparent);
}

.tip-btn:focus-visible {
  outline: 2px solid var(--df-focus);
  outline-offset: 1px;
}

.tip-link {
  flex-shrink: 0;
  color: var(--df-accent-strong);
  text-decoration: none;
}

.tip-link:hover {
  text-decoration: underline;
}
</style>
