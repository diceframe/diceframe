<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, Copy } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import type { HonorsPublicCampaign } from './badgeArtwork'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  campaigns: HonorsPublicCampaign[]
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()
const index = ref(0)
const current = computed<HonorsPublicCampaign | null>(() => props.campaigns[index.value] || props.campaigns[0] || null)

watch(() => props.campaigns, list => {
  if (!list.length) index.value = 0
  else if (index.value >= list.length) index.value = 0
})

function titleOf(campaign: HonorsPublicCampaign): string {
  return locale.value.startsWith('zh') ? campaign.title_zh : campaign.title_en
}
function summaryOf(campaign: HonorsPublicCampaign): string {
  return locale.value.startsWith('zh') ? campaign.summary_zh : campaign.summary_en
}
function go(delta: number): void {
  const total = props.campaigns.length
  if (total < 2) return
  index.value = ((index.value + delta) % total + total) % total
}
function goTo(next: number): void {
  if (next < 0 || next >= props.campaigns.length) return
  index.value = next
}
async function copyCode(code: string): Promise<void> {
  if (await copyToClipboard(code)) toast.success(t('copied'))
}
</script>

<template>
  <div v-if="campaigns.length" class="space-y-1.5" data-testid="honors-campaign-carousel">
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
