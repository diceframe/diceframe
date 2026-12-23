<script setup lang="ts">
import { computed } from 'vue'
import { ChevronLeft, ChevronRight, Copy, Pause, Play } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { copyToClipboard } from '@/lib/browser'
import { resolveLocalizedField } from '@/lib/localizedField'
import { useAppLocale } from '@/lib/i18n'
import type { HonorsPublicCampaign } from './badgeArtwork'
import { useToastStore } from '@/stores/useToastStore'
import { useHonorsCampaignCarousel } from '@/composables/useHonorsCampaignCarousel'

const props = defineProps<{
  campaigns: HonorsPublicCampaign[]
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()
const { index, pausedByHover, pausedByFocus, pausedByUser, go, goTo, togglePaused } = useHonorsCampaignCarousel(() => props.campaigns.length)
const current = computed<HonorsPublicCampaign | null>(() => props.campaigns[index.value] || props.campaigns[0] || null)

function titleOf(campaign: HonorsPublicCampaign): string {
  return resolveLocalizedField({ zh: campaign.title_zh, en: campaign.title_en }, locale.value)
}
function summaryOf(campaign: HonorsPublicCampaign): string {
  return resolveLocalizedField({ zh: campaign.summary_zh, en: campaign.summary_en }, locale.value)
}
async function copyCode(code: string): Promise<void> {
  if (await copyToClipboard(code)) toast.success(t('copied'))
}
</script>

<template>
  <div
    v-if="campaigns.length"
    class="space-y-1.5"
    data-testid="honors-campaign-carousel"
    @mouseenter="pausedByHover = true"
    @mouseleave="pausedByHover = false"
    @focusin="pausedByFocus = true"
    @focusout="pausedByFocus = false"
  >
    <div class="overflow-hidden rounded-xl border border-[var(--accent-border)]/50 bg-black/30">
      <div
        class="flex transition-transform duration-300 ease-out"
        :style="{ transform: `translateX(-${index * 100}%)` }"
      >
        <div
          v-for="camp in campaigns"
          :key="camp.slug"
          class="w-full shrink-0 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
          :aria-hidden="current?.slug !== camp.slug"
          :inert="current?.slug !== camp.slug"
        >
          <div class="min-w-0 flex-1">
            <strong class="text-[var(--accent-strong)]">{{ titleOf(camp) }}</strong>
            <p class="text-[11px] text-slate-300 mt-0.5">{{ summaryOf(camp) }}</p>
          </div>
          <DfButton v-if="camp.code" size="xs" variant="outline" @click="copyCode(camp.code)">
            <Copy class="h-3 w-3" /><span class="font-mono">{{ camp.code }}</span>
          </DfButton>
        </div>
      </div>
    </div>
    <div v-if="campaigns.length > 1" class="flex items-center justify-between gap-2 px-0.5">
      <div class="flex items-center gap-1">
        <button
          type="button"
          class="h-6 w-6 rounded-md border border-white/15 bg-white/5 text-slate-200 hover:bg-white/10 grid place-items-center cursor-pointer"
          :aria-label="t('honorsCampaignTipPrev')"
          :title="t('honorsCampaignTipPrev')"
          @click="go(-1)"
        >
          <ChevronLeft class="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          class="h-6 w-6 rounded-md border border-white/15 bg-white/5 text-slate-200 hover:bg-white/10 grid place-items-center cursor-pointer"
          :aria-label="t('honorsCampaignTipNext')"
          :title="t('honorsCampaignTipNext')"
          @click="go(1)"
        >
          <ChevronRight class="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          class="h-6 w-6 rounded-md border border-white/15 bg-white/5 text-slate-200 hover:bg-white/10 grid place-items-center cursor-pointer"
          data-testid="honors-campaign-toggle"
          :aria-label="pausedByUser ? t('honorsCampaignPlay') : t('honorsCampaignPause')"
          :title="pausedByUser ? t('honorsCampaignPlay') : t('honorsCampaignPause')"
          @click="togglePaused"
        >
          <Play v-if="pausedByUser" class="h-3.5 w-3.5" />
          <Pause v-else class="h-3.5 w-3.5" />
        </button>
      </div>
      <div class="flex items-center gap-1">
        <button
          v-for="(camp, idx) in campaigns"
          :key="camp.slug"
          type="button"
          class="h-1.5 rounded-full transition-all cursor-pointer"
          :class="idx === index ? 'w-4 bg-[var(--accent-strong)]' : 'w-1.5 bg-white/25 hover:bg-white/45'"
          :aria-label="titleOf(camp)"
          :aria-current="idx === index ? 'true' : undefined"
          @click="goTo(idx)"
        />
      </div>
    </div>
  </div>
</template>
